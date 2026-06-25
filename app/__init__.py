import logging
import os
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler

from flask import Flask, g, redirect, render_template, session, url_for
from flask_session import Session
from werkzeug.middleware.proxy_fix import ProxyFix

from .blueprints import (
    admin_bp,
    catalogue_bp,
    commerce_bp,
    jobs_bp,
    reviews_bp,
    service_bp,
    support_bp,
)
from .controllers.auth_controller import auth_bp, profile_bp
from .controllers.main_controller import main_bp
from .errors import register_error_handlers
from .extensions import csrf, db, limiter, mail, migrate
from .security.headers import apply_security_headers

basedir = os.path.abspath(os.path.dirname(__file__))

_IDLE_TIMEOUT = 30 * 60
_ABSOLUTE_TIMEOUT = 12 * 60 * 60


def create_app(config_object="config.Config"):
    app = Flask(__name__, template_folder="views/templates", static_folder="views/static")
    app.config.from_object(config_object)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    if app.config.get("SESSION_TYPE") == "filesystem":
        if app.config.get("TESTING"):
            app.config["SESSION_FILE_DIR"] = os.path.join(app.instance_path, "test_flask_session")
        os.makedirs(app.config["SESSION_FILE_DIR"], exist_ok=True)

    csrf.init_app(app)
    db.init_app(app)
    migrate.init_app(app, db)
    mail.init_app(app)
    limiter.init_app(app)
    Session(app)

    audit_logger = logging.getLogger("audit")
    if not audit_logger.handlers:
        audit_logger.setLevel(logging.INFO)
        audit_logger.propagate = False
        fh = RotatingFileHandler(
            os.path.join(basedir, "audit.log"),
            maxBytes=10_000_000,
            backupCount=5,
        )
        fh.setFormatter(logging.Formatter("%(message)s"))
        audit_logger.addHandler(fh)

    @app.before_request
    def check_session():
        user_id = session.get("user_id")
        if not user_id:
            return

        now = datetime.now(timezone.utc)

        last_active = session.get("last_active")
        if last_active:
            last_dt = datetime.fromisoformat(last_active)
            if (now - last_dt).total_seconds() > _IDLE_TIMEOUT:
                session.clear()
                return redirect(url_for("auth.login"))

        created_at = session.get("created_at")
        if created_at:
            created_dt = datetime.fromisoformat(created_at)
            if (now - created_dt).total_seconds() > _ABSOLUTE_TIMEOUT:
                session.clear()
                return redirect(url_for("auth.login"))

        from app.models.user import User

        user = db.session.get(User, user_id)
        if user is None or not user.is_active or session.get("session_version") != user.session_version:
            session.clear()
            return redirect(url_for("auth.login"))

        # Role is resolved server-side from the DB each request - never trusted
        # from the cookie. role_required() reads this.
        g.role = user.role

        session["last_active"] = now.isoformat()

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(profile_bp)
    app.register_blueprint(catalogue_bp)
    app.register_blueprint(commerce_bp)
    app.register_blueprint(jobs_bp)
    app.register_blueprint(service_bp)
    app.register_blueprint(support_bp)
    app.register_blueprint(reviews_bp)
    app.register_blueprint(admin_bp)

    @app.context_processor
    def storefront_context():
        cart = session.get("cart")
        cart_count = 0
        if isinstance(cart, dict):
            for quantity in cart.values():
                try:
                    parsed_quantity = int(quantity)
                except (TypeError, ValueError):
                    continue
                if parsed_quantity > 0:
                    cart_count += parsed_quantity
        return {"cart_count": cart_count}

    @app.errorhandler(429)
    def too_many_requests(e):
        return render_template("errors/429.html"), 429

    app.after_request(apply_security_headers)
    register_error_handlers(app)

    from . import models  # noqa: F401
    from .seed.cli import register_cli

    register_cli(app)

    return app
