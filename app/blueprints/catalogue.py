from flask import Blueprint

catalogue_bp = Blueprint("catalogue", __name__, url_prefix="/catalogue")


@catalogue_bp.get("")
@catalogue_bp.get("/")
def index():
    return {"blueprint": "catalogue"}
