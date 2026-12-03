import hashlib
import hmac
import re
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_ph = PasswordHasher()  # Argon2id with library defaults (RFC 9106 low-memory profile)
_DUMMY_HASH = _ph.hash("timing-equaliser-not-a-real-password")

COMMON = {
    "password",
    "password1",
    "password123",
    "12345678",
    "123456789",
    "1234567890",
    "qwertyuiop",
    "iloveyou",
    "admin12345",
    "welcome123",
    "restaurant",
    "letmein123",
    "dinecaptain",
    "qwerty123",
    "abc12345678",
}


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str | None) -> bool:
    """Constant-ish time: always runs one Argon2 verification, even for unknown users."""
    try:
        return _ph.verify(hashed or _DUMMY_HASH, pw) and hashed is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_problem(pw: str, email: str | None = None) -> str | None:
    if len(pw) < 10:
        return "Use at least 10 characters."
    if len(pw) > 128:
        return "Use 128 characters or fewer."
    local = email.split("@")[0].lower() if email else ""
    if pw.lower() in COMMON or (email and pw.lower() == email.lower()) or (len(local) >= 4 and local in pw.lower()):
        return "This password is too easy to guess."
    classes = sum(bool(re.search(p, pw)) for p in (r"[a-z]", r"[A-Z]", r"\d", r"[^A-Za-z0-9]"))
    if len(pw) < 16 and classes < 3:
        return "Mix upper and lower case letters, numbers or symbols, or use 16+ characters."
    if len(set(pw)) < 5:
        return "This password is too repetitive."
    return None


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> bytes:
    """Tokens are stored only as SHA-256 hashes; a database leak can't be replayed as sessions."""
    return hashlib.sha256(token.encode()).digest()


def safe_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
