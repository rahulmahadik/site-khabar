"""Passwords of supervisors. Only a salted hash is kept, so a password can be seen once and never again."""

import hashlib
import secrets
import unicodedata

LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"
COST = {"n": 2**14, "r": 8, "p": 5}


def same_name(name: str) -> str:
    """How a name is compared, so capitals and extra spaces do not matter."""
    return " ".join(unicodedata.normalize("NFKC", name).split()).casefold()


def new_password() -> str:
    """Three groups of four, without letters and digits that look alike."""
    return "-".join("".join(secrets.choice(LETTERS) for _ in range(4)) for _ in range(3))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"{salt.hex()}${hashlib.scrypt(password.encode(), salt=salt, **COST).hex()}"


def is_password(given: str, saved: str) -> bool:
    """An empty hash matches nothing, but takes as long to check."""
    salt, _, expected = saved.partition("$")
    found = hashlib.scrypt(given.encode(), salt=bytes.fromhex(salt) or b"-", **COST).hex()
    return secrets.compare_digest(found, expected)
