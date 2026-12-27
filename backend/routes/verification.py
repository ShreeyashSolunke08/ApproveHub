import os
import hmac
import logging
import tempfile
from werkzeug.utils import secure_filename
from flask import Blueprint, render_template, request, jsonify, current_app
from backend.models import Document, ApprovalStep, Timeline
from backend.utils.hashing import sha256_file
from backend.utils.audit_integrity import (
    verify_canonical_record,
    verify_timeline_chain,
    verify_external_anchors,
    verify_worm_copy,
    sign_canonical_record,
    request_rfc3161_timestamp,
    anchor_checkpoint,
)

verification_bp = Blueprint("verification", __name__)
logger = logging.getLogger("approvehub.verification")


def _evaluate_doc_integrity(doc):
    """Evaluate all cryptographic integrity layers for a document (fail-closed)."""
    approved_steps = [s for s in doc.approval_steps if s.status == "approved"]
    canonical_checks = [verify_canonical_record(s) for s in approved_steps]
    present_canonical = [c for c in canonical_checks if c.get("present")]
    canonical_ok = (len(present_canonical) == len(approved_steps) and all(c["valid"] for c in present_canonical)) if approved_steps else False
    any_canonical_tampered = any(c.get("present") and not c.get("valid") for c in canonical_checks)

    worm_info = verify_worm_copy(doc.worm_path, doc.final_hash) if doc.worm_path else {"present": False, "valid": False, "readonly": False}
    chain_info = verify_timeline_chain()
    anchor_info = verify_external_anchors()

    worm_failed = bool(doc.worm_path) and not worm_info["valid"]
    integrity_failed = any_canonical_tampered or (not chain_info["valid"]) or (not anchor_info["valid"]) or worm_failed
    if integrity_failed:
        logger.critical(
            "SECURITY_INCIDENT VERIFICATION_FAILED doc_id=%s canonical_tampered=%s chain_valid=%s anchor_valid=%s worm_failed=%s",
            doc.id, any_canonical_tampered, chain_info["valid"], anchor_info["valid"], worm_failed,
        )
    return approved_steps, canonical_ok, worm_info, chain_info, anchor_info, integrity_failed

@verification_bp.route("/verify", methods=["GET"])
@verification_bp.route("/verify/<string:approval_no>", methods=["GET"])
def public_verify_page(approval_no=None):
    query_no = approval_no or request.args.get("number", "").strip()
    result = None
    not_found = False
    
    if query_no:
        step = ApprovalStep.query.filter_by(approval_no=query_no).first()
        if step and step.document:
            doc = step.document
            approved_steps, canonical_ok, worm_info, chain_info, anchor_info, integrity_failed = _evaluate_doc_integrity(doc)
            result = {
                "approval_no": query_no,
                "document_title": doc.title,
                "document_id": doc.id,
                "status": "verification_failed" if integrity_failed else doc.status,
                "verification_failed": integrity_failed,
                "institution_name": doc.institution.name if doc.institution else "VIT Pune",
                "original_hash": doc.original_hash,
                "final_hash": doc.final_hash or "Pending final signoff",
                "approved_steps": approved_steps,
                "created_at": doc.created_at.strftime("%d %b %Y, %H:%M UTC") if doc.created_at else "",
                "integrity": {
                    "canonical_all_valid": canonical_ok,
                    "tsa_statuses": [s.tsa_status for s in approved_steps if s.tsa_status],
                    "chain_valid": chain_info["valid"],
                    "anchor_hash": doc.anchor_hash,
                    "external_anchor_valid": anchor_info["valid"],
                    "worm": worm_info,
                },
            }
        else:
            not_found = True
            
    return render_template("verify.html", query_no=query_no, result=result, not_found=not_found)

@verification_bp.route("/api/verify/check", methods=["POST"])
def api_verify_check():
    data = request.get_json() or {}
    number = (data.get("number") or data.get("approval_no") or data.get("code") or "").strip()
    
    step = ApprovalStep.query.filter_by(approval_no=number).first()
    if not step or not step.document:
        return jsonify({"valid": False, "message": "No official approval record found for this code."}), 404
        
    doc = step.document
    if doc.status == "revoked":
        return jsonify({
            "valid": False,
            "revoked": True,
            "title": doc.title,
            "status": "revoked",
            "message": "NOTICE: This document was officially revoked by institutional administration.",
            "final_hash": doc.final_hash
        }), 200

    approved_steps, canonical_ok, worm_info, chain_info, anchor_info, integrity_failed = _evaluate_doc_integrity(doc)

    return jsonify({
        "valid": not integrity_failed,
        "verification_failed": integrity_failed,
        "incident_recorded": integrity_failed,
        "title": doc.title,
        "status": "verification_failed" if integrity_failed else doc.status,
        "institution": doc.institution.name if doc.institution else "VIT Pune",
        "final_hash": doc.final_hash,
        "integrity": {
            "canonical_all_valid": canonical_ok,
            "chain_valid": chain_info["valid"],
            "external_anchor_valid": anchor_info["valid"],
            "anchor_hash": doc.anchor_hash,
            "worm_protected": worm_info["present"] and worm_info["valid"],
            "worm_readonly": worm_info["readonly"],
        },
        "approvers": [
            {
                "name": s.approver.name,
                "designation": s.approver.designation,
                "date": s.acted_at.strftime("%d %b %Y, %H:%M") if s.acted_at else "Pending",
                "canonical_valid": verify_canonical_record(s)["valid"],
                "tsa_status": s.tsa_status,
                "tsa_serial": s.tsa_serial,
                "tsa_gen_time": s.tsa_gen_time,
            }
            for s in approved_steps
        ]
    }), (409 if integrity_failed else 200)

@verification_bp.route("/api/verify/upload-hash", methods=["POST"])
def verify_uploaded_file():
    """
    Public 'Upload to verify' check: drops a PDF, compares hash against all final_hash entries.
    Secured against Path Traversal and tempfile leakage.
    """
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"valid": False, "error": "No file uploaded."}), 400
        
    safe_name = secure_filename(file.filename)
    if not safe_name.lower().endswith(".pdf"):
        return jsonify({"valid": False, "error": "Only authentic PDF documents can be verified."}), 400

    temp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=f"_{safe_name}") as tmp:
            file.save(tmp.name)
            temp_path = tmp.name
            
        file_hash = sha256_file(temp_path)
    finally:
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except OSError:
                pass
        
    matching_doc = Document.query.filter_by(final_hash=file_hash).first()
    if matching_doc:
        if matching_doc.status == "revoked":
            return jsonify({
                "valid": False,
                "revoked": True,
                "message": "REVOKED: This document matched an authentic certificate that was subsequently revoked by administration.",
                "title": matching_doc.title,
                "hash": file_hash,
                "status": "revoked"
            }), 200

        return jsonify({
            "valid": True,
            "message": "Cryptographic match confirmed! Document is authentic and unchanged.",
            "title": matching_doc.title,
            "hash": file_hash,
            "status": matching_doc.status
        })
    else:
        return jsonify({
            "valid": False,
            "message": "Hash does not match any approved document. File may have been edited, compressed, or forged.",
            "hash": file_hash
        }), 400

@verification_bp.route("/scan-qr")
def scan_qr_page():
    return render_template("scan_qr.html")


@verification_bp.route("/api/verify/evidence", methods=["POST"])
def api_verify_evidence_bundle():
    """Independently verify an exported ApproveHub JSON evidence bundle."""
    from backend.utils.audit_integrity import verify_evidence_bundle

    payload = request.get_json(silent=True)
    if not payload:
        return jsonify({"valid": False, "error": "Invalid or missing JSON evidence bundle."}), 400
    result = verify_evidence_bundle(payload)
    status_code = 200 if result.get("valid") else 400
    return jsonify(result), status_code


@verification_bp.route("/api/integrations/evidence/record", methods=["POST"])
def api_integration_record_evidence():
    """
    External Integration Mode: records an external approval event (e.g., from Jira,
    ServiceNow, or campus ERP) into ApproveHub's independent cryptographic evidence domain.
    """
    expected_key = os.environ.get("INTEGRATION_API_KEY") or current_app.config.get("AUDIT_SIGNING_KEY") or ""
    provided_key = request.headers.get("X-API-Key", "")
    if not expected_key or not provided_key or not hmac.compare_digest(provided_key, expected_key):
        return jsonify({"error": "Unauthorized integration API key."}), 401

    data = request.get_json(silent=True) or {}
    required = ("source_system", "external_id", "document_sha256", "approver_identity", "decision")
    missing = [k for k in required if not data.get(k)]
    if missing:
        return jsonify({"error": f"Missing required fields: {', '.join(missing)}"}), 400

    record_payload = {
        "schema": "approvehub.external_evidence.v1",
        "source_system": str(data["source_system"]),
        "external_id": str(data["external_id"]),
        "tenant_id": str(data.get("tenant_id", "default")),
        "document_sha256": str(data["document_sha256"]),
        "approver_identity": str(data["approver_identity"]),
        "decision": str(data["decision"]),
        "claimed_decision_time": str(data.get("claimed_decision_time", "")),
    }
    canonical_json, rec_hash, rec_sig = sign_canonical_record(record_payload)
    tsa_receipt = request_rfc3161_timestamp(rec_hash)
    anchor_rec = anchor_checkpoint(
        document_id=None,
        final_hash=str(data["document_sha256"]),
        timeline_head_hash=rec_hash,
        reason=f"external:{data['source_system']}:{data['external_id']}",
    )
    return jsonify({
        "recorded": True,
        "canonical_payload": canonical_json,
        "record_hash": rec_hash,
        "record_signature": rec_sig,
        "tsa": tsa_receipt,
        "anchor_hash": anchor_rec["anchor_hash"],
    }), 201


@verification_bp.route("/api/integrations/evidence/verify", methods=["POST"])
def api_integration_verify_evidence():
    """Verify an externally recorded ApproveHub evidence payload."""
    import json
    data = request.get_json(silent=True) or {}
    raw_cp = data.get("canonical_payload")
    rec_hash = data.get("record_hash", "")
    rec_sig = data.get("record_signature", "")
    if not raw_cp or not rec_hash or not rec_sig:
        return jsonify({"valid": False, "error": "Missing canonical_payload, record_hash, or record_signature."}), 400
    try:
        parsed = json.loads(raw_cp) if isinstance(raw_cp, str) else raw_cp
    except Exception:
        return jsonify({"valid": False, "error": "Invalid canonical_payload JSON."}), 400

    _, expected_hash, expected_sig = sign_canonical_record(parsed)
    valid = hmac.compare_digest(rec_hash, expected_hash) and hmac.compare_digest(rec_sig, expected_sig)
    return jsonify({"valid": valid}), (200 if valid else 400)
