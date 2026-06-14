from flask import Blueprint, g, jsonify, render_template

from ..extensions import db
from ..models.user import User
from ..security.decorators import role_required

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    role = getattr(g, "role", None)
    if role in {"Admin", "Technician"}:
        return render_template("index.html", title=f"{role} Workspace")
    if role == "Customer":
        return render_template("index.html", title="Your Account")
    return render_template("index.html", title="Teo Locksmith")


@main_bp.route("/healthz")
def healthz():
    return {"status": "ok"}


@main_bp.route("/users", methods=["GET"])
@role_required("Admin")
def list_users():
    users = User.query.all()
    return jsonify([u.to_dict() for u in users])


@main_bp.route("/users", methods=["POST"])
@role_required("Admin")
def create_user():
    data = request.get_json() or {}
    user = User(username=data.get("username"), email=data.get("email"))
    db.session.add(user)
    db.session.commit()
    return jsonify(user.to_dict()), 201

