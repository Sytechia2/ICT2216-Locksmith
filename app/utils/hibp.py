import hashlib
import logging
import os

logger = logging.getLogger(__name__)

def is_pwned_password(password: str, hibp_path: str) -> bool:
    if not hibp_path or not os.path.isfile(hibp_path):
        logger.warning("HIBP breach list not found — skipping check")
        return False

    # HIBP offline password dumps are keyed by SHA-1 hashes by design.
    target = hashlib.sha1(password.encode('utf-8')).hexdigest().upper()  # nosemgrep: python.lang.security.insecure-hash-algorithms.insecure-hash-algorithm-sha1

    with open(hibp_path, 'rb') as f:
        f.seek(0, 2)
        hi = f.tell()
        lo = 0

        while lo < hi:
            mid = (lo + hi) // 2
            f.seek(mid)
            if mid > 0:
                f.readline()  # discard partial line, move to next full line
            pos = f.tell()
            raw = f.readline()
            if not raw:
                hi = mid
                continue

            line_hash = raw[:40].decode('ascii').upper()

            if line_hash == target:
                return True
            elif line_hash < target:
                lo = pos + len(raw)
            else:
                if hi == mid:
                    break
                hi = mid

    return False
