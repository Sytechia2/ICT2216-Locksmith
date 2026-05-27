from flask import Blueprint

from ..security.decorators import role_required

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.get("")
@admin_bp.get("/")
@role_required("admin")
def index():
    return {"blueprint": "admin"}
