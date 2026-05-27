from flask import Flask

from .extensions import db, migrate
from .controllers.main_controller import main_bp


def create_app(config_object="config.Config"):
    app = Flask(__name__, template_folder="views/templates", static_folder="views/static")
    app.config.from_object(config_object)

    db.init_app(app)
    migrate.init_app(app, db)

    app.register_blueprint(main_bp)

    from . import models  # noqa: F401

    return app
