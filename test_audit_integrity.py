import os
import stat
import tempfile
import unittest
from unittest.mock import patch

from app import create_app
from backend.models import db, User, Document, ApprovalStep, Timeline
from backend.utils.audit_integrity import (
    canonicalize_json,
    sign_canonical_record,
    verify_canonical_record,
    build_rfc3161_request,
    request_rfc3161_timestamp,
    append_timeline_event,
    verify_timeline_chain,
    anchor_checkpoint,
    verify_external_anchors,
    write_worm_copy,
    verify_worm_copy,
)


class TestAuditIntegrity(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.config["TESTING"] = True
        self.client = self.app.test_client()
        self.ctx = self.app.app_context()
        self.ctx.push()

    def tearDown(self):
        self.ctx.pop()

    def test_1_canonicalized_signed_record(self):
        p1 = {"b": 2, "a": 1, "nested": {"z": 9, "x": 3}}
        p2 = {"nested": {"x": 3, "z": 9}, "a": 1, "b": 2}
        self.assertEqual(canonicalize_json(p1), canonicalize_json(p2))

        c_json, rec_hash, rec_sig = sign_canonical_record(
            {
                "schema": "approvehub.approval_record.v1",
                "document_id": 1,
                "step_order": 1,
                "approver_id": 2,
                "approval_no": "AH-TEST-001",
                "status": "approved",
            }
        )
        step = ApprovalStep(
            document_id=1,
            approver_id=2,
            step_order=1,
            approval_no="AH-TEST-001",
            canonical_payload=c_json,
            record_hash=rec_hash,
            record_signature=rec_sig,
        )
        res = verify_canonical_record(step)
        self.assertTrue(res["valid"])

        # Tamper with bound field -> verification must fail
        step.approval_no = "AH-FORGED-999"
        tampered = verify_canonical_record(step)
        self.assertFalse(tampered["valid"])

    def test_2_rfc3161_der_and_fallback(self):
        digest_hex = "a" * 64
        tsq, nonce = build_rfc3161_request(digest_hex, nonce=123456789)
        self.assertEqual(tsq[0], 0x30)  # ASN.1 SEQUENCE
        self.assertIn(bytes.fromhex(digest_hex), tsq)

        # Without TSA_URL configured, returns explicit local_fallback
        fallback = request_rfc3161_timestamp(digest_hex, tsa_url="")
        self.assertEqual(fallback["status"], "local_fallback")
        self.assertEqual(len(fallback["serial"]), 16)

        # With mocked TSA returning valid DER TimeStampResp (PKIStatus=0)
        valid_der_resp = bytes.fromhex("30053003020100")
        class FakeResp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def read(self): return valid_der_resp

        with patch("urllib.request.urlopen", return_value=FakeResp()):
            tsa_ok = request_rfc3161_timestamp(digest_hex, tsa_url="http://tsa.example.test/tsr")
            self.assertEqual(tsa_ok["status"], "rfc3161_tsa")
            self.assertIsNone(tsa_ok["error"])

    def test_3_hash_chained_timeline_and_tamper_detection(self):
        doc = Document.query.first()
        user = User.query.first()
        e1 = append_timeline_event(doc.id, user.id, "TEST_CHAIN_1", "First chained event", "127.0.0.1")
        db.session.flush()
        e2 = append_timeline_event(doc.id, user.id, "TEST_CHAIN_2", "Second chained event", "127.0.0.1")
        db.session.commit()

        self.assertEqual(e2.prev_hash, e1.entry_hash)
        check_ok = verify_timeline_chain()
        self.assertTrue(check_ok["valid"])

        # Tamper with e1 details in memory/DB and verify chain breaks
        orig_details = e1.details
        e1.details = "TAMPERED_DETAILS"
        db.session.commit()
        check_bad = verify_timeline_chain()
        self.assertFalse(check_bad["valid"])
        self.assertIn(e1.id, check_bad["broken_ids"])

        # Restore to leave DB clean
        e1.details = orig_details
        db.session.commit()

    def test_4_external_anchoring(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            anchor_file = os.path.join(tmpdir, "anchors.jsonl")
            self.app.config["ANCHOR_LOG_PATH"] = anchor_file
            rec = anchor_checkpoint(document_id=1, final_hash="b" * 64, reason="unit_test")
            self.assertIn("anchor_hash", rec)
            self.assertIn("anchor_signature", rec)

            status = verify_external_anchors()
            self.assertTrue(status["present"])
            self.assertTrue(status["valid"])
            self.assertEqual(status["count"], 1)

    def test_5_worm_storage_immutability(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            src = os.path.join(tmpdir, "sample.pdf")
            with open(src, "wb") as f:
                f.write(b"%PDF-1.4\n%WORM test content\n")

            from backend.utils.hashing import sha256_file
            expected_hash = sha256_file(src)

            worm_dir = os.path.join(tmpdir, "worm")
            worm_path, locked_at = write_worm_copy(src, worm_dir, "worm_sample.pdf")
            self.assertIsNotNone(locked_at)

            check = verify_worm_copy(worm_path, expected_hash)
            self.assertTrue(check["present"])
            self.assertTrue(check["valid"])
            self.assertTrue(check["readonly"])

            # Attempting to write a second time to the same WORM object must fail
            with self.assertRaises(FileExistsError):
                write_worm_copy(src, worm_dir, "worm_sample.pdf")

            # Clean up read-only bit so TemporaryDirectory can remove it on Windows
            os.chmod(worm_path, stat.S_IWRITE | stat.S_IREAD)

    def test_health_and_security_headers(self):
        with self.app.test_client() as client:
            resp = client.get("/health")
            self.assertEqual(resp.status_code, 200)
            data = resp.get_json()
            self.assertEqual(data["status"], "ok")
            self.assertEqual(data["database"], "connected")
            self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
            self.assertEqual(resp.headers.get("X-Frame-Options"), "SAMEORIGIN")

    def test_image_sanitizer_rejects_disguised_payload(self):
        from backend.utils.validators import sanitize_and_save_image
        with tempfile.TemporaryDirectory() as tmpdir:
            out = os.path.join(tmpdir, "clean.png")
            with self.assertRaises(Exception):
                sanitize_and_save_image(b"not-a-valid-image-payload", out)

    def test_evidence_bundle_export_and_tamper_detection(self):
        from backend.utils.audit_integrity import (
            export_evidence_bundle,
            verify_evidence_bundle,
            build_canonical_approval_record,
            sign_canonical_record,
        )
        from backend.models import Document
        with self.app.app_context():
            doc = Document.query.filter_by(status="approved").first()
            if not doc:
                self.skipTest("No seeded approved document available")
            # Ensure approved steps have canonical signed records for bundle verification
            for st in doc.approval_steps:
                if st.status == "approved" and not st.canonical_payload:
                    rec = build_canonical_approval_record(doc, st, st.approver, "2026-12-27T14:00:00+00:00", st.remark or "")
                    cp, rh, rs = sign_canonical_record(rec)
                    st.canonical_payload = cp
                    st.record_hash = rh
                    st.record_signature = rs
            bundle = export_evidence_bundle(doc)
            check = verify_evidence_bundle(bundle)
            self.assertTrue(check["valid"])

            # Mutating exported evidence must fail verification
            bundle["bundle"]["document"]["title"] = "Tampered Title"
            bad_check = verify_evidence_bundle(bundle)
            self.assertFalse(bad_check["valid"])

    def test_insider_attack_simulation_detects_db_manipulation(self):
        """
        Insider-attack simulation: an attacker with DB access alters a signed
        approval timestamp and a Timeline entry, then rolls back/omits records;
        the independent verifiers must detect every tampering vector.
        """
        from backend.utils.audit_integrity import (
            build_canonical_approval_record,
            sign_canonical_record,
            verify_canonical_record,
            append_timeline_event,
            verify_timeline_chain,
            anchor_checkpoint,
            verify_external_anchors,
        )
        from backend.models import db, Document, Timeline

        with tempfile.TemporaryDirectory() as tmpdir:
            anchor_file = os.path.join(tmpdir, "anchors.jsonl")
            self.app.config["ANCHOR_LOG_PATH"] = anchor_file

            with self.app.app_context():
                doc = Document.query.filter_by(status="approved").first()
                step = next(s for s in doc.approval_steps if s.status == "approved")
                rec = build_canonical_approval_record(doc, step, step.approver, "2026-12-27T14:00:00+00:00", "OK")
                cp, rh, rs = sign_canonical_record(rec)
                step.canonical_payload = cp
                step.record_hash = rh
                step.record_signature = rs

                tl = append_timeline_event(doc.id, step.approver_id, "INSIDER_TEST", "Legit event", "127.0.0.1")
                db.session.commit()
                anchor_checkpoint(document_id=doc.id, final_hash=doc.final_hash, timeline_head_hash=tl.entry_hash)

                # 1. Insider mutates signed approval_no in DB
                orig_app_no = step.approval_no
                step.approval_no = "AH-99-FAKE-9999"
                self.assertFalse(verify_canonical_record(step)["valid"])
                step.approval_no = orig_app_no

                # 2. Insider mutates Timeline details in DB
                orig_details = tl.details
                tl.details = "Forged details"
                chain_res = verify_timeline_chain()
                self.assertFalse(chain_res["valid"])
                self.assertIn(tl.id, chain_res["broken_ids"])
                tl.details = orig_details

                # 3. Insider deletes the anchored Timeline row (DB rollback simulation)
                db.session.delete(tl)
                db.session.commit()
                anchor_res = verify_external_anchors()
                self.assertFalse(anchor_res["matches_db_head"])
                self.assertFalse(anchor_res["valid"])

    def test_fail_closed_verify_and_external_integration_api(self):
        from backend.utils.audit_integrity import build_canonical_approval_record, sign_canonical_record
        from backend.models import db, Document

        with tempfile.TemporaryDirectory() as tmpdir:
            self.app.config["ANCHOR_LOG_PATH"] = os.path.join(tmpdir, "anchors.jsonl")
            with self.app.app_context():
                doc = Document.query.filter_by(status="approved").first()
                step = next(s for s in doc.approval_steps if s.status == "approved")
                orig_cp, orig_rh, orig_rs = step.canonical_payload, step.record_hash, step.record_signature
                rec = build_canonical_approval_record(doc, step, step.approver, "2026-12-27T14:00:00+00:00", "OK")
                cp, rh, rs = sign_canonical_record(rec)
                step.canonical_payload = cp
                step.record_hash = rh
                step.record_signature = "0" * 64  # Tamper signature (T3/T5 failure)
                db.session.commit()
                app_no = step.approval_no

            try:
                with self.app.test_client() as client:
                    # Fail-closed verification must return valid=False and HTTP 409
                    resp = client.post("/api/verify/check", json={"approval_no": app_no})
                    self.assertEqual(resp.status_code, 409)
                    body = resp.get_json()
                    self.assertFalse(body["valid"])
                    self.assertTrue(body["verification_failed"])

                    # External integration mode: record & verify
                    api_key = self.app.config["AUDIT_SIGNING_KEY"]
                    rec_resp = client.post(
                        "/api/integrations/evidence/record",
                        headers={"X-API-Key": api_key},
                        json={
                            "source_system": "jira",
                            "external_id": "PROJ-42",
                            "document_sha256": "a" * 64,
                            "approver_identity": "lead@vit.edu",
                            "decision": "approved",
                        },
                    )
                    self.assertEqual(rec_resp.status_code, 201)
                    ev = rec_resp.get_json()
                    self.assertTrue(ev["recorded"])

                    ver_resp = client.post("/api/integrations/evidence/verify", json=ev)
                    self.assertEqual(ver_resp.status_code, 200)
                    self.assertTrue(ver_resp.get_json()["valid"])
            finally:
                with self.app.app_context():
                    step = ApprovalStep.query.filter_by(approval_no=app_no).first()
                    if step:
                        step.canonical_payload = orig_cp
                        step.record_hash = orig_rh
                        step.record_signature = orig_rs
                        db.session.commit()

    def test_postgres_migration_uses_timestamp_not_datetime(self):
        with open("app.py", "r", encoding="utf-8") as f:
            src = f.read()
        self.assertIn('dt_type = "TIMESTAMP" if db.engine.dialect.name == "postgresql" else "DATETIME"', src)
        with open("backend/fixtures.py", "r", encoding="utf-8") as f:
            fix_src = f.read()
        self.assertIn("inspector.get_columns(table)", fix_src)

    def test_logged_in_home_redirects_and_demo_page_renders(self):
        with self.app.test_client() as client:
            # Public /demo pitch page
            demo_resp = client.get("/demo")
            self.assertEqual(demo_resp.status_code, 200)
            self.assertIn(b"ApproveHub: Paperless Approvals", demo_resp.data)

            # Logged-in user visiting / is redirected to their workspace
            user = User.query.filter_by(role="applicant").first()
            with client.session_transaction() as sess:
                sess["user_id"] = user.id
                sess["user_role"] = user.role
            home_resp = client.get("/", follow_redirects=False)
            self.assertEqual(home_resp.status_code, 302)
            self.assertTrue(any(p in home_resp.headers.get("Location", "") for p in ("/user", "/dashboard")))

            # Logout redirects back to homepage /
            out_resp = client.get("/logout", follow_redirects=False)
            self.assertEqual(out_resp.status_code, 302)


if __name__ == "__main__":
    unittest.main()
