"""Sign-in for the application when it is reached over a network: one account, its password stored only as a hash,
a session key that survives restarts, and HTTPS. None of these files is in git; they live next to the live database."""
import hashlib
import ipaddress
import json
import os
import re
import secrets
import ssl
import threading
import time
from pathlib import Path

from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.serving import WSGIRequestHandler

MIN_PASSWORD = 12
MAX_FAILURES = 5                    # wrong passwords from one address within LOCK_S lock it out for the rest of LOCK_S
MAX_ALL_FAILURES = 20               # wrong passwords from network addresses within LOCK_S close the sign-in to the
                                    # network (not to 127.0.0.1: the SSH tunnel has its own sign-in and its own limit)
LOCK_S = 15 * 60
HASHING = 2                         # password checks at the same time (scrypt needs about 30 MB each)
REQUEST_TIMEOUT_S = 30              # a connection that sends nothing (or no TLS handshake) for this long is closed


class LoginError(Exception):
    pass


def is_loopback(host):
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def check_host(host):
    """A further address the page may listen on: a private IPv4 address of a local network. Never loopback (127.0.0.1
    is always used), all addresses, or IPv6 (the host check of the server does not accept it)."""
    if is_loopback(host):
        raise LoginError("127.0.0.1 is always used; give the server's address in the local network")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        raise LoginError(f"{host!r} is not an IP address; give the server's address in the local network") from None
    if address.version != 4:
        raise LoginError(f"{host} is IPv6; give the server's IPv4 address in the local network")
    if address.is_unspecified or not address.is_private or address.is_link_local:
        raise LoginError(f"{host} is not a private address of a local network")
    return str(address)


_PATH = re.compile(r"/(?![/\\])[A-Za-z0-9\-._~!$&'()*+,;=:@%/?]*")


def safe_next(target):
    """Only a path of this site: printable URL characters, no second slash or backslash at the start, nothing that
    a browser would read as another site."""
    if not target or "\\" in target or not _PATH.fullmatch(target):
        return None
    return target


def _write_private(path, data):
    """Mode 600, never through a link, complete or not at all."""
    path = Path(path)
    tmp = path.with_name(path.name + ".new")
    try:
        tmp.unlink()                                    # left by an interrupted write
    except FileNotFoundError:
        pass
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def set_password(path, user, password):
    if not user or not user.isprintable() or len(user) > 64 or user != user.strip():
        raise LoginError("the user name must be 1-64 printable characters without spaces around it")
    if len(password) < MIN_PASSWORD:
        raise LoginError(f"the password must have at least {MIN_PASSWORD} characters")
    record = {"user": user, "hash": generate_password_hash(password, method="scrypt"), "signed_out": 0}
    _write_private(path, json.dumps(record).encode())


def load_account(path):
    """The account, or None when no password was set."""
    path = Path(path)
    if not path.is_file():
        return None
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        if not (isinstance(record.get("user"), str) and isinstance(record.get("hash"), str)):
            raise ValueError("user or hash missing")
    except (ValueError, OSError) as exc:
        raise LoginError(f"{path} cannot be read ({exc}); set the password again") from exc
    record.setdefault("signed_out", 0)
    return record


def version(account):
    """Changes with the password, so that a new password ends every older session."""
    return hashlib.sha256(account["hash"].encode()).hexdigest()[:16]


def session_key(path):
    """The key that signs session cookies, made once, so that a restart does not sign everybody out."""
    path = Path(path)
    if not path.is_file():
        _write_private(path, secrets.token_bytes(32))
    key = path.read_bytes()
    if len(key) < 32:
        raise LoginError(f"{path} is too short; delete it to make a new one (this signs everybody out)")
    return key


def tls_context(cert, key):
    for p in (cert, key):
        if not Path(p).is_file():
            raise LoginError(f"{p} is missing; run deploy/setup_lan.sh to make the certificate")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(cert, key)
    return context


class Handler(WSGIRequestHandler):
    """Werkzeug's handler with a time limit for every read, so that a silent connection cannot hold a thread."""
    timeout = REQUEST_TIMEOUT_S


def use_tls(server, context):
    """HTTPS with the handshake in the connection's own thread: Werkzeug's own wrapping does it in accept(), where
    one connection that never sends a handshake would stop the whole listener."""
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    server.ssl_context = context                        # Werkzeug reads it for https:// and for TLS errors
    return server


class Guard:
    """The account file is read again when it changes, so a new password needs no restart; attempts are counted
    before the slow hash, per address and in all."""

    def __init__(self, path, clock=time.time):
        self.path, self.clock = Path(path), clock
        self.lock = threading.Lock()
        self.hashing = threading.BoundedSemaphore(HASHING)
        self.failures = {}
        self.seen, self.account = None, None

    def current(self):
        try:
            st = self.path.stat()
            stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            stamp = None
        with self.lock:
            if stamp != self.seen:
                self.account = load_account(self.path) if stamp else None
                self.seen = stamp
            return self.account

    def _prune(self, now):
        for address in list(self.failures):
            kept = [t for t in self.failures[address] if now - t < LOCK_S]
            if kept:
                self.failures[address] = kept
            else:
                del self.failures[address]

    def attempt(self, address, user, password):
        """"ok", "wrong" or "locked". A wrong attempt is counted before the hash is computed, so that parallel
        attempts cannot pass the limit together."""
        with self.lock:
            now = self.clock()
            self._prune(now)
            mine = self.failures.setdefault(address, [])
            network = sum(len(v) for a, v in self.failures.items() if not is_loopback(a))
            if len(mine) >= MAX_FAILURES or (not is_loopback(address) and network >= MAX_ALL_FAILURES):
                return "locked"
            mine.append(now)                            # taken back below if the password is right
        account = self.current()
        if account is None or not self.hashing.acquire(timeout=10):
            return "wrong" if account is None else "locked"
        try:
            right = check_password_hash(account["hash"], password)
        finally:
            self.hashing.release()
        right = right and secrets.compare_digest(user.encode(), account["user"].encode())
        if right:
            with self.lock:
                self.failures.pop(address, None)
        return "ok" if right else "wrong"

    def sign_out_everywhere(self):
        """A session is a signed cookie: ending one means refusing all that were made before now. The file is read
        again under the lock, so that a password set meanwhile is kept."""
        with self.lock:
            account = load_account(self.path)
            if account is None:
                return
            account["signed_out"] = self.clock()
            _write_private(self.path, json.dumps(account).encode())

    def signed_in_at(self):
        """The time a new sign-in records: after the last sign-out even if the clock went back."""
        account = self.current()
        return max(self.clock(), (account or {}).get("signed_out", 0) + 0.001)
