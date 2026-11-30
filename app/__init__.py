"""OOPsVerse Flask application factory, security headers, and CLI management commands."""
import os
from pathlib import Path
import tempfile
import click
from flask import Flask, render_template
from werkzeug.middleware.proxy_fix import ProxyFix
from app.config import CONFIG_MAP
from app.extensions import csrf, db, limiter, login_manager, migrate
from app.models.user import User


def create_app(config_name: str | None = None) -> Flask:
    """Create and configure the OOPsVerse Flask application."""
    is_vercel = bool(os.getenv("VERCEL") or os.getenv("VERCEL_ENV"))
    flask_kwargs: dict[str, object] = {"instance_relative_config": True}
    if is_vercel:
        flask_kwargs["instance_path"] = str(Path(tempfile.gettempdir()) / "instance")
    app = Flask(__name__, **flask_kwargs)

    env_name = config_name or os.getenv("FLASK_ENV") or (
        "production" if os.getenv("VERCEL_ENV") == "production" or is_vercel else "development"
    )
    cfg_cls = CONFIG_MAP.get(env_name, CONFIG_MAP["development"])
    app.config.from_object(cfg_cls)

    try:
        Path(app.instance_path).mkdir(parents=True, exist_ok=True)
        if app.config.get("STORAGE_BACKEND") == "local":
            Path(app.config["LOCAL_STORAGE_DIR"]).mkdir(parents=True, exist_ok=True)
    except OSError:
        app.logger.warning("Skipping directory creation on read-only filesystem.")

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    # Import models so Alembic sees all metadata
    from app import models  # noqa: F401

    @login_manager.user_loader
    def load_user(user_id_token: str):
        if not user_id_token or ":" not in user_id_token:
            return None
        try:
            uid_str, ver_str = user_id_token.split(":", 1)
            uid = int(uid_str)
            ver = int(ver_str)
        except ValueError:
            return None
        user = db.session.get(User, uid)
        if not user or user.session_version != ver or user.status != "active":
            return None
        return user

    # Register blueprints
    from app.main import main_bp
    from app.auth import auth_bp
    from app.students import students_bp
    from app.faculty import faculty_bp
    from app.admin import admin_bp
    from app.learning import learning_bp
    from app.quizzes import quizzes_bp
    from app.compiler import compiler_bp
    from app.storage import storage_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(students_bp)
    app.register_blueprint(faculty_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(learning_bp)
    app.register_blueprint(quizzes_bp)
    app.register_blueprint(compiler_bp)
    app.register_blueprint(storage_bp)

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.errorhandler(403)
    def forbidden(_err):
        return render_template("errors/error.html", code=403, title="Access Denied", message="You do not have permission to access this resource."), 403

    @app.errorhandler(404)
    def not_found(_err):
        return render_template("errors/error.html", code=404, title="Page Not Found", message="The requested page or learning topic could not be found."), 404

    @app.errorhandler(429)
    def too_many_requests(_err):
        return render_template("errors/error.html", code=429, title="Too Many Requests", message="You have made too many requests in a short time. Please wait a moment and try again."), 429

    @app.errorhandler(500)
    def internal_error(_err):
        db.session.rollback()
        return render_template("errors/error.html", code=500, title="Server Error", message="An unexpected server error occurred. Please try again."), 500

    if not app.config.get("TESTING"):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    _register_cli_commands(app)
    return app


def _register_cli_commands(app: Flask) -> None:
    @app.cli.command("init-admin")
    def init_admin_cmd():
        """Provision the Main Admin account securely from environment variables."""
        from app.services.seed_service import provision_main_admin

        email = app.config.get("ADMIN_EMAIL", "").strip().lower()
        password = app.config.get("ADMIN_PASSWORD", "")
        name = app.config.get("ADMIN_NAME", "OOPsVerse Main Administrator")
        if not email or not password:
            raise click.ClickException(
                "ADMIN_EMAIL and ADMIN_PASSWORD environment variables must be set."
            )
        user, created = provision_main_admin(email, password, name)
        state = "Created" if created else "Updated"
        click.echo(f"{state} Main Admin account: {user.email}")

    @app.cli.command("seed-curriculum")
    def seed_curriculum_cmd():
        """Seed the 5 Modules, Units, 43 Java OOP Topics, and Question Bank."""
        from app.services.curriculum_seed import seed_full_curriculum

        counts = seed_full_curriculum()
        click.echo(
            f"Seeded {counts['modules']} modules, {counts['units']} units, "
            f"{counts['topics']} topics, {counts['questions']} questions."
        )

    @app.cli.command("seed-roster")
    def seed_roster_cmd():
        """Seed sample authorized student enrollment entries for demo/testing."""
        from app.services.seed_service import seed_sample_enrollments

        added = seed_sample_enrollments()
        click.echo(f"Added {added} sample student enrollment records.")
