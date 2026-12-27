import os
import logging
from datetime import datetime, timezone
from flask import Blueprint, render_template, request, redirect, url_for, jsonify, abort, current_app
from backend.models import db, Document, ApprovalStep, Timeline, User
from backend.utils.security import login_required, role_required, get_current_user
from backend.utils.hashing import verify_file, generate_record_hash
from backend.utils.stamping import stamp_final_document
from backend.utils.mailer import send_approval_status_email, send_pending_review_email
from backend.utils.audit_integrity import (
    build_canonical_approval_record,
    sign_canonical_record,
    request_rfc3161_timestamp,
    append_timeline_event,
    anchor_checkpoint,
)

approvals_bp = Blueprint("approvals", __name__)
logger = logging.getLogger("approvehub.approvals")

@approvals_bp.route("/approver/inbox")
@login_required
@role_required("approver", "admin")
def approver_inbox():
    user = get_current_user()
    search_q = request.args.get("q", "").strip().lower()
    mark_filter = request.args.get("mark_type", "").strip()

    query = ApprovalStep.query.filter_by(
        approver_id=user.id,
        status="pending"
    )
    
    if mark_filter:
        query = query.filter_by(mark_type=mark_filter)
        
    all_pending = query.all()
    
    if search_q:
        pending_steps = [s for s in all_pending if (search_q in s.document.title.lower() or search_q in s.document.applicant.name.lower())]
    else:
        pending_steps = all_pending
    
    return render_template(
        "approver_inbox.html",
        user=user,
        pending_steps=pending_steps,
        search_q=search_q,
        mark_filter=mark_filter
    )

@approvals_bp.route("/approver/approved")
@login_required
@role_required("approver", "admin")
def approver_approved():
    user = get_current_user()
    search_q = request.args.get("q", "").strip().lower()

    all_approved = ApprovalStep.query.filter_by(
        approver_id=user.id,
        status="approved"
    ).order_by(ApprovalStep.acted_at.desc()).all()

    if search_q:
        approved_steps = [
            s for s in all_approved
            if (
                search_q in s.document.title.lower()
                or search_q in s.document.applicant.name.lower()
                or (s.approval_no and search_q in s.approval_no.lower())
            )
        ]
    else:
        approved_steps = all_approved

    finalized_count = sum(1 for s in approved_steps if s.document.status == "approved")
    in_progress_count = sum(1 for s in approved_steps if s.document.status in ("in_progress", "pending"))

    return render_template(
        "approver_approved.html",
        user=user,
        approved_steps=approved_steps,
        finalized_count=finalized_count,
        in_progress_count=in_progress_count,
        search_q=search_q
    )

@approvals_bp.route("/approver/history")
@login_required
@role_required("approver", "admin")
def approver_history():
    user = get_current_user()
    search_q = request.args.get("q", "").strip().lower()

    query = ApprovalStep.query.filter(
        ApprovalStep.approver_id == user.id,
        ApprovalStep.status.in_(["approved", "compliance", "rejected"])
    ).order_by(ApprovalStep.acted_at.desc())

    all_steps = query.all()
    if search_q:
        history_steps = [s for s in all_steps if (search_q in s.document.title.lower() or (s.approval_no and search_q in s.approval_no.lower()))]
    else:
        history_steps = all_steps
    
    return render_template("approver_history.html", user=user, history_steps=history_steps, search_q=search_q)

@approvals_bp.route("/approvals/<int:step_id>/review")
@login_required
@role_required("approver", "admin")
def review_step(step_id):
    user = get_current_user()
    step = ApprovalStep.query.get_or_404(step_id)
    
    if step.approver_id != user.id and user.role != "admin":
        abort(403)
        
    document = step.document
    
    # Tamper detection prior to allowing review
    tamper_error = None
    if not verify_file(document.file_path, document.original_hash):
        tamper_error = "SECURITY ALERT: Cryptographic tamper detected on this file!"

    return render_template("review_approve.html", user=user, step=step, document=document, tamper_error=tamper_error)

@approvals_bp.route("/api/steps/<int:step_id>/action", methods=["POST"])
@login_required
@role_required("approver", "admin")
def take_approval_action(step_id):
    user = get_current_user()
    step = ApprovalStep.query.get_or_404(step_id)
    
    if step.approver_id != user.id and user.role != "admin":
        return jsonify({"error": "Unauthorized"}), 403
        
    doc = step.document
    
    # Verify file integrity before acting
    if not verify_file(doc.file_path, doc.original_hash):
        append_timeline_event(
            document_id=doc.id,
            user_id=user.id,
            event="TAMPER_DETECTED",
            details="Cryptographic hash verification failed during approval attempt! Action blocked.",
            ip_address=request.remote_addr
        )
        db.session.commit()
        return jsonify({"error": "File integrity check failed. Document appears modified on disk."}), 400

    data = request.get_json() or {}
    action = data.get("action")  # 'approve' | 'pending' | 'compliance' | 'reject'
    pin = data.get("pin", "")
    remark = data.get("remark", "").strip()
    reject_reason = data.get("reject_reason", "")

    # Idempotency guard: prevent duplicate decisions on already-processed steps
    if action in ("approve", "compliance", "reject") and step.status != "pending":
        return jsonify({
            "error": f"This step has already been processed (current status: {step.status}).",
            "idempotent": True,
            "status": step.status,
        }), 409

    now = datetime.now(timezone.utc)

    try:
        if action == "approve":
            # 1. Verify Approver PIN
            pin_valid, pin_msg = user.check_pin(pin)
            db.session.commit()
            if not pin_valid:
                return jsonify({"error": pin_msg}), 400
                
            step.status = "approved"
            step.remark = remark or "Approved with digital authority mark."
            step.acted_at = now
            canonical_dict = build_canonical_approval_record(doc, step, user, now.isoformat(), step.remark)
            canonical_json, rec_hash, rec_sig = sign_canonical_record(canonical_dict)
            step.canonical_payload = canonical_json
            step.record_hash = rec_hash
            step.record_signature = rec_sig

            tsa_receipt = request_rfc3161_timestamp(rec_hash)
            step.tsa_status = tsa_receipt["status"]
            step.tsa_url = tsa_receipt["tsa_url"]
            step.tsa_token_b64 = tsa_receipt["token_b64"]
            step.tsa_serial = tsa_receipt["serial"]
            step.tsa_gen_time = tsa_receipt["gen_time"]
            
            # 2. Advance state machine
            next_step = ApprovalStep.query.filter_by(
                document_id=doc.id,
                step_order=step.step_order + 1
            ).first()
            
            if next_step:
                next_step.status = "pending"
                doc.current_step = next_step.step_order
                doc.status = "in_progress"
                event_text = f"Approved by {user.name} ({user.designation}). Forwarded to Step {next_step.step_order} ({next_step.approver.name})."
                
                # Send notification email to the next approver in hierarchy
                try:
                    review_url = url_for("approvals.review_step", step_id=next_step.id, _external=True)
                    send_pending_review_email(
                        next_step.approver.email,
                        next_step.approver.name,
                        doc.title,
                        doc.applicant.name,
                        next_step.step_order,
                        review_url=review_url
                    )
                except Exception as mail_err:
                    logger.warning("Failed to dispatch pending review email: %s", mail_err)
            else:
                # Final approval in chain: trigger PyMuPDF stamping engine!
                doc.status = "approved"
                base_url = request.host_url.rstrip("/")
                final_path, final_hash = stamp_final_document(doc, base_url=base_url)
                doc.final_path = final_path
                doc.final_hash = final_hash
                event_text = f"Final institutional approval granted by {user.name}. Official marks & QR verification stamped."
                
                # Send notification email to the applicant with final stamped PDF attached!
                try:
                    view_url = url_for("documents.document_detail", doc_id=doc.id, _external=True)
                    send_approval_status_email(
                        doc.applicant.email,
                        doc.applicant.name,
                        doc.title,
                        "approved",
                        user.name,
                        notes=step.remark,
                        view_url=view_url,
                        attachment_path=doc.final_path
                    )
                except Exception as mail_err:
                    logger.warning("Failed to dispatch final approval email: %s", mail_err)

            tl = append_timeline_event(
                document_id=doc.id,
                user_id=user.id,
                event="STEP_APPROVED",
                details=event_text,
                ip_address=request.remote_addr
            )
            db.session.commit()

            if doc.status == "approved":
                anchor_rec = anchor_checkpoint(
                    document_id=doc.id,
                    final_hash=doc.final_hash,
                    timeline_head_hash=tl.entry_hash,
                    reason="document_finalized",
                )
                doc.anchor_hash = anchor_rec["anchor_hash"]
                doc.anchored_at = datetime.now(timezone.utc)
                db.session.commit()

            return jsonify({"success": True, "status": doc.status, "message": "Approval recorded successfully."})

        elif action == "pending":
            step.remark = remark or "Under further review"
            append_timeline_event(
                document_id=doc.id,
                user_id=user.id,
                event="KEPT_PENDING",
                details=f"Kept pending by {user.name}: {step.remark}",
                ip_address=request.remote_addr
            )
            db.session.commit()
            return jsonify({"success": True, "message": "Marked as pending."})

        elif action in ["compliance", "reject"]:
            step.status = "compliance" if action == "compliance" else "rejected"
            step.reject_reason = reject_reason or "Discrepancy in submission"
            step.remark = remark
            step.acted_at = now
            
            doc.status = "compliance" if action == "compliance" else "rejected"
            
            # Email applicant about compliance or rejection
            try:
                view_url = url_for("documents.document_detail", doc_id=doc.id, _external=True)
                send_approval_status_email(
                    doc.applicant.email,
                    doc.applicant.name,
                    doc.title,
                    doc.status,
                    user.name,
                    notes=f"{step.reject_reason}. {step.remark}".strip(),
                    view_url=view_url
                )
            except Exception as mail_err:
                logger.warning("Failed to dispatch compliance/rejection email: %s", mail_err)
            
            append_timeline_event(
                document_id=doc.id,
                user_id=user.id,
                event="COMPLIANCE_REQUESTED" if action == "compliance" else "REQUEST_REJECTED",
                details=f"Action by {user.name}: {step.reject_reason}. Notes: {remark}",
                ip_address=request.remote_addr
            )
            db.session.commit()
            return jsonify({"success": True, "status": doc.status, "message": f"Document marked as {doc.status}."})

        return jsonify({"error": "Unknown action"}), 400
    except Exception as exc:
        db.session.rollback()
        logger.error("Error executing approval action: %s", exc, exc_info=True)
        return jsonify({"error": f"Internal processing error: {str(exc)}"}), 500

@approvals_bp.route("/api/steps/batch-action", methods=["POST"])
@login_required
@role_required("approver", "admin")
def batch_approval_action():
    """
    High-volume institutional batch signing. Approves multiple selected documents with a single PIN verification.
    """
    user = get_current_user()
    data = request.get_json() or {}
    step_ids = data.get("step_ids", [])
    action = data.get("action", "approve")
    pin = data.get("pin", "")
    remark = data.get("remark", "").strip() or "Batch approved with institutional authority PIN."

    if not step_ids or not isinstance(step_ids, list):
        return jsonify({"success": False, "error": "No documents selected for batch action."}), 400

    if action == "approve":
        pin_valid, pin_msg = user.check_pin(pin)
        db.session.commit()
        if not pin_valid:
            return jsonify({"success": False, "error": pin_msg}), 400

    processed = 0
    errors = []
    now = datetime.now(timezone.utc)
    base_url = request.host_url.rstrip("/")

    for step_id in step_ids:
        step = ApprovalStep.query.get(step_id)
        if not step or (step.approver_id != user.id and user.role != "admin"):
            continue
        if step.status != "pending":
            continue

        doc = step.document
        if not verify_file(doc.file_path, doc.original_hash):
            errors.append(f"Document #{doc.id} ({doc.title}) failed hash verification.")
            continue

        if action == "approve":
            step.status = "approved"
            step.remark = remark
            step.acted_at = now
            canonical_dict = build_canonical_approval_record(doc, step, user, now.isoformat(), step.remark)
            canonical_json, rec_hash, rec_sig = sign_canonical_record(canonical_dict)
            step.canonical_payload = canonical_json
            step.record_hash = rec_hash
            step.record_signature = rec_sig

            tsa_receipt = request_rfc3161_timestamp(rec_hash)
            step.tsa_status = tsa_receipt["status"]
            step.tsa_url = tsa_receipt["tsa_url"]
            step.tsa_token_b64 = tsa_receipt["token_b64"]
            step.tsa_serial = tsa_receipt["serial"]
            step.tsa_gen_time = tsa_receipt["gen_time"]

            next_step = ApprovalStep.query.filter_by(document_id=doc.id, step_order=step.step_order + 1).first()
            if next_step:
                next_step.status = "pending"
                doc.current_step = next_step.step_order
                doc.status = "in_progress"
                try:
                    review_url = url_for("approvals.review_step", step_id=next_step.id, _external=True)
                    send_pending_review_email(
                        next_step.approver.email,
                        next_step.approver.name,
                        doc.title,
                        doc.applicant.name,
                        next_step.step_order,
                        review_url=review_url
                    )
                except Exception:
                    pass
            else:
                doc.status = "approved"
                final_path, final_hash = stamp_final_document(doc, base_url=base_url)
                doc.final_path = final_path
                doc.final_hash = final_hash
                try:
                    view_url = url_for("documents.document_detail", doc_id=doc.id, _external=True)
                    send_approval_status_email(
                        doc.applicant.email,
                        doc.applicant.name,
                        doc.title,
                        "approved",
                        user.name,
                        notes=step.remark,
                        view_url=view_url,
                        attachment_path=doc.final_path
                    )
                except Exception:
                    pass

            tl = append_timeline_event(
                document_id=doc.id,
                user_id=user.id,
                event="STEP_APPROVED",
                details=f"Batch approved by {user.name} ({user.designation}).",
                ip_address=request.remote_addr
            )
            db.session.flush()
            if doc.status == "approved":
                anchor_rec = anchor_checkpoint(
                    document_id=doc.id,
                    final_hash=doc.final_hash,
                    timeline_head_hash=tl.entry_hash,
                    reason="batch_document_finalized",
                )
                doc.anchor_hash = anchor_rec["anchor_hash"]
                doc.anchored_at = datetime.now(timezone.utc)
            processed += 1

    db.session.commit()
    return jsonify({
        "success": True,
        "processed_count": processed,
        "errors": errors,
        "message": f"Successfully processed {processed} document(s) in batch."
    })

@approvals_bp.route("/api/documents/<int:doc_id>/fulfil", methods=["POST"])
@login_required
def fulfil_compliance(doc_id):
    user = get_current_user()
    doc = Document.query.get_or_404(doc_id)
    if doc.applicant_id != user.id and user.role != "admin":
        abort(403)
        
    file = request.files.get("file")
    if not file or not file.filename:
        return jsonify({"error": "No file uploaded"}), 400
        
    from werkzeug.utils import secure_filename
    from backend.utils.hashing import sha256_file
    
    safe_name = f"revised_doc_{doc.id}_{secure_filename(file.filename)}"
    save_path = os.path.join(current_app.config["DOCS_FOLDER"], safe_name)
    file.save(save_path)
    
    # Calculate true SHA-256 so integrity checks pass
    new_hash = sha256_file(save_path)
    version_changed = new_hash != doc.original_hash
    doc.file_path = save_path
    doc.original_hash = new_hash

    if version_changed:
        # Require fresh approval for a new document version
        for idx, st in enumerate(doc.approval_steps):
            st.status = "pending" if idx == 0 else "waiting"
            st.acted_at = None
            st.canonical_payload = None
            st.record_hash = None
            st.record_signature = None
            st.tsa_status = None
            st.tsa_token_b64 = None
            st.tsa_serial = None
            st.tsa_gen_time = None
        doc.current_step = 1
        doc.status = "pending"
    else:
        doc.status = "in_progress"
        current_step = ApprovalStep.query.filter_by(document_id=doc.id, step_order=doc.current_step).first()
        if current_step:
            current_step.status = "pending"
        
    append_timeline_event(
        document_id=doc.id,
        user_id=user.id,
        event="COMPLIANCE_FULFILLED",
        details=f"Applicant uploaded corrected document '{secure_filename(file.filename)}'. Returned to current authority for review.",
        ip_address=request.remote_addr
    )
    db.session.commit()
    
    return jsonify({"success": True, "message": "Corrected file uploaded."})
