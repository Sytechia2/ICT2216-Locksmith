from flask import Blueprint

from ..security.decorators import login_required

service_bp = Blueprint("service", __name__, url_prefix="/service")


@service_bp.get("")
@service_bp.get("/")
@login_required
def index():
    return {"blueprint": "service"}
