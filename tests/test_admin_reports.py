import pytest
from app.models.user import User
from app.models.audit_log import AuditLog
from app.extensions import db
from datetime import datetime, timezone
import json
import csv
from io import StringIO

def make_test_users(app):
    with app.app_context():
        # Create customer
        customer = User(username="cust", email="cust@example.com", first_name="C", role="Customer", is_verified=True, phone="123", address="123", date_of_birth=datetime(2000, 1, 1).date())
        customer.set_password("Password123!")
        db.session.add(customer)
        
        # Create tech
        tech = User(username="tech", email="tech@example.com", first_name="T", role="Technician", is_verified=True, phone="123", address="123", date_of_birth=datetime(2000, 1, 1).date())
        tech.set_password("Password123!")
        db.session.add(tech)
        
        # Create admin
        admin = User(username="admin", email="admin@example.com", first_name="A", role="Admin", is_verified=True, phone="123", address="123", date_of_birth=datetime(2000, 1, 1).date())
        admin.set_password("Password123!")
        db.session.add(admin)
        db.session.commit()

def test_admin_reports_access(client, app):
    make_test_users(app)
    
    # Test that unauthenticated gets redirected
    resp = client.get("/admin/reports")
    assert resp.status_code == 302
    assert "/auth/login" in resp.headers["Location"]
    
    # Test Customer access
    with app.app_context():
        customer = db.session.query(User).filter_by(role="Customer").first()
        with client.session_transaction() as sess:
            sess["user_id"] = customer.id
            sess["session_version"] = customer.session_version
    
    resp = client.get("/admin/reports")
    assert resp.status_code == 403
    
    with client.session_transaction() as sess:
        sess.clear()
    
    # Test Technician access
    with app.app_context():
        tech = db.session.query(User).filter_by(role="Technician").first()
        with client.session_transaction() as sess:
            sess["user_id"] = tech.id
            sess["session_version"] = tech.session_version
        
    resp = client.get("/admin/reports")
    assert resp.status_code == 403
    
    with client.session_transaction() as sess:
        sess.clear()
    
    # Test Admin access
    with app.app_context():
        admin = db.session.query(User).filter_by(role="Admin").first()
        # Admin requires TOTP by default, but we can bypass or set a session directly
        # Let's manually set user_id in session to avoid TOTP
        with client.session_transaction() as sess:
            sess["user_id"] = admin.id
            sess["session_version"] = admin.session_version
        
    resp = client.get("/admin/reports")
    assert resp.status_code == 200

def test_admin_reports_export_creates_audit_log(client, app):
    make_test_users(app)
    with app.app_context():
        admin = db.session.query(User).filter_by(role="Admin").first()
        admin_id = admin.id
        with client.session_transaction() as sess:
            sess["user_id"] = admin_id
            sess["session_version"] = admin.session_version
        
    # Check current audit log count for this action
    with app.app_context():
        initial_count = db.session.query(AuditLog).filter_by(action="reports.exported").count()
        
    resp = client.get("/admin/reports/export?email=test@example.com")
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    
    # Verify audit log was created
    with app.app_context():
        new_count = db.session.query(AuditLog).filter_by(action="reports.exported").count()
        assert new_count == initial_count + 1
        
        latest_log = db.session.query(AuditLog).filter_by(action="reports.exported").order_by(AuditLog.occurred_at.desc()).first()
        assert latest_log.actor_id == admin_id
        assert latest_log.target_type == "system"
        assert latest_log.target_id == "financial_reports"
        
        # Check details json contains the filters
        details = latest_log.details
        assert details["filters"]["email"] == "test@example.com"
        assert "rows_exported" in details

def test_admin_audit_log_export_creates_audit_log(client, app):
    make_test_users(app)
    with app.app_context():
        admin = db.session.query(User).filter_by(role="Admin").first()
        admin_id = admin.id
        with client.session_transaction() as sess:
            sess["user_id"] = admin_id
            sess["session_version"] = admin.session_version
        
    # Check current audit log count for this action
    with app.app_context():
        initial_count = db.session.query(AuditLog).filter_by(action="audit_log.exported").count()
        
    resp = client.get("/admin/audit-log/export?action=login.success")
    assert resp.status_code == 200
    assert resp.mimetype == "text/csv"
    
    # Verify audit log was created
    with app.app_context():
        new_count = db.session.query(AuditLog).filter_by(action="audit_log.exported").count()
        assert new_count == initial_count + 1
        
        latest_log = db.session.query(AuditLog).filter_by(action="audit_log.exported").order_by(AuditLog.occurred_at.desc()).first()
        assert latest_log.actor_id == admin_id
        assert latest_log.target_type == "system"
        assert latest_log.target_id == "audit_log"
        
        details = latest_log.details
        assert details["filters"]["action"] == "login.success"
        assert "rows_exported" in details
