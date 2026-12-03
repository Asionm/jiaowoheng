import hashlib
import hmac
import secrets


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    derived = hashlib.scrypt(
        password.encode(), salt=bytes.fromhex(salt), n=131072, r=8, p=1, maxmem=268435456
    ).hex()
    return f"scrypt:131072:8:1:{salt}:{derived}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        kind, n, r, p, salt, expected = encoded.split(":")
        if kind != "scrypt":
            return False
        actual = hashlib.scrypt(
            password.encode(),
            salt=bytes.fromhex(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            maxmem=268435456,
        ).hex()
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


DUMMY_HASH = (
    "scrypt:131072:8:1:ec057556f867b37918fe43b8739de97c:"
    "32d5845d0fa625408643066f2b6e25e3b5a540fc115da03ccdcc258a043b988982"
    "47157b5be5a086934af3f2a2203a8d09cfc7efca38bf209ca3e09d4885d1ad"
)
