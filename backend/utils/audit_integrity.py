"""
ApproveHub — Cryptographic Audit Integrity & Tamper-Evidence Engine
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Implements five layered integrity controls for institutional approvals:
    1. Canonicalized Signed Records (RFC 8785-style deterministic JSON + SHA-256 + HMAC-SHA256)
    2. RFC 3161 Time-Stamp Protocol (TSP) client with explicit local fallback reporting
    3. Hash-Chained Audit Log (append-only Timeline with prev_hash -> entry_hash linkage)
    4. External Anchoring (independent append-only JSONL checkpoint ledger + optional webhook)
    5. WORM Storage (Write-Once-Read-Many immutable archive with read-only permissions)
"""

import os
import stat
import hmac
import json
import time
import shutil
import base64
import hashlib
import secrets
import logging
import urllib.request
import urllib.error
from datetime import datetime, timezone
from flask import current_app, has_app_context

logger = logging.getLogger("approvehub.integrity")

GENESIS_HASH = "0" * 64


# ==============================================================================
# 1. CANONICALIZED SIGNED RECORDS
# ==============================================================================

def canonicalize_json(payload: dict) -> str:
    """Serialize a dictionary into deterministic canonical JSON (sorted keys, no whitespace)."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _get_signing_key() -> bytes:
    if has_app_context():
        raw = current_app.config.get("AUDIT_SIGNING_KEY") or current_app.config.get("SECRET_KEY") or "approvehub-dev-key"
    else:
        raw = os.environ.get("AUDIT_SIGNING_KEY") or os.environ.get("SECRET_KEY") or "approvehub-dev-key"
    return raw.encode("utf-8")


def build_canonical_approval_record(doc, step, approver, acted_at_iso: str, remark: str = "") -> dict:
    """Construct the structured approval record bound by the cryptographic signature."""
    return {
        "schema": "approvehub.approval_record.v1",
        "document_id": doc.id,
        "institution_id": doc.institution_id,
        "original_hash": doc.original_hash,
        "step_order": step.step_order,
        "approver_id": approver.id,
        "approver_email": approver.email,
        "approval_no": step.approval_no,
        "mark_type": step.mark_type,
        "status": "approved",
        "remark": remark or "",
        "acted_at": acted_at_iso,
    }


def sign_canonical_record(payload: dict, signing_key: bytes = None) -> tuple[str, str, str]:
    """
    Canonicalize `payload` and compute:
        - canonical_json: deterministic UTF-8 JSON string
        - record_hash: SHA-256 hex digest of canonical_json
        - record_signature: HMAC-SHA256 hex signature over canonical_json
    """
    key = signing_key or _get_signing_key()
    canonical_json = canonicalize_json(payload)
    canonical_bytes = canonical_json.encode("utf-8")
    record_hash = hashlib.sha256(canonical_bytes).hexdigest()
    record_signature = hmac.new(key, canonical_bytes, hashlib.sha256).hexdigest()
    return canonical_json, record_hash, record_signature


def verify_canonical_record(step, signing_key: bytes = None) -> dict:
    """Verify an ApprovalStep's canonical payload, SHA-256 digest, HMAC signature, and bound fields."""
    if not step.canonical_payload or not step.record_signature:
        return {"present": False, "valid": False, "reason": "No canonical signed record stored."}

    try:
        parsed = json.loads(step.canonical_payload)
    except Exception:
        return {"present": True, "valid": False, "reason": "Canonical payload is not valid JSON."}

    canonical_json, expected_hash, expected_sig = sign_canonical_record(parsed, signing_key=signing_key)
    hash_ok = hmac.compare_digest(step.record_hash or "", expected_hash)
    sig_ok = hmac.compare_digest(step.record_signature or "", expected_sig)
    fields_ok = (
        parsed.get("document_id") == step.document_id
        and parsed.get("step_order") == step.step_order
        and parsed.get("approver_id") == step.approver_id
        and parsed.get("approval_no") == step.approval_no
    )
    valid = hash_ok and sig_ok and fields_ok
    return {
        "present": True,
        "valid": valid,
        "hash_ok": hash_ok,
        "signature_ok": sig_ok,
        "fields_ok": fields_ok,
        "canonical_json": canonical_json,
    }


# ==============================================================================
# 2. RFC 3161 TIMESTAMPING (PURE-PYTHON ASN.1 DER CLIENT)
# ==============================================================================

def _der_len(length: int) -> bytes:
    if length < 0x80:
        return bytes([length])
    raw = length.to_bytes((length.bit_length() + 7) // 8, "big")
    return bytes([0x80 | len(raw)]) + raw


def _der_tlv(tag: int, content: bytes) -> bytes:
    return bytes([tag]) + _der_len(len(content)) + content


def _der_integer(value: int) -> bytes:
    if value == 0:
        return _der_tlv(0x02, b"\x00")
    raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
    if raw[0] & 0x80:
        raw = b"\x00" + raw
    return _der_tlv(0x02, raw)


def build_rfc3161_request(digest_hex: str, nonce: int = None) -> tuple[bytes, int]:
    """Build an RFC 3161 TimeStampReq (DER-encoded) for a SHA-256 hex digest."""
    digest_bytes = bytes.fromhex(digest_hex)
    if len(digest_bytes) != 32:
        raise ValueError("SHA-256 digest must be 32 bytes.")

    # OID 2.16.840.1.101.3.4.2.1 (id-sha256)
    sha256_oid = bytes.fromhex("0609608648016503040201")
    alg_id = _der_tlv(0x30, sha256_oid + b"\x05\x00")  # SEQUENCE { OID, NULL }
    message_imprint = _der_tlv(0x30, alg_id + _der_tlv(0x04, digest_bytes))

    if nonce is None:
        nonce = int.from_bytes(secrets.token_bytes(8), "big")

    body = (
        _der_integer(1)            # version v1
        + message_imprint          # messageImprint
        + _der_integer(nonce)      # nonce
        + b"\x01\x01\xff"          # certReq BOOLEAN TRUE
    )
    return _der_tlv(0x30, body), nonce


def _parse_rfc3161_status(resp_bytes: bytes) -> int:
    """Extract PKIStatus integer from a DER TimeStampResp (SEQUENCE { SEQUENCE { INTEGER status } ... })."""
    if len(resp_bytes) < 6 or resp_bytes[0] != 0x30:
        raise ValueError("Invalid DER TimeStampResp")
    idx = 2 if resp_bytes[1] < 0x80 else 2 + (resp_bytes[1] & 0x7F)
    if resp_bytes[idx] != 0x30:
        raise ValueError("Missing PKIStatusInfo SEQUENCE")
    idx += 2 if resp_bytes[idx + 1] < 0x80 else 2 + (resp_bytes[idx + 1] & 0x7F)
    if resp_bytes[idx] != 0x02:
        raise ValueError("Missing PKIStatus INTEGER")
    status_len = resp_bytes[idx + 1]
    return int.from_bytes(resp_bytes[idx + 2:idx + 2 + status_len], "big")


def request_rfc3161_timestamp(digest_hex: str, tsa_url: str = None, timeout: int = None) -> dict:
    """
    Request an RFC 3161 trusted timestamp from `tsa_url`.
    If `tsa_url` is not configured or unreachable, returns an explicit `local_fallback`
    receipt so callers never mistake an unverified local clock for a trusted TSA.
    """
    if tsa_url is None and has_app_context():
        tsa_url = current_app.config.get("TSA_URL", "")
    if timeout is None and has_app_context():
        timeout = int(current_app.config.get("TSA_TIMEOUT_SECONDS", 5))

    tsq_bytes, nonce = build_rfc3161_request(digest_hex)
    now_iso = datetime.now(timezone.utc).isoformat()
    serial_hex = f"{nonce:016x}"

    if not tsa_url:
        return {
            "status": "local_fallback",
            "tsa_url": "",
            "serial": serial_hex,
            "gen_time": now_iso,
            "token_b64": base64.b64encode(tsq_bytes).decode("ascii"),
            "error": "No external TSA_URL configured.",
        }

    try:
        req = urllib.request.Request(
            tsa_url,
            data=tsq_bytes,
            headers={
                "Content-Type": "application/timestamp-query",
                "Accept": "application/timestamp-reply",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout or 5) as resp:
            tsr_bytes = resp.read()
        pki_status = _parse_rfc3161_status(tsr_bytes)
        if pki_status not in (0, 1):
            raise ValueError(f"TSA rejected request with PKIStatus={pki_status}")
        return {
            "status": "rfc3161_tsa",
            "tsa_url": tsa_url,
            "serial": serial_hex,
            "gen_time": now_iso,
            "token_b64": base64.b64encode(tsr_bytes).decode("ascii"),
            "error": None,
        }
    except Exception as exc:
        logger.warning("RFC 3161 TSA request failed (%s); recording local_fallback.", exc)
        return {
            "status": "local_fallback",
            "tsa_url": tsa_url,
            "serial": serial_hex,
            "gen_time": now_iso,
            "token_b64": base64.b64encode(tsq_bytes).decode("ascii"),
            "error": str(exc),
        }


# ==============================================================================
# 3. HASH-CHAINED AUDIT LOG
# ==============================================================================

def _format_ts(dt) -> str:
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    else:
        dt = dt.astimezone(timezone.utc)
    return dt.isoformat()


def compute_timeline_entry_hash(
    document_id: int,
    user_id,
    event: str,
    details: str,
    ip_address: str,
    timestamp_iso: str,
    prev_hash: str,
) -> str:
    """Compute SHA-256 over a canonicalized Timeline entry + previous entry hash."""
    payload = {
        "document_id": document_id,
        "user_id": user_id,
        "event": event or "",
        "details": details or "",
        "ip_address": ip_address or "",
        "timestamp": timestamp_iso,
        "prev_hash": prev_hash or GENESIS_HASH,
    }
    return hashlib.sha256(canonicalize_json(payload).encode("utf-8")).hexdigest()


def append_timeline_event(
    document_id: int,
    user_id,
    event: str,
    details: str = "",
    ip_address: str = None,
    timestamp: datetime = None,
):
    """Create and stage a hash-chained Timeline entry linking to the previous log head."""
    from backend.models import db, Timeline

    ts = timestamp or datetime.now(timezone.utc)
    last_entry = Timeline.query.order_by(Timeline.id.desc()).first()
    prev_hash = (last_entry.entry_hash if last_entry and last_entry.entry_hash else GENESIS_HASH)
    entry_hash = compute_timeline_entry_hash(
        document_id=document_id,
        user_id=user_id,
        event=event,
        details=details,
        ip_address=ip_address,
        timestamp_iso=_format_ts(ts),
        prev_hash=prev_hash,
    )
    tl = Timeline(
        document_id=document_id,
        user_id=user_id,
        event=event,
        details=details,
        ip_address=ip_address,
        timestamp=ts,
        prev_hash=prev_hash,
        entry_hash=entry_hash,
    )
    db.session.add(tl)
    return tl


def backfill_timeline_chain():
    """Backfill prev_hash and entry_hash for any legacy Timeline rows missing them."""
    from backend.models import db, Timeline

    rows = Timeline.query.order_by(Timeline.id.asc()).all()
    prev_hash = GENESIS_HASH
    updated = 0
    for row in rows:
        if row.entry_hash and row.prev_hash:
            prev_hash = row.entry_hash
            continue
        row.prev_hash = prev_hash
        row.entry_hash = compute_timeline_entry_hash(
            document_id=row.document_id,
            user_id=row.user_id,
            event=row.event,
            details=row.details or "",
            ip_address=row.ip_address,
            timestamp_iso=_format_ts(row.timestamp),
            prev_hash=prev_hash,
        )
        prev_hash = row.entry_hash
        updated += 1
    if updated:
        db.session.commit()
    return updated


def verify_timeline_chain(rows=None) -> dict:
    """Walk the Timeline table chronologically and verify every prev_hash and entry_hash."""
    from backend.models import Timeline

    if rows is None:
        rows = Timeline.query.order_by(Timeline.id.asc()).all()

    broken_ids = []
    chained_count = 0
    expected_prev = GENESIS_HASH

    for row in rows:
        if not row.entry_hash:
            continue
        chained_count += 1
        recomputed = compute_timeline_entry_hash(
            document_id=row.document_id,
            user_id=row.user_id,
            event=row.event,
            details=row.details or "",
            ip_address=row.ip_address,
            timestamp_iso=_format_ts(row.timestamp),
            prev_hash=row.prev_hash or GENESIS_HASH,
        )
        if row.prev_hash != expected_prev or not hmac.compare_digest(row.entry_hash, recomputed):
            broken_ids.append(row.id)
        expected_prev = row.entry_hash

    return {
        "valid": len(broken_ids) == 0,
        "total_entries": len(rows),
        "chained_entries": chained_count,
        "broken_ids": broken_ids,
        "head_hash": expected_prev,
    }


# ==============================================================================
# 4. EXTERNAL ANCHORING
# ==============================================================================

def _get_anchor_log_path() -> str:
    if has_app_context() and current_app.config.get("ANCHOR_LOG_PATH"):
        return current_app.config["ANCHOR_LOG_PATH"]
    return os.environ.get("ANCHOR_LOG_PATH", os.path.join("anchors", "anchor_checkpoints.jsonl"))


def anchor_checkpoint(
    document_id=None,
    final_hash: str = None,
    timeline_head_hash: str = None,
    reason: str = "document_finalized",
    signing_key: bytes = None,
) -> dict:
    """
    Record an independent external anchor checkpoint to an append-only JSONL ledger
    (and optionally POST to ANCHOR_WEBHOOK_URL) to detect wholesale DB rewrites.
    """
    if timeline_head_hash is None:
        from backend.models import Timeline
        last_entry = Timeline.query.order_by(Timeline.id.desc()).first()
        timeline_head_hash = last_entry.entry_hash if last_entry and last_entry.entry_hash else GENESIS_HASH

    payload = {
        "schema": "approvehub.anchor.v1",
        "anchored_at": datetime.now(timezone.utc).isoformat(),
        "reason": reason,
        "document_id": document_id,
        "final_hash": final_hash or "",
        "timeline_head_hash": timeline_head_hash,
    }
    canonical_json, anchor_hash, anchor_sig = sign_canonical_record(payload, signing_key=signing_key)
    record = {
        "payload": payload,
        "anchor_hash": anchor_hash,
        "anchor_signature": anchor_sig,
    }

    anchor_path = _get_anchor_log_path()
    os.makedirs(os.path.dirname(os.path.abspath(anchor_path)), exist_ok=True)
    with open(anchor_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")

    webhook_url = current_app.config.get("ANCHOR_WEBHOOK_URL") if has_app_context() else os.environ.get("ANCHOR_WEBHOOK_URL")
    if webhook_url:
        try:
            req = urllib.request.Request(
                webhook_url,
                data=json.dumps(record).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=3)
        except Exception as exc:
            logger.warning("External anchor webhook failed: %s", exc)

    return record


def verify_external_anchors(signing_key: bytes = None) -> dict:
    """Verify all external anchor checkpoints and compare the latest anchored head against the DB."""
    anchor_path = _get_anchor_log_path()
    if not os.path.exists(anchor_path):
        return {"present": False, "valid": True, "count": 0, "invalid_lines": [], "matches_db_head": True}

    invalid_lines = []
    records = []
    with open(anchor_path, "r", encoding="utf-8") as f:
        for idx, line in enumerate(f, start=1):
            raw = line.strip()
            if not raw:
                continue
            try:
                rec = json.loads(raw)
                payload = rec.get("payload", {})
                _, expected_hash, expected_sig = sign_canonical_record(payload, signing_key=signing_key)
                if not hmac.compare_digest(rec.get("anchor_hash", ""), expected_hash) or not hmac.compare_digest(
                    rec.get("anchor_signature", ""), expected_sig
                ):
                    invalid_lines.append(idx)
                records.append(rec)
            except Exception:
                invalid_lines.append(idx)

    matches_db = True
    latest_anchored_head = None
    if records:
        from backend.models import Timeline
        db_records = [r for r in records if not str(r.get("payload", {}).get("reason", "")).startswith("external:")]
        if db_records:
            latest_anchored_head = db_records[-1].get("payload", {}).get("timeline_head_hash")
            if latest_anchored_head and latest_anchored_head != GENESIS_HASH:
                match = Timeline.query.filter_by(entry_hash=latest_anchored_head).first()
                matches_db = match is not None

    return {
        "present": len(records) > 0,
        "valid": len(invalid_lines) == 0 and matches_db,
        "count": len(records),
        "invalid_lines": invalid_lines,
        "matches_db_head": matches_db,
        "latest_anchored_head": latest_anchored_head,
    }


# ==============================================================================
# 5. WORM (WRITE-ONCE-READ-MANY) STORAGE
# ==============================================================================

def lock_file_readonly(path: str):
    """Apply read-only permissions (0o444) to protect a finalized artifact from modification."""
    try:
        os.chmod(path, stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH)
    except OSError as exc:
        logger.warning("Could not set read-only permissions on %s: %s", path, exc)


def write_worm_copy(source_path: str, worm_dir: str, worm_filename: str) -> tuple[str, datetime]:
    """
    Copy `source_path` into WORM storage and lock it read-only.
    Refuses to overwrite an existing WORM object.
    """
    os.makedirs(worm_dir, exist_ok=True)
    worm_path = os.path.join(worm_dir, worm_filename)
    if os.path.exists(worm_path):
        raise FileExistsError(f"WORM violation: '{worm_filename}' already exists and cannot be overwritten.")

    shutil.copyfile(source_path, worm_path)
    lock_file_readonly(worm_path)
    return worm_path, datetime.now(timezone.utc)


def verify_worm_copy(worm_path: str, expected_hash: str) -> dict:
    """Verify a WORM archive file exists, is read-only, and matches `expected_hash`."""
    if not worm_path or not os.path.exists(worm_path):
        return {"present": False, "valid": False, "readonly": False}

    from backend.utils.hashing import verify_file
    mode = stat.S_IMODE(os.stat(worm_path).st_mode)
    is_readonly = (mode & stat.S_IWRITE) == 0
    hash_ok = verify_file(worm_path, expected_hash)
    return {
        "present": True,
        "valid": hash_ok,
        "readonly": is_readonly,
        "hash_ok": hash_ok,
    }


# ==============================================================================
# 6. PORTABLE SELF-CONTAINED EVIDENCE BUNDLE
# ==============================================================================

def export_evidence_bundle(doc, signing_key: bytes = None) -> dict:
    """
    Build a portable, self-contained JSON evidence bundle for independent
    verification without vendor/database lock-in.
    """
    approved_steps = [s for s in doc.approval_steps if s.status == "approved"]
    steps_payload = []
    for s in approved_steps:
        steps_payload.append({
            "step_order": s.step_order,
            "approval_no": s.approval_no,
            "approver_name": s.approver.name if s.approver else "Unknown",
            "approver_email": s.approver.email if s.approver else "",
            "approver_designation": s.approver.designation if s.approver else "",
            "mark_type": s.mark_type,
            "acted_at": _format_ts(s.acted_at),
            "canonical_payload": s.canonical_payload,
            "record_hash": s.record_hash,
            "record_signature": s.record_signature,
            "tsa": {
                "status": s.tsa_status,
                "url": s.tsa_url,
                "serial": s.tsa_serial,
                "gen_time": s.tsa_gen_time,
                "token_b64": s.tsa_token_b64,
            },
        })

    timeline_payload = [
        {
            "id": ev.id,
            "event": ev.event,
            "details": ev.details or "",
            "user_id": ev.user_id,
            "ip_address": ev.ip_address or "",
            "timestamp": _format_ts(ev.timestamp),
            "prev_hash": ev.prev_hash,
            "entry_hash": ev.entry_hash,
        }
        for ev in doc.timeline_events
    ]

    bundle_core = {
        "schema": "approvehub.evidence_bundle.v1",
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "document": {
            "id": doc.id,
            "title": doc.title,
            "document_type": doc.document_type,
            "institution_id": doc.institution_id,
            "institution_name": doc.institution.name if doc.institution else "",
            "status": doc.status,
            "original_hash": doc.original_hash,
            "final_hash": doc.final_hash,
            "anchor_hash": doc.anchor_hash,
            "anchored_at": _format_ts(doc.anchored_at),
            "worm_protected": bool(doc.worm_path),
            "created_at": _format_ts(doc.created_at),
        },
        "approval_steps": steps_payload,
        "timeline": timeline_payload,
    }
    _, bundle_hash, bundle_sig = sign_canonical_record(bundle_core, signing_key=signing_key)
    return {
        "bundle": bundle_core,
        "bundle_hash": bundle_hash,
        "bundle_signature": bundle_sig,
    }


def verify_evidence_bundle(exported: dict, signing_key: bytes = None) -> dict:
    """Independently verify a portable ApproveHub evidence bundle."""
    if not isinstance(exported, dict) or "bundle" not in exported:
        return {"valid": False, "error": "Invalid evidence bundle structure."}

    bundle = exported["bundle"]
    _, expected_hash, expected_sig = sign_canonical_record(bundle, signing_key=signing_key)
    bundle_hash_ok = hmac.compare_digest(exported.get("bundle_hash", ""), expected_hash)
    bundle_sig_ok = hmac.compare_digest(exported.get("bundle_signature", ""), expected_sig)

    step_results = []
    for st in bundle.get("approval_steps", []):
        raw_cp = st.get("canonical_payload")
        if not raw_cp or not st.get("record_signature"):
            step_results.append({"step_order": st.get("step_order"), "valid": False})
            continue
        try:
            parsed = json.loads(raw_cp)
            _, r_hash, r_sig = sign_canonical_record(parsed, signing_key=signing_key)
            ok = (
                hmac.compare_digest(st.get("record_hash", ""), r_hash)
                and hmac.compare_digest(st.get("record_signature", ""), r_sig)
            )
            step_results.append({"step_order": st.get("step_order"), "valid": ok})
        except Exception:
            step_results.append({"step_order": st.get("step_order"), "valid": False})

    tl_results_ok = True
    for ev in bundle.get("timeline", []):
        if not ev.get("entry_hash"):
            continue
        recomputed = compute_timeline_entry_hash(
            document_id=bundle.get("document", {}).get("id"),
            user_id=ev.get("user_id"),
            event=ev.get("event", ""),
            details=ev.get("details", ""),
            ip_address=ev.get("ip_address", ""),
            timestamp_iso=ev.get("timestamp", ""),
            prev_hash=ev.get("prev_hash") or GENESIS_HASH,
        )
        if not hmac.compare_digest(ev["entry_hash"], recomputed):
            tl_results_ok = False
            break

    steps_ok = bool(step_results) and all(r["valid"] for r in step_results)
    overall = bundle_hash_ok and bundle_sig_ok and steps_ok and tl_results_ok
    return {
        "valid": overall,
        "bundle_hash_ok": bundle_hash_ok,
        "bundle_signature_ok": bundle_sig_ok,
        "steps_all_valid": steps_ok,
        "timeline_entries_valid": tl_results_ok,
        "step_results": step_results,
    }
