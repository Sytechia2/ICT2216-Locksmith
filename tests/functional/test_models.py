from uuid import UUID

from app.extensions import db
from app.models import User


def test_user_id_is_uuid(app):
    with app.app_context():
        user = User(username="charlie", email="charlie@example.com")
        db.session.add(user)
        db.session.commit()

        assert UUID(user.id).version == 4
