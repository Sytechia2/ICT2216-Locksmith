from .admin import admin_bp
from .auth import auth_bp
from .catalogue import catalogue_bp
from .commerce import commerce_bp
from .jobs import jobs_bp
from .reviews import reviews_bp
from .service import service_bp
from .support import support_bp

__all__ = [
    "admin_bp",
    "auth_bp",
    "catalogue_bp",
    "commerce_bp",
    "jobs_bp",
    "reviews_bp",
    "service_bp",
    "support_bp",
]
