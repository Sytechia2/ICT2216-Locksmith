from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix

from .blueprints import admin_bp, auth_bp, catalogue_bp, commerce_bp, service_bp, support_bp
from .controllers.main_controller import main_bp
from .errors import register_error_handlers
from .extensions import csrf, db, migrate
from .security.headers import apply_security_headers


def create_app(config_object="config.Config"):
    app = Flask(__name__, template_folder="views/templates", static_folder="views/static")
    app.config.from_object(config_object)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    csrf.init_app(app)
    db.init_app(app)
    migrate.init_app(app, db)

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(catalogue_bp)
    app.register_blueprint(commerce_bp)
    app.register_blueprint(service_bp)
    app.register_blueprint(support_bp)
    app.register_blueprint(admin_bp)

    app.after_request(apply_security_headers)
    register_error_handlers(app)

    from . import models  # noqa: F401

    return app
