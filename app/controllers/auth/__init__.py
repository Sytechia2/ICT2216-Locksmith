"""Auth controllers package.

Splits the former monolithic ``auth_controller`` into focused route modules
(``registration``, ``login``, ``password``, ``invite``, ``profile``) that all
register on the shared ``auth_bp`` / ``profile_bp`` blueprints defined here.
"""
from flask import Blueprint

auth_bp = Blueprint('auth', __name__)
profile_bp = Blueprint('profile', __name__)


@auth_bp.get("")
@auth_bp.get("/")
def index():
    return {"blueprint": "auth"}


# Import the route modules so their handlers register on the blueprints above.
# Imported after the blueprint objects exist to avoid a circular import.
from . import registration, login, password, invite, profile  # noqa: E402,F401

# Re-export the invite helper consumed by the admin staff-invite flow.
from ._helpers import _issue_invite  # noqa: E402,F401

__all__ = ["auth_bp", "profile_bp", "_issue_invite"]