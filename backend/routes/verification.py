import os
import tempfile
from werkzeug.utils import secure_filename
from flask import Blueprint, render_template, request, jsonify
from backend.models import Document, ApprovalStep, Timeline
from backend.utils.hashing import sha256_file
from backend.utils.audit_integrity import (
    verify_canonical_record,
    verify_timeline_chain,
    verify_external_anchors,
    verify_worm_copy,
)

verification_bp = Blueprint("verification", __name__)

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
            approved_steps = [s for s in doc.approval_steps if s.status == "approved"]
            canonical_checks = [verify_canonical_record(s) for s in approved_steps]
            worm_info = verify_worm_copy(doc.worm_path, doc.final_hash) if doc.worm_path else {"present": False, "valid": False, "readonly": False}
            chain_info = verify_timeline_chain()
            anchor_info = verify_external_anchors()
            result = {
                "approval_no": query_no,
                "document_title": doc.title,
                "document_id": doc.id,
                "status": doc.status,
                "institution_name": doc.institution.name if doc.institution else "VIT Pune",
                "original_hash": doc.original_hash,
                "final_hash": doc.final_hash or "Pending final signoff",
                "approved_steps": approved_steps,
                "created_at": doc.created_at.strftime("%d %b %Y, %H:%M UTC") if doc.created_at else "",
                "integrity": {
                    "canonical_all_valid": bool(canonical_checks) and all(c["valid"] for c in canonical_checks),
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

    approved_steps = [s for s in doc.approval_steps if s.status == "approved"]
    canonical_checks = [verify_canonical_record(s) for s in approved_steps]
    worm_info = verify_worm_copy(doc.worm_path, doc.final_hash) if doc.worm_path else {"present": False, "valid": False, "readonly": False}
    chain_info = verify_timeline_chain()
    anchor_info = verify_external_anchors()

    return jsonify({
        "valid": True,
        "title": doc.title,
        "status": doc.status,
        "institution": doc.institution.name if doc.institution else "VIT Pune",
        "final_hash": doc.final_hash,
        "integrity": {
            "canonical_all_valid": bool(canonical_checks) and all(c["valid"] for c in canonical_checks),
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
    })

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
