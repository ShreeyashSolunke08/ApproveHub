"""
ApproveHub — Application Configuration
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Centralised configuration for the ApproveHub platform. Supports both
local SQLite (development) and cloud PostgreSQL (production) databases
via the DATABASE_URL environment variable.

Environment Variables:
    SECRET_KEY          Flask session encryption key
    DATABASE_URL        PostgreSQL connection string (optional; defaults to SQLite)
"""

import os

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


class Config:
    """Flask application configuration."""

    # Session & CSRF encryption key
    SECRET_KEY = os.environ.get("SECRET_KEY", "approvehub-super-secret-key-2026-edi")

    # Database configuration
    # Normalize hosted PostgreSQL URLs to SQLAlchemy's psycopg3 dialect.
    raw_db_url = os.environ.get("DATABASE_URL")
    if raw_db_url and raw_db_url.startswith("postgres://"):
        raw_db_url = raw_db_url.replace("postgres://", "postgresql://", 1)
    if raw_db_url and raw_db_url.startswith("postgresql://"):
        raw_db_url = raw_db_url.replace("postgresql://", "postgresql+psycopg://", 1)
    SQLALCHEMY_DATABASE_URI = raw_db_url or f"sqlite:///{os.path.join(BASE_DIR, 'approvehub.db')}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = (
        {"pool_pre_ping": True, "pool_recycle": 300, "pool_size": 5, "max_overflow": 2}
        if raw_db_url
        else {"pool_pre_ping": True}
    )

    # Upload directory hierarchy
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    DOCS_FOLDER = os.path.join(UPLOAD_FOLDER, "docs")
    FINAL_FOLDER = os.path.join(UPLOAD_FOLDER, "final")
    ASSETS_FOLDER = os.path.join(UPLOAD_FOLDER, "assets")
    QR_FOLDER = os.path.join(UPLOAD_FOLDER, "qr")
    WORM_FOLDER = os.path.join(UPLOAD_FOLDER, "worm")

    # Cryptographic Audit Integrity (Canonical Signing, RFC 3161 TSA, External Anchoring)
    AUDIT_SIGNING_KEY = os.environ.get("AUDIT_SIGNING_KEY", SECRET_KEY)
    TSA_URL = os.environ.get("TSA_URL", "")
    TSA_TIMEOUT_SECONDS = int(os.environ.get("TSA_TIMEOUT_SECONDS", 5))
    ANCHOR_LOG_PATH = os.environ.get(
        "ANCHOR_LOG_PATH",
        os.path.join(BASE_DIR, "anchors", "anchor_checkpoints.jsonl")
    )
    ANCHOR_WEBHOOK_URL = os.environ.get("ANCHOR_WEBHOOK_URL", "")

    # File upload constraints
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024   # 10 MB maximum upload size
    ALLOWED_EXTENSIONS = {"pdf"}

    # Security parameters
    MAX_PIN_ATTEMPTS = 5                     # Account lockout after N failed PIN attempts
    PIN_LOCKOUT_MINUTES = 15                 # Lockout cooldown duration in minutes
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = (
        os.environ.get("RENDER", "").lower() == "true"
        or os.environ.get("SESSION_COOKIE_SECURE", "").lower() == "true"
    )
    ALLOW_DEMO_LOGIN = (
        os.environ.get("ALLOW_DEMO_LOGIN", "false" if os.environ.get("RENDER") else "true").lower() == "true"
    )
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
