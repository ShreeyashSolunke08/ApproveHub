"""
ApproveHub — Institutional Fixtures & Demo Seeder
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Seeds baseline institutional entities, departments, role accounts,
digital signature assets, and initial sample documents for evaluation
and demonstration workflows.

Author: Shreeyash Solunke
Institution: VIT Pune, Department of Information Technology
"""

import os
import pymupdf
from PIL import Image, ImageDraw
from datetime import datetime, timezone, timedelta
from backend.models import db, Institution, User, Document, ApprovalStep, Timeline
from backend.utils.hashing import sha256_file, generate_record_hash
from backend.utils.stamping import stamp_final_document

def create_sample_pdf(filepath):
    """
    Creates a clean official university template PDF using PyMuPDF.
    """
    os.makedirs(os.path.dirname(filepath), exist_ok=True)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)  # Standard A4 (points)

    # Draw header banner
    banner_rect = pymupdf.Rect(36, 36, 559, 105)
    page.draw_rect(banner_rect, color=(0.06, 0.46, 0.43), fill=(0.95, 0.98, 0.97), width=1.5)
    page.insert_text(pymupdf.Point(52, 64), "VISHWAKARMA INSTITUTE OF TECHNOLOGY, PUNE", fontsize=13, fontname="helv", color=(0.04, 0.15, 0.19))
    page.insert_text(pymupdf.Point(52, 80), "Department of Information Technology — EDI Academic Office", fontsize=9.5, fontname="helv", color=(0.06, 0.46, 0.43))
    page.insert_text(pymupdf.Point(52, 94), "Official Document Approval & Tamper-Evident Verification Slip", fontsize=8.5, fontname="helv", color=(0.37, 0.44, 0.46))

    # Document body
    page.insert_text(pymupdf.Point(52, 145), "APPLICATION FOR BONAFIDE & NOC CERTIFICATE", fontsize=12, fontname="helv", color=(0.04, 0.15, 0.19))
    
    body_lines = [
        "To,",
        "The Head of Department / Academic Dean,",
        "Department of Information Technology, VIT Pune.",
        "",
        "Respected Sir/Madam,",
        "",
        "I am submitting this official request for institutional approval and issuance of my Bonafide",
        "Certificate for the academic year 2026. All required credentials and semester enrollment",
        "details have been verified against the college ERP records.",
        "",
        "Student Name   : Shreeyash Solunke",
        "PRN / Roll No  : 2026-IT-0412",
        "Branch / Class : B.Tech Information Technology (F.Y.)",
        "Purpose        : Industry Internship & Project Evaluation",
        "",
        "Kindly review, approve, and apply the official digital authority signatures and departmental stamps.",
        "",
        "Yours obediently,",
        "Shreeyash Solunke (Applicant)",
        "------------------------------------------------------------------------------------------------------------------"
    ]
    
    y = 175
    for line in body_lines:
        page.insert_text(pymupdf.Point(52, y), line, fontsize=9.5, fontname="helv", color=(0.15, 0.2, 0.25))
        y += 18
        
    # Printable marks area guideline
    footer_box = pymupdf.Rect(45, 620, 550, 780)
    page.draw_rect(footer_box, color=(0.7, 0.8, 0.8), width=0.8, dashes="[3 3]")
    page.insert_text(pymupdf.Point(55, 635), "AUTHORITY STAMPS & ENDORSEMENT ZONE (ApproveHub Protected)", fontsize=7.5, fontname="helv", color=(0.4, 0.5, 0.5))

    doc.save(filepath)
    doc.close()
    return filepath

def ensure_default_signature(user):
    """
    Creates an authentic, crisp transparent signature asset for seed approvers if not present.
    """
    upload_dir = os.path.join("uploads", "assets")
    os.makedirs(upload_dir, exist_ok=True)
    target_path = os.path.join(upload_dir, f"sig_{user.id}_default.png")
    
    if not os.path.exists(target_path):
        img = Image.new("RGBA", (260, 80), (255, 255, 255, 0))
        d = ImageDraw.Draw(img)
        # Smooth authentic signature stroke
        points1 = [(25, 45), (45, 22), (65, 52), (90, 26), (115, 48), (145, 24), (175, 50), (210, 32), (240, 44)]
        points2 = [(35, 58), (95, 60), (165, 59), (245, 56)]
        d.line(points1, fill=(15, 23, 42, 245), width=3, joint="curve")
        d.line(points2, fill=(15, 23, 42, 220), width=2, joint="curve")
        img.save(target_path, format="PNG")
        
    if not user.signature_path or not os.path.exists(user.signature_path):
        user.signature_path = target_path

def seed_database(app):
    """
    Populates database with initial institutional hierarchy, sample users, and demo workflow.
    """
    with app.app_context():
        db.create_all()

        # Automatic schema sync for SQLite and PostgreSQL (inspect first to avoid Postgres error logs)
        from sqlalchemy import inspect, text
        from backend.models import generate_node_uid, generate_user_uid
        inspector = inspect(db.engine)
        column_cache = {}
        for table, col, col_type in [
            ('institutions', 'node_uid', 'VARCHAR(36)'),
            ('institutions', 'org_type', 'VARCHAR(40) DEFAULT \'college\''),
            ('institutions', 'parent_node_id', 'INTEGER'),
            ('institutions', 'invite_code', 'VARCHAR(32)'),
            ('institutions', 'creator_id', 'INTEGER'),
            ('users', 'user_uid', 'VARCHAR(36)'),
            ('users', 'email_verified', 'BOOLEAN DEFAULT FALSE'),
            ('users', 'email_verification_token', 'VARCHAR(100)'),
            ('users', 'google_email', 'VARCHAR(120)'),
            ('documents', 'qr_size', 'FLOAT DEFAULT 54.0'),
            ('approval_steps', 'width_pts', 'FLOAT DEFAULT 140.0'),
            ('approval_steps', 'height_pts', 'FLOAT DEFAULT 50.0'),
        ]:
            if not inspector.has_table(table):
                continue
            if table not in column_cache:
                column_cache[table] = {c["name"] for c in inspector.get_columns(table)}
            if col not in column_cache[table]:
                db.session.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {col_type}"))
                column_cache[table].add(col)
        db.session.commit()

        # Backfill non-integer nodal & user UIDs for any existing records
        for existing_inst in Institution.query.all():
            changed = False
            if not existing_inst.node_uid:
                existing_inst.node_uid = generate_node_uid(existing_inst.code)
                changed = True
            if not existing_inst.org_type:
                existing_inst.org_type = "college"
                changed = True
            if changed:
                db.session.add(existing_inst)
        for existing_user in User.query.all():
            if not existing_user.user_uid:
                existing_user.user_uid = generate_user_uid(existing_user.role)
                db.session.add(existing_user)
        db.session.commit()
        
        # 1. Institution
        inst = Institution.query.first()
        if not inst:
            inst = Institution(
                name="Vishwakarma Institute of Technology, Pune",
                code="VITP",
                invite_code="VITP-2026",
                sequential_enforced=True,
                require_pin=True,
                auto_expire_days=14
            )
            db.session.add(inst)
            db.session.commit()
        elif not inst.invite_code:
            inst.invite_code = "VITP-2026"
            db.session.commit()
            
        # 2. Users
        if User.query.count() == 0:
            users_data = [
                {
                    "name": "Shreeyash Solunke",
                    "email": "shreeyash@vit.edu",
                    "role": "applicant",
                    "department": "Information Technology",
                    "designation": "Student (F.Y. B.Tech)"
                },
                {
                    "name": "Prof. Meera Kulkarni",
                    "email": "prof.kulkarni@vit.edu",
                    "role": "approver",
                    "department": "Information Technology",
                    "designation": "Faculty Guide"
                },
                {
                    "name": "Dr. R. Patil",
                    "email": "dr.patil@vit.edu",
                    "role": "approver",
                    "department": "Information Technology",
                    "designation": "HOD - IT"
                },
                {
                    "name": "Institutional Admin",
                    "email": "admin@vit.edu",
                    "role": "admin",
                    "department": "Administration",
                    "designation": "System Controller"
                }
            ]
            
            created_users = {}
            for u in users_data:
                user_obj = User(
                    institution_id=inst.id,
                    name=u["name"],
                    email=u["email"],
                    role=u["role"],
                    department=u["department"],
                    designation=u["designation"]
                )
                user_obj.set_password("password123")
                user_obj.set_pin("1234")
                db.session.add(user_obj)
                created_users[u["email"]] = user_obj
                
            db.session.commit()

        # Ensure all approvers have default signature files assigned
        for appr in User.query.filter(User.role.in_(["approver", "admin"])).all():
            ensure_default_signature(appr)
        db.session.commit()

        sample_pdf_path = os.path.join(app.config["DOCS_FOLDER"], "bonafide_request.pdf")
        if not os.path.exists(sample_pdf_path):
            create_sample_pdf(sample_pdf_path)
        valid_sample_hash = sha256_file(sample_pdf_path)

        # Heal stale or cross-directory document file paths if files moved/mirrored
        for d in Document.query.all():
            if not d.file_path or not os.path.exists(d.file_path):
                bname = os.path.basename(d.file_path) if d.file_path else "bonafide_request.pdf"
                cand = os.path.join(app.config["DOCS_FOLDER"], bname)
                if os.path.exists(cand):
                    d.file_path = cand
                else:
                    d.file_path = sample_pdf_path
                    d.original_hash = valid_sample_hash
        db.session.commit()
            
        # 3. Create sample document if none exists
        if Document.query.count() == 0:
            orig_hash = valid_sample_hash
            
            shreeyash = User.query.filter_by(email="shreeyash@vit.edu").first()
            prof = User.query.filter_by(email="prof.kulkarni@vit.edu").first()
            hod = User.query.filter_by(email="dr.patil@vit.edu").first()
            
            doc1 = Document(
                institution_id=inst.id,
                applicant_id=shreeyash.id,
                title="Bonafide Certificate Request",
                file_path=sample_pdf_path,
                original_hash=orig_hash,
                status="in_progress",
                current_step=2,
                total_steps=2
            )
            db.session.add(doc1)
            db.session.commit()
            
            now = datetime.now(timezone.utc)
            
            # Step 1: Approved by Prof. Meera Kulkarni
            step1 = ApprovalStep(
                document_id=doc1.id,
                approver_id=prof.id,
                step_order=1,
                mark_type="signature",
                page_no=1,
                pos_x=0.10,
                pos_y=0.77,
                status="approved",
                approval_no="AH-26-IT-0412-7KQ3",
                acted_at=now - timedelta(hours=2),
                remark="Verified academic eligibility. Approved."
            )
            step1.record_hash = generate_record_hash(doc1.id, 1, prof.id, step1.approval_no, (now - timedelta(hours=2)).isoformat())
            db.session.add(step1)
            
            # Step 2: Waiting for HOD (Dr. R. Patil)
            step2 = ApprovalStep(
                document_id=doc1.id,
                approver_id=hod.id,
                step_order=2,
                mark_type="stamp",
                page_no=1,
                pos_x=0.55,
                pos_y=0.77,
                status="pending",
                approval_no="AH-26-IT-0412-9LM4"
            )
            db.session.add(step2)
            
            # Timeline events
            tl1 = Timeline(
                document_id=doc1.id,
                user_id=shreeyash.id,
                event="DOCUMENT_UPLOADED",
                details=f"Document '{doc1.title}' submitted. Fingerprint: {orig_hash[:16]}...",
                timestamp=now - timedelta(hours=3)
            )
            tl2 = Timeline(
                document_id=doc1.id,
                user_id=prof.id,
                event="STEP_APPROVED",
                details=f"Approved by {prof.name} ({prof.designation}). Moved to HOD.",
                timestamp=now - timedelta(hours=2)
            )
            db.session.add_all([tl1, tl2])
            db.session.commit()
            print("Database successfully seeded with realistic fixtures!")
