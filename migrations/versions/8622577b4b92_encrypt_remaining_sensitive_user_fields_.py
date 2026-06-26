"""Encrypt remaining sensitive user fields at rest

Revision ID: 8622577b4b92
Revises: 5a090ec85359
Create Date: 2026-06-25 00:48:18.317175

"""
from alembic import op
import sqlalchemy as sa
import app
import os
import base64
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.orm import Session
from sqlalchemy import text


# revision identifiers, used by Alembic.
revision = '8622577b4b92'
down_revision = '5a090ec85359'
branch_labels = None
depends_on = None

def get_encryption_key() -> bytes:
    key_str = os.environ.get("DB_ENCRYPTION_KEY")
    if not key_str:
        from dotenv import load_dotenv
        load_dotenv()
        key_str = os.environ.get("DB_ENCRYPTION_KEY")
        if not key_str:
            raise RuntimeError("DB_ENCRYPTION_KEY is required for this migration.")
    key = base64.urlsafe_b64decode(key_str)
    if len(key) != 32:
        raise ValueError("DB_ENCRYPTION_KEY must be exactly 32 bytes when decoded.")
    return key

def encrypt_value(plaintext: str, key: bytes) -> str:
    if not plaintext:
        return plaintext
    aesgcm = AESGCM(key)
    iv = os.urandom(12)
    ciphertext = aesgcm.encrypt(iv, plaintext.encode('utf-8'), None)
    return base64.b64encode(iv + ciphertext).decode('utf-8')

def upgrade():
    # Schema changes first so columns are TEXT and can hold long base64 strings
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('first_name',
               existing_type=sa.VARCHAR(length=50),
               type_=app.security.encryption.AES256EncryptedText(),
               existing_nullable=True)
        batch_op.alter_column('last_name',
               existing_type=sa.VARCHAR(length=50),
               type_=app.security.encryption.AES256EncryptedText(),
               existing_nullable=True)
        batch_op.alter_column('full_name',
               existing_type=sa.VARCHAR(length=120),
               type_=app.security.encryption.AES256EncryptedText(),
               existing_nullable=True)
        batch_op.alter_column('phone',
               existing_type=sa.VARCHAR(length=30),
               type_=app.security.encryption.AES256EncryptedText(),
               existing_nullable=True)
        batch_op.alter_column('totp_secret',
               existing_type=sa.VARCHAR(length=32),
               type_=app.security.encryption.AES256EncryptedText(),
               existing_nullable=True)
        batch_op.alter_column('availability_preferences',
               existing_type=sa.TEXT(),
               type_=app.security.encryption.AES256EncryptedText(),
               existing_nullable=True)

    bind = op.get_bind()
    session = Session(bind=bind)
    key = get_encryption_key()

    # Data Migration: Read and encrypt existing users
    users = session.execute(text("SELECT id, first_name, last_name, full_name, phone, availability_preferences, totp_secret FROM users")).fetchall()
    
    users_table = sa.table('users',
        sa.column('id', sa.String),
        sa.column('first_name', sa.String),
        sa.column('last_name', sa.String),
        sa.column('full_name', sa.String),
        sa.column('phone', sa.String),
        sa.column('availability_preferences', sa.String),
        sa.column('totp_secret', sa.String)
    )

    for user in users:
        updates = {}
        for field in ['first_name', 'last_name', 'full_name', 'phone', 'availability_preferences', 'totp_secret']:
            val = getattr(user, field)
            if val:
                # Basic check to avoid double encrypting if already encrypted
                is_encrypted = False
                try:
                    decoded = base64.b64decode(val)
                    if len(decoded) > 12:
                        # Attempt decrypt
                        aes = AESGCM(key)
                        aes.decrypt(decoded[:12], decoded[12:], None)
                        is_encrypted = True
                except Exception:
                    pass
                
                if not is_encrypted:
                    updates[field] = encrypt_value(val, key)
        
        if updates:
            stmt = sa.update(users_table).where(users_table.c.id == user.id).values(**updates)
            session.execute(stmt)
            
    session.commit()

def downgrade():
    # Schema changes
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('availability_preferences',
               existing_type=app.security.encryption.AES256EncryptedText(),
               type_=sa.TEXT(),
               existing_nullable=True)
        batch_op.alter_column('totp_secret',
               existing_type=app.security.encryption.AES256EncryptedText(),
               type_=sa.VARCHAR(length=32),
               existing_nullable=True)
        batch_op.alter_column('phone',
               existing_type=app.security.encryption.AES256EncryptedText(),
               type_=sa.VARCHAR(length=30),
               existing_nullable=True)
        batch_op.alter_column('full_name',
               existing_type=app.security.encryption.AES256EncryptedText(),
               type_=sa.VARCHAR(length=120),
               existing_nullable=True)
        batch_op.alter_column('last_name',
               existing_type=app.security.encryption.AES256EncryptedText(),
               type_=sa.VARCHAR(length=50),
               existing_nullable=True)
        batch_op.alter_column('first_name',
               existing_type=app.security.encryption.AES256EncryptedText(),
               type_=sa.VARCHAR(length=50),
               existing_nullable=True)
