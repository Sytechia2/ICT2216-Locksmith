from flask import Blueprint

from ..security.decorators import login_required

support_bp = Blueprint("support", __name__, url_prefix="/support")


@support_bp.get("")
@support_bp.get("/")
@login_required
def index():
    return {"blueprint": "support"}
