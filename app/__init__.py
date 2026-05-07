from flask import Flask

from .extensions import db
from .controllers.main_controller import main_bp


def create_app(config_object="config.Config"):
    app = Flask(__name__, template_folder="views/templates", static_folder="views/static")
    app.config.from_object(config_object)

    db.init_app(app)

    app.register_blueprint(main_bp)

    with app.app_context():
        db.create_all()

    return app
