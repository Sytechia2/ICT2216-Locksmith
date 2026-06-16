from datetime import datetime, timezone
from decimal import Decimal

from app.extensions import db
from app.models import (
    AuditLog,
    Booking,
    InventoryMovement,
    InventoryRequest,
    InventoryRequestItem,
    Job,
    Product,
    User,
)


def _create_user(username, email, role):
    user = User(
        username=username,
        email=email,
        role=role,
        is_verified=True,
        is_active=True,
    )
    user.set_password("CorrectHorseBatteryStaple123!")
    db.session.add(user)
    db.session.commit()
    return user


def _login(client, user):
    with client.session_transaction() as sess:
        sess["user_id"] = user.id
        sess["role"] = user.role
        sess["session_version"] = user.session_version


def _create_product(name="Deadbolt", stock_quantity=5):
    product = Product(
        name=name,
        slug=name.lower().replace(" ", "-"),
        category="Locks",
        description="Inventory item",
        price=Decimal("49.90"),
        stock_quantity=stock_quantity,
        is_active=True,
    )
    db.session.add(product)
    db.session.commit()
    return product


def _create_job(customer, technician, status="assigned"):
    booking = Booking(
        customer_id=customer.id,
        service_type="Lock Repair",
        scheduled_at=datetime(2026, 6, 18, 10, 0, tzinfo=timezone.utc),
        status="confirmed",
        customer_address="123 Main St",
        lock_specification="Front door",
    )
    db.session.add(booking)
    db.session.flush()
    job = Job(
        booking_id=booking.id,
        technician_id=technician.id,
        status=status,
    )
    db.session.add(job)
    db.session.commit()
    return job


def test_admin_can_view_and_adjust_inventory(client):
    admin = _create_user("admin", "admin@example.com", "Admin")
    product = _create_product(stock_quantity=4)
    _login(client, admin)

    page = client.get("/admin/inventory")
    response = client.post(
        f"/admin/inventory/{product.id}/adjust",
        data={"quantity_delta": "3", "notes": "Received supplier delivery"},
        follow_redirects=True,
    )

    db.session.refresh(product)
    assert page.status_code == 200
    assert b"Inventory management" in page.data
    assert response.status_code == 200
    assert b"Received supplier delivery" in response.data
    assert product.stock_quantity == 7
    assert InventoryMovement.query.filter_by(product_id=product.id, reason="admin_adjustment").count() == 1
    assert AuditLog.query.filter_by(action="inventory.stock_adjusted", target_id=product.id).count() == 1


def test_admin_can_bulk_adjust_multiple_inventory_items(client):
    admin = _create_user("admin", "admin@example.com", "Admin")
    deadbolt = _create_product(name="Deadbolt Kit", stock_quantity=4)
    padlock = _create_product(name="Padlock Set", stock_quantity=8)
    _login(client, admin)

    response = client.post(
        "/admin/inventory/bulk-adjust",
        data={
            f"quantity_delta_{deadbolt.id}": "3",
            f"notes_{deadbolt.id}": "Supplier delivery",
            f"quantity_delta_{padlock.id}": "-2",
            f"notes_{padlock.id}": "Damaged stock write-off",
        },
        follow_redirects=True,
    )

    db.session.refresh(deadbolt)
    db.session.refresh(padlock)
    assert response.status_code == 200
    assert b"Updated 2 inventory item(s)." in response.data
    assert deadbolt.stock_quantity == 7
    assert padlock.stock_quantity == 6
    assert InventoryMovement.query.filter_by(product_id=deadbolt.id, reason="admin_adjustment").count() == 1
    assert InventoryMovement.query.filter_by(product_id=padlock.id, reason="admin_adjustment").count() == 1
    assert AuditLog.query.filter_by(action="inventory.stock_adjusted", target_id=deadbolt.id).count() == 1
    assert AuditLog.query.filter_by(action="inventory.stock_adjusted", target_id=padlock.id).count() == 1


def test_technician_can_request_inventory_for_own_active_job(client):
    customer = _create_user("customer", "customer@example.com", "Customer")
    technician = _create_user("tech", "tech@example.com", "Technician")
    product = _create_product(name="Cylinder Lock", stock_quantity=2)
    job = _create_job(customer, technician, status="in_progress")
    _login(client, technician)

    response = client.post(
        f"/service/jobs/{job.id}/inventory/request",
        data={f"quantity_{product.id}": "2", "notes": "Need replacement cylinder"},
    )

    inventory_request = InventoryRequest.query.one()
    assert response.status_code == 302
    assert inventory_request.job_id == job.id
    assert inventory_request.technician_id == technician.id
    assert inventory_request.status == "pending"
    assert inventory_request.items[0].product_id == product.id
    assert inventory_request.items[0].quantity_requested == 2
    assert AuditLog.query.filter_by(action="inventory.request_created", target_id=inventory_request.id).count() == 1


def test_job_detail_shows_inventory_request_link_without_job_photo(client):
    customer = _create_user("customer", "customer@example.com", "Customer")
    technician = _create_user("tech", "tech@example.com", "Technician")
    job = _create_job(customer, technician, status="in_progress")
    _login(client, technician)

    response = client.get(f"/service/jobs/{job.id}")

    assert response.status_code == 200
    assert b"Request inventory" in response.data
    assert b"Replace photo" not in response.data


def test_technician_cannot_request_inventory_for_another_technicians_job(client):
    customer = _create_user("customer", "customer@example.com", "Customer")
    tech_a = _create_user("techa", "techa@example.com", "Technician")
    tech_b = _create_user("techb", "techb@example.com", "Technician")
    product = _create_product()
    job = _create_job(customer, tech_a)
    _login(client, tech_b)

    response = client.post(
        f"/service/jobs/{job.id}/inventory/request",
        data={f"quantity_{product.id}": "1"},
    )

    assert response.status_code == 404
    assert InventoryRequest.query.count() == 0


def test_admin_can_fulfil_inventory_request_and_reduce_stock(client):
    admin = _create_user("admin", "admin@example.com", "Admin")
    customer = _create_user("customer", "customer@example.com", "Customer")
    technician = _create_user("tech", "tech@example.com", "Technician")
    product = _create_product(stock_quantity=5)
    job = _create_job(customer, technician)
    inventory_request = InventoryRequest(job_id=job.id, technician_id=technician.id, status="pending")
    db.session.add(inventory_request)
    db.session.flush()
    db.session.add(
        InventoryRequestItem(
            request_id=inventory_request.id,
            product_id=product.id,
            quantity_requested=3,
            quantity_fulfilled=0,
        )
    )
    db.session.commit()
    _login(client, admin)

    response = client.post(f"/admin/inventory/requests/{inventory_request.id}/fulfil")

    db.session.refresh(product)
    db.session.refresh(inventory_request)
    assert response.status_code == 302
    assert product.stock_quantity == 2
    assert inventory_request.status == "fulfilled"
    assert inventory_request.items[0].quantity_fulfilled == 3
    assert InventoryMovement.query.filter_by(reason="technician_request_fulfilled").count() == 1
    assert AuditLog.query.filter_by(action="inventory.request_fulfilled", target_id=inventory_request.id).count() == 1


def test_admin_cannot_fulfil_request_when_stock_is_insufficient(client):
    admin = _create_user("admin", "admin@example.com", "Admin")
    customer = _create_user("customer", "customer@example.com", "Customer")
    technician = _create_user("tech", "tech@example.com", "Technician")
    product = _create_product(stock_quantity=1)
    job = _create_job(customer, technician)
    inventory_request = InventoryRequest(job_id=job.id, technician_id=technician.id, status="pending")
    db.session.add(inventory_request)
    db.session.flush()
    db.session.add(
        InventoryRequestItem(
            request_id=inventory_request.id,
            product_id=product.id,
            quantity_requested=2,
            quantity_fulfilled=0,
        )
    )
    db.session.commit()
    _login(client, admin)

    response = client.post(f"/admin/inventory/requests/{inventory_request.id}/fulfil")

    db.session.refresh(product)
    db.session.refresh(inventory_request)
    assert response.status_code == 302
    assert product.stock_quantity == 1
    assert inventory_request.status == "pending"
    assert InventoryMovement.query.count() == 0


def test_job_detail_shows_inventory_request_status_to_technician(client):
    customer = _create_user("customer", "customer@example.com", "Customer")
    technician = _create_user("tech", "tech@example.com", "Technician")
    product = _create_product(name="Smart Lock", stock_quantity=4)
    job = _create_job(customer, technician, status="in_progress")
    inventory_request = InventoryRequest(
        job_id=job.id,
        technician_id=technician.id,
        status="fulfilled",
    )
    db.session.add(inventory_request)
    db.session.flush()
    db.session.add(
        InventoryRequestItem(
            request_id=inventory_request.id,
            product_id=product.id,
            quantity_requested=2,
            quantity_fulfilled=2,
        )
    )
    db.session.commit()
    _login(client, technician)

    response = client.get(f"/service/jobs/{job.id}")

    assert response.status_code == 200
    assert b"Inventory requests" in response.data
    assert b"Fulfilled" in response.data
    assert b"Smart Lock" in response.data
    assert b"2 fulfilled" in response.data
