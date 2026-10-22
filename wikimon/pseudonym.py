"""Keyed pseudonymisation of user names and IP addresses before storage."""
import hashlib
import hmac
import secrets
from pathlib import Path

DEFAULT_KEY_FILE = Path.home() / ".wikimon" / "hmac.key"   # outside the repository
# Documented demonstration key for tests; it protects nothing.
DEMO_KEY = b"wikimon-demo-key-protects-nothing"


def create_key(path: Path) -> bool:
    """Create a random key file if none exists. Returns True when a new key was written."""
    path = Path(path)
    if path.exists():
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(secrets.token_bytes(32))
    return True


def load_key(path: Path) -> bytes:
    key = Path(path).read_bytes()
    if len(key) < 16:
        raise ValueError(f"key file {path} is too short")
    return key


def fingerprint(key: bytes) -> str:
    """Stored in the database so that a run with a different key is refused."""
    return hmac.new(key, b"wikimon-key-fingerprint", hashlib.sha256).hexdigest()[:16]


class Pseudonymiser:
    def __init__(self, key: bytes):
        self._key = key

    def __call__(self, name: str) -> str:
        return hmac.new(self._key, name.encode("utf-8"), hashlib.sha256).hexdigest()[:32]
