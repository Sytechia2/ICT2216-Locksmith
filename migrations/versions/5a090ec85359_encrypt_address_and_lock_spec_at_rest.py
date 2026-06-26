"""Encrypt address and lock spec at rest

Revision ID: 5a090ec85359
Revises: 60a5ab192cf7
Create Date: 2026-06-24 23:47:38.594557

"""
from alembic import op
import sqlalchemy as sa
import os
import base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


# revision identifiers, used by Alembic.
revision = '5a090ec85359'
down_revision = '60a5ab192cf7'
branch_labels = None
depends_on = None


def get_encryption_key():
    key_str = os.environ.get("DB_ENCRYPTION_KEY")
    if not key_str:
        return None
    try:
        return base64.urlsafe_b64decode(key_str)
    except Exception:
        return None

def encrypt_data(data, key):
    if not data or not key:
        return data
    
    # If it's already encrypted (looks like base64 and long enough), we could skip,
    # but we will just encrypt assuming plaintext for safety if it's during upgrade.
    aesgcm = AESGCM(key)
    iv = os.urandom(12)
    ciphertext = aesgcm.encrypt(iv, data.encode('utf-8'), None)
    return base64.b64encode(iv + ciphertext).decode('utf-8')

def decrypt_data(data, key):
    if not data or not key:
        return data
    try:
        payload = base64.b64decode(data.encode('utf-8'))
        if len(payload) < 12:
            return data
        iv = payload[:12]
        ciphertext = payload[12:]
        aesgcm = AESGCM(key)
        return aesgcm.decrypt(iv, ciphertext, None).decode('utf-8')
    except Exception:
        return data # Fallback to returning raw data


def upgrade():
    key = get_encryption_key()
    if not key:
        raise RuntimeError("DB_ENCRYPTION_KEY must be set to run this migration.")

    conn = op.get_bind()

    # Users.address
    users = conn.execute(sa.text("SELECT id, address FROM users WHERE address IS NOT NULL")).fetchall()
    for row in users:
        encrypted = encrypt_data(row[1], key)
        conn.execute(sa.text("UPDATE users SET address = :address WHERE id = :id"), {"address": encrypted, "id": row[0]})

    # Bookings.customer_address and lock_specification
    bookings = conn.execute(sa.text("SELECT id, customer_address, lock_specification FROM bookings")).fetchall()
    for row in bookings:
        enc_address = encrypt_data(row[1], key) if row[1] else row[1]
        enc_lock = encrypt_data(row[2], key) if row[2] else row[2]
        conn.execute(sa.text("UPDATE bookings SET customer_address = :addr, lock_specification = :lock WHERE id = :id"), 
                     {"addr": enc_address, "lock": enc_lock, "id": row[0]})

    # Orders.shipping_address
    orders = conn.execute(sa.text("SELECT id, shipping_address FROM orders WHERE shipping_address IS NOT NULL")).fetchall()
    for row in orders:
        encrypted = encrypt_data(row[1], key)
        conn.execute(sa.text("UPDATE orders SET shipping_address = :address WHERE id = :id"), {"address": encrypted, "id": row[0]})


def downgrade():
    key = get_encryption_key()
    if not key:
        raise RuntimeError("DB_ENCRYPTION_KEY must be set to run this migration.")

    conn = op.get_bind()

    # Users.address
    users = conn.execute(sa.text("SELECT id, address FROM users WHERE address IS NOT NULL")).fetchall()
    for row in users:
        decrypted = decrypt_data(row[1], key)
        conn.execute(sa.text("UPDATE users SET address = :address WHERE id = :id"), {"address": decrypted, "id": row[0]})

    # Bookings
    bookings = conn.execute(sa.text("SELECT id, customer_address, lock_specification FROM bookings")).fetchall()
    for row in bookings:
        dec_address = decrypt_data(row[1], key) if row[1] else row[1]
        dec_lock = decrypt_data(row[2], key) if row[2] else row[2]
        conn.execute(sa.text("UPDATE bookings SET customer_address = :addr, lock_specification = :lock WHERE id = :id"), 
                     {"addr": dec_address, "lock": dec_lock, "id": row[0]})

    # Orders
    orders = conn.execute(sa.text("SELECT id, shipping_address FROM orders WHERE shipping_address IS NOT NULL")).fetchall()
    for row in orders:
        decrypted = decrypt_data(row[1], key)
        conn.execute(sa.text("UPDATE orders SET shipping_address = :address WHERE id = :id"), {"address": decrypted, "id": row[0]})
