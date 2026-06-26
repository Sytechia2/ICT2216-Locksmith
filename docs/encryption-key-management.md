# Encryption Key Management

This document details the procedures for managing the `DB_ENCRYPTION_KEY` used for encrypting sensitive data at rest in the Locksmith application (W8-02 requirement).

## 1. Key Generation
The `DB_ENCRYPTION_KEY` must be a 256-bit (32 bytes) cryptographically secure random value, encoded as a URL-safe Base64 string. 
You can generate a new key using Python:
```python
import os, base64
key = base64.urlsafe_b64encode(os.urandom(32)).decode('utf-8')
print(key)
```

## 2. Key Storage
- **Environment Variable:** The key must be passed to the application via the `DB_ENCRYPTION_KEY` environment variable.
- **Local Development:** The key is stored in the `.env` file. The `.env` file is excluded from version control via `.gitignore`.
- **Production:** The key should be injected securely using your platform's secrets management system (e.g., AWS Secrets Manager, GitHub Secrets, Docker Secrets, or Heroku Config Vars).

## 3. Secure Backup
> [!WARNING]
> If the encryption key is lost, all encrypted data (names, phone numbers, addresses, lock specifications, availability preferences, and TOTP secrets) becomes permanently irrecoverable.

- The key must be backed up in a secure, non-public location separate from the application codebase and primary database.
- Recommended backup locations include a secure enterprise password manager (e.g., 1Password, Bitwarden) or a restricted physical vault (paper backup).
- Only authorized personnel (e.g., Lead Administrator, CTO) should have access to the backup.

## 4. Key Rotation Procedure
Key rotation is necessary if the key is suspected to be compromised or as a periodic security measure.

Because we encrypt data per row, rotating the key requires a re-encryption process:
1. **Generate New Key:** Generate a new 256-bit encryption key.
2. **Setup Dual Keys (Optional but recommended for zero-downtime):** 
   - Temporarily update `encryption.py` to accept multiple keys.
   - Use the *new* key for all new writes.
   - Attempt decryption with the *new* key first; if it fails, fallback to the *old* key.
3. **Run Data Migration:**
   - Write a script that iterates over all records containing encrypted fields. The complete set of `AES256EncryptedText` columns is:
     - `User.first_name`, `User.last_name`, `User.full_name`, `User.phone`, `User.address`, `User.availability_preferences`, `User.totp_secret`
     - `Booking.customer_address`, `Booking.lock_specification`
     - `Order.shipping_address`
   - Read each field (it will decrypt using the old key).
   - Save the record (it will encrypt using the new key).
4. **Finalize:**
   - Remove the old key from the environment and `encryption.py`.
   - Update the secure backup with the new key.
   - Destroy the old key backup.
