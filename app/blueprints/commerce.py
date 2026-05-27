from flask import Blueprint

from ..security.decorators import login_required

commerce_bp = Blueprint("commerce", __name__, url_prefix="/commerce")


@commerce_bp.get("")
@commerce_bp.get("/")
@login_required
def index():
    return {"blueprint": "commerce"}
