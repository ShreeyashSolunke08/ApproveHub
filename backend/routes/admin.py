import csv
import io
from flask import Blueprint, render_template, request, redirect, url_for, jsonify, Response
from backend.models import db, User, Document, ApprovalStep, Timeline, Institution
from backend.utils.security import login_required, role_required, get_current_user
from backend.utils.audit_integrity import (
    append_timeline_event,
    verify_timeline_chain,
    verify_external_anchors,
    anchor_checkpoint,
)

admin_bp = Blueprint("admin", __name__)

def _get_user_institution(user):
    """Resolve the Institution node belonging to the current admin user."""
    if user.institution_id:
        inst = db.session.get(Institution, user.institution_id)
        if inst:
            return inst
    return Institution.query.first()

@admin_bp.route("/admin")
@login_required
@role_required("admin")
def admin_dashboard():
    user = get_current_user()
    inst = _get_user_institution(user)
    inst_id = inst.id if inst else None

    doc_q = Document.query.filter_by(institution_id=inst_id) if inst_id else Document.query
    user_q = User.query.filter_by(institution_id=inst_id) if inst_id else User.query
    tl_q = (
        Timeline.query.join(Document, Timeline.document_id == Document.id)
        .filter(Document.institution_id == inst_id)
        if inst_id else Timeline.query
    )

    total_requests = doc_q.count()
    pending_count = doc_q.filter(Document.status.in_(["pending", "in_progress"])).count()
    compliance_count = doc_q.filter_by(status="compliance").count()
    approved_count = doc_q.filter_by(status="approved").count()
    rejected_count = doc_q.filter_by(status="rejected").count()
    total_people = user_q.count()
    
    recent_activity = tl_q.order_by(Timeline.timestamp.desc()).limit(12).all()
    
    return render_template(
        "admin_dashboard.html",
        user=user,
        institution=inst,
        total_requests=total_requests,
        pending_count=pending_count,
        compliance_count=compliance_count,
        approved_count=approved_count,
        rejected_count=rejected_count,
        total_people=total_people,
        recent_activity=recent_activity
    )

@admin_bp.route("/admin/documents")
@login_required
@role_required("admin")
def admin_documents():
    user = get_current_user()
    inst = _get_user_institution(user)
    inst_id = inst.id if inst else None
    status_filter = request.args.get("status", "all")
    search_q = request.args.get("q", "").strip().lower()

    base_q = Document.query.filter_by(institution_id=inst_id) if inst_id else Document.query
    query = base_q

    if status_filter != "all":
        if status_filter == "pending":
            query = query.filter(Document.status.in_(["pending", "in_progress"]))
        else:
            query = query.filter_by(status=status_filter)

    all_docs = query.order_by(Document.created_at.desc()).all()

    if search_q:
        docs = [d for d in all_docs if (search_q in d.title.lower() or search_q in d.applicant.name.lower() or str(d.id) == search_q)]
    else:
        docs = all_docs

    counts = {
        "all": base_q.count(),
        "pending": base_q.filter(Document.status.in_(["pending", "in_progress"])).count(),
        "approved": base_q.filter_by(status="approved").count(),
        "compliance": base_q.filter_by(status="compliance").count(),
        "rejected": base_q.filter_by(status="rejected").count(),
    }

    return render_template(
        "admin_documents.html",
        user=user,
        documents=docs,
        status_filter=status_filter,
        search_q=search_q,
        counts=counts
    )

@admin_bp.route("/admin/documents/<int:doc_id>/revoke", methods=["POST"])
@login_required
@role_required("admin")
def revoke_document(doc_id):
    """
    Cryptographic Revocation:
    Allows institutional administrators to invalidate / revoke an approved document.
    Flags the document as 'revoked', logs the revocation in the immutable audit trail,
    and updates public verification to indicate invalidity.
    """
    user = get_current_user()
    document = Document.query.get_or_404(doc_id)
    if user.institution_id and document.institution_id and document.institution_id != user.institution_id:
        return redirect(url_for("admin.admin_documents"))
    reason = request.form.get("reason", "").strip() or "Administrative revocation due to policy/compliance discrepancy."
    
    try:
        from datetime import datetime, timezone
        from backend.utils.audit_integrity import sign_canonical_record

        revocation_payload = {
            "schema": "approvehub.revocation.v1",
            "document_id": document.id,
            "institution_id": document.institution_id,
            "final_hash": document.final_hash or "",
            "revoked_by_id": user.id,
            "revoked_by_email": user.email,
            "reason": reason,
            "revoked_at": datetime.now(timezone.utc).isoformat(),
        }
        _, rev_hash, rev_sig = sign_canonical_record(revocation_payload)

        document.status = "revoked"
        tl = append_timeline_event(
            document_id=document.id,
            user_id=user.id,
            event="DOCUMENT_REVOKED",
            details=(
                f"Document certificate revoked by Administrator {user.name}. "
                f"Reason: {reason} | rev_hash={rev_hash[:16]}... rev_sig={rev_sig[:16]}..."
            ),
            ip_address=request.remote_addr
        )
        db.session.commit()
        anchor_checkpoint(
            document_id=document.id,
            final_hash=document.final_hash,
            timeline_head_hash=tl.entry_hash,
            reason="document_revoked",
        )
        return redirect(request.referrer or url_for("admin.admin_documents"))
    except Exception as e:
        db.session.rollback()
        return redirect(request.referrer or url_for("admin.admin_documents"))

@admin_bp.route("/admin/hierarchy")
@login_required
@role_required("admin")
def hierarchy_builder():
    user = get_current_user()
    inst = _get_user_institution(user)
    inst_id = inst.id if inst else None
    approver_q = User.query.filter_by(role="approver")
    if inst_id:
        approver_q = approver_q.filter_by(institution_id=inst_id)
    approvers = approver_q.all()
    departments = {}
    for a in approvers:
        dept = a.department or "General"
        desig = a.designation or "Authority"
        if dept not in departments:
            departments[dept] = {}
        if desig not in departments[dept]:
            departments[dept][desig] = []
        departments[dept][desig].append(a)
        
    return render_template("admin_hierarchy.html", user=user, departments=departments)

@admin_bp.route("/admin/people", methods=["GET", "POST"])
@login_required
@role_required("admin")
def people_management():
    user = get_current_user()
    inst = _get_user_institution(user)
    inst_id = inst.id if inst else None
    search_q = request.args.get("q", "").strip().lower()

    if request.method == "POST":
        action = request.form.get("action")
        target_id = request.form.get("user_id")
        target_user = db.session.get(User, int(target_id)) if target_id and str(target_id).isdigit() else None
        if target_user and (not inst_id or target_user.institution_id == inst_id) and action == "toggle_active":
            target_user.is_active = not target_user.is_active
            db.session.commit()

    user_q = User.query.filter_by(institution_id=inst_id) if inst_id else User.query
    all_users = user_q.order_by(User.id.asc()).all()
    if search_q:
        users = [u for u in all_users if (search_q in u.name.lower() or search_q in u.email.lower() or search_q in (u.department or '').lower())]
    else:
        users = all_users

    return render_template("admin_people.html", user=user, users=users, search_q=search_q)

@admin_bp.route("/admin/audit")
@login_required
@role_required("admin")
def audit_log():
    user = get_current_user()
    inst = _get_user_institution(user)
    inst_id = inst.id if inst else None
    tl_q = (
        Timeline.query.join(Document, Timeline.document_id == Document.id)
        .filter(Document.institution_id == inst_id)
        if inst_id else Timeline.query
    )
    logs = tl_q.order_by(Timeline.timestamp.desc()).limit(100).all()
    chain_status = verify_timeline_chain()
    anchor_status = verify_external_anchors()
    return render_template(
        "admin_audit.html",
        user=user,
        logs=logs,
        chain_status=chain_status,
        anchor_status=anchor_status,
    )


@admin_bp.route("/api/admin/audit/verify", methods=["GET"])
@login_required
@role_required("admin")
def api_verify_audit_integrity():
    """Verify hash-chained Timeline integrity and external anchor checkpoints."""
    chain_status = verify_timeline_chain()
    anchor_status = verify_external_anchors()
    return jsonify({
        "chain": chain_status,
        "anchors": anchor_status,
        "overall_valid": chain_status["valid"] and anchor_status["valid"],
    })


@admin_bp.route("/admin/audit/anchor", methods=["POST"])
@login_required
@role_required("admin")
def create_manual_anchor():
    """Create an immediate external anchor checkpoint for the current audit log head."""
    anchor_checkpoint(reason="manual_admin_checkpoint")
    return redirect(url_for("admin.audit_log"))

@admin_bp.route("/admin/audit/export.csv")
@login_required
@role_required("admin")
def export_audit_csv():
    user = get_current_user()
    inst = _get_user_institution(user)
    inst_id = inst.id if inst else None
    tl_q = (
        Timeline.query.join(Document, Timeline.document_id == Document.id)
        .filter(Document.institution_id == inst_id)
        if inst_id else Timeline.query
    )
    logs = tl_q.order_by(Timeline.timestamp.desc()).all()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "Timestamp (UTC)", "Document ID", "Actor", "Event", "Details", "IP Address"])
    
    for l in logs:
        writer.writerow([
            l.id,
            l.timestamp.isoformat() if l.timestamp else "",
            l.document_id,
            l.user.name if l.user else "System",
            l.event,
            l.details,
            l.ip_address or ""
        ])
        
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=approvehub_audit_log.csv"}
    )

@admin_bp.route("/admin/settings", methods=["GET", "POST"])
@login_required
@role_required("admin")
def institution_settings():
    user = get_current_user()
    inst = _get_user_institution(user)
    if not inst:
        inst = Institution(name="VIT Pune", code="VITP")
        db.session.add(inst)
        db.session.commit()
        
    if request.method == "POST":
        inst.name = request.form.get("name", inst.name)
        inst.sequential_enforced = bool(request.form.get("sequential_enforced"))
        inst.require_pin = bool(request.form.get("require_pin"))
        inst.auto_expire_days = int(request.form.get("auto_expire_days", 14))
        db.session.commit()
        return redirect(url_for("admin.institution_settings"))
        
    return render_template("admin_settings.html", user=user, institution=inst)
