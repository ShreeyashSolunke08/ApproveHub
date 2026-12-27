"""
ApproveHub — Application Factory
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Flask application factory for the ApproveHub institutional document
approval and cryptographic verification platform.

This module creates and configures the Flask application instance,
registers all route blueprints, initialises the database, and seeds
institutional fixture data.

Author: Shreeyash Solunke
Institution: VIT Pune, Department of Information Technology
"""

import os
import logging
from flask import Flask, render_template, send_from_directory
from backend.config import Config
from backend.models import db
from backend.routes.auth import auth_bp
from backend.routes.documents import documents_bp
from backend.routes.approvals import approvals_bp
from backend.routes.verification import verification_bp
from backend.routes.admin import admin_bp
from backend.utils.security import get_current_user
from backend.fixtures import seed_database

# Configure application-wide logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("approvehub")


def _ensure_integrity_columns():
    """Idempotently add new cryptographic audit columns to existing databases."""
    from sqlalchemy import inspect, text
    inspector = inspect(db.engine)
    dt_type = "TIMESTAMP" if db.engine.dialect.name == "postgresql" else "DATETIME"
    migrations = {
        "documents": [
            ("worm_path", "VARCHAR(255)"),
            ("worm_locked_at", dt_type),
            ("anchor_hash", "VARCHAR(64)"),
            ("anchored_at", dt_type),
        ],
        "approval_steps": [
            ("canonical_payload", "TEXT"),
            ("record_signature", "VARCHAR(64)"),
            ("tsa_status", "VARCHAR(32)"),
            ("tsa_url", "VARCHAR(255)"),
            ("tsa_token_b64", "TEXT"),
            ("tsa_serial", "VARCHAR(64)"),
            ("tsa_gen_time", "VARCHAR(40)"),
        ],
        "timeline": [
            ("prev_hash", "VARCHAR(64)"),
            ("entry_hash", "VARCHAR(64)"),
        ],
    }
    for table_name, columns in migrations.items():
        if not inspector.has_table(table_name):
            continue
        existing = {col["name"] for col in inspector.get_columns(table_name)}
        for col_name, col_type in columns:
            if col_name not in existing:
                db.session.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_type}"))
    db.session.commit()


def create_app():
    """
    Application factory that creates and configures the Flask application.

    Returns:
        Flask: Fully configured Flask application instance with all
        blueprints registered, database initialised, and fixtures seeded.
    """
    template_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "web", "templates"))
    static_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "web", "static"))

    app = Flask(
        __name__,
        template_folder=template_dir,
        static_folder=static_dir
    )
    app.config.from_object(Config)

    # Ensure all upload directories exist on startup
    for folder in [
        app.config["UPLOAD_FOLDER"],
        app.config["DOCS_FOLDER"],
        app.config["FINAL_FOLDER"],
        app.config["ASSETS_FOLDER"],
        app.config["QR_FOLDER"],
        app.config["WORM_FOLDER"],
        os.path.dirname(os.path.abspath(app.config["ANCHOR_LOG_PATH"])),
    ]:
        os.makedirs(folder, exist_ok=True)

    # Initialise database extension
    db.init_app(app)

    # Enable SQLite WAL mode and foreign key constraints for durable persistence
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        from sqlalchemy import event
        with app.app_context():
            @event.listens_for(db.engine, "connect")
            def set_sqlite_pragma(dbapi_connection, connection_record):
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA synchronous=NORMAL")
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.close()

    # Register route blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(documents_bp)
    app.register_blueprint(approvals_bp)
    app.register_blueprint(verification_bp)
    app.register_blueprint(admin_bp)
    logger.info("All route blueprints registered successfully.")

    # Global template context processor — injects current user and
    # Google Search Console verification token into every template
    @app.context_processor
    def inject_user():
        return {
            "current_user": get_current_user(),
            "google_site_verification": os.environ.get("GOOGLE_SITE_VERIFICATION", "")
        }

    # SEO crawling endpoints — serve robots.txt and sitemap.xml
    # with correct MIME types for search engine indexing
    @app.route("/robots.txt")
    def robots_txt():
        """Serve robots.txt for search engine crawlers."""
        return send_from_directory(app.static_folder, "robots.txt", mimetype="text/plain")

    @app.route("/sitemap.xml")
    def sitemap_xml():
        """Serve XML sitemap for search engine indexing."""
        return send_from_directory(app.static_folder, "sitemap.xml", mimetype="application/xml")

    @app.route("/google<token>.html")
    def google_verification_file(token):
        """Serve Google Search Console HTML verification file."""
        filename = f"google{token}.html"
        return send_from_directory(app.static_folder, filename, mimetype="text/html")

    @app.route("/health")
    def health_check():
        """Operational health check endpoint verifying app and database connectivity."""
        from datetime import datetime, timezone
        from flask import jsonify
        from sqlalchemy import text
        try:
            db.session.execute(text("SELECT 1"))
            return jsonify({
                "status": "ok",
                "database": "connected",
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }), 200
        except Exception as exc:
            logger.error("Health check failed: %s", exc)
            return jsonify({"status": "error", "database": "disconnected"}), 503

    @app.after_request
    def apply_security_headers(response):
        """Apply baseline HTTP security headers across all responses."""
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=()")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline' https://unpkg.com https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com data:; "
            "img-src 'self' data: blob: https:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'self';"
        )
        return response

    # Custom error handlers with professional error pages
    @app.errorhandler(403)
    def forbidden(e):
        """Handle 403 Forbidden errors."""
        return render_template("403.html"), 403

    @app.errorhandler(404)
    def page_not_found(e):
        """Handle 404 Not Found errors."""
        return render_template("404.html"), 404

    @app.errorhandler(500)
    def internal_server_error(e):
        """Handle 500 Internal Server errors."""
        logger.error("Internal server error: %s", str(e))
        return render_template("500.html", error=str(e)), 500

    # Initialise database schema and seed institutional fixtures
    with app.app_context():
        db.create_all()
        _ensure_integrity_columns()
        from backend.utils.audit_integrity import backfill_timeline_chain
        backfill_timeline_chain()
        seed_database(app)
        logger.info("Database initialised and fixtures seeded.")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
