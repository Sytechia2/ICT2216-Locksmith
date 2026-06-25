import base64
import os
from typing import Any, Optional

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from flask import current_app
from sqlalchemy.engine.interfaces import Dialect
from sqlalchemy.types import String, Text, TypeDecorator


class AES256EncryptedText(TypeDecorator):
    """
    SQLAlchemy TypeDecorator that encrypts a text string into AES-256-GCM.
    The resulting ciphertext is stored as a base64 encoded string along with the IV.
    Format: base64(IV + Ciphertext)
    """

    impl = Text
    cache_ok = True

    def __init__(self, *args: Any, **kwargs: Any):
        super().__init__(*args, **kwargs)

    def _get_key(self) -> bytes:
        key_str = current_app.config.get("DB_ENCRYPTION_KEY")
        if not key_str:
            raise RuntimeError("DB_ENCRYPTION_KEY is not set in application configuration.")
        
        try:
            # We assume the key is provided as a URL-safe base64 string
            key = base64.urlsafe_b64decode(key_str)
        except Exception as e:
            raise ValueError("DB_ENCRYPTION_KEY must be a valid base64 encoded string.") from e
        
        if len(key) != 32:
            raise ValueError(f"DB_ENCRYPTION_KEY must be exactly 32 bytes (256 bits). Got {len(key)} bytes.")
            
        return key

    def process_bind_param(self, value: Optional[str], dialect: Dialect) -> Optional[str]:
        if value is None:
            return None

        # Convert string to bytes
        data = value.encode('utf-8')

        key = self._get_key()
        aesgcm = AESGCM(key)
        
        # Generate a random 12-byte IV (nonce) recommended for GCM
        iv = os.urandom(12)
        
        # Encrypt the data
        ciphertext = aesgcm.encrypt(iv, data, None)
        
        # Concatenate IV and ciphertext and encode as base64
        encrypted_payload = iv + ciphertext
        return base64.b64encode(encrypted_payload).decode('utf-8')

    def process_result_value(self, value: Optional[str], dialect: Dialect) -> Optional[str]:
        if value is None:
            return None

        try:
            encrypted_payload = base64.b64decode(value.encode('utf-8'))
        except Exception as e:
            raise ValueError("Data decryption failed: Invalid base64 encoding.") from e

        if len(encrypted_payload) < 12:
            raise ValueError("Data decryption failed: Ciphertext too short to contain IV.")

        iv = encrypted_payload[:12]
        ciphertext = encrypted_payload[12:]

        try:
            key = self._get_key()
            aesgcm = AESGCM(key)
            decrypted_data = aesgcm.decrypt(iv, ciphertext, None)
            return decrypted_data.decode('utf-8')
        except InvalidTag:
            raise ValueError("Data decryption failed: Invalid tag or incorrect key.")
        except Exception as e:
            raise ValueError("Data decryption failed: Unexpected error during decryption.") from e
