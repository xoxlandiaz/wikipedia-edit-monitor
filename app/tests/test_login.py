"""Sign-in for a page on a network address: one account, a password stored as a hash, HTTPS, and nothing open before
signing in."""
import json
import logging
import os
import re
import signal
import socket
import ssl
import stat
import subprocess
import shutil
import threading
import time
import types
import urllib.request

import pytest

from app import __main__ as cli, bundle, config, login, web
from app.tests.conftest import START

PASSWORD = "correct horse battery"
REAL_CONNECT = socket.socket.connect


def local_only(monkeypatch):
    """The tests may not use the network; these ones talk to a server on this computer."""
    def connect(sock, address):
        assert address[0] == "127.0.0.1", address
        return REAL_CONNECT(sock, address)
    monkeypatch.setattr(socket.socket, "connect", connect)


@pytest.fixture
def account(tmp_path):
    path = tmp_path / "login.json"
    login.set_password(path, "aki", PASSWORD)
    return path


@pytest.fixture
def guarded(live, models, account):
    return web.create_app(models, live.path, clock=lambda: START + 300, guard=login.Guard(account),
                          hosts=["192.168.1.20"]).test_client()


def token(client, path="/login"):
    return re.search(r'name="csrf" value="(\w+)"', client.get(path).text).group(1)


def sign_in(client, password=PASSWORD, user="aki", next_="/", addr="10.0.0.5"):
    return client.post("/login", data={"csrf": token(client), "user": user, "password": password, "next": next_},
                       environ_base={"REMOTE_ADDR": addr})


def test_the_password_is_stored_only_as_a_hash_readable_by_the_owner(account):
    text = account.read_text()
    assert PASSWORD not in text and json.loads(text)["hash"].startswith("scrypt:")
    assert stat.S_IMODE(account.stat().st_mode) == 0o600


def test_short_password_and_odd_user_names_are_refused(tmp_path):
    for user, password in (("aki", "short"), ("", PASSWORD), (" aki", PASSWORD), ("a\nb", PASSWORD)):
        with pytest.raises(login.LoginError):
            login.set_password(tmp_path / "x.json", user, password)
    assert not (tmp_path / "x.json").exists()


def test_nothing_is_open_before_signing_in(guarded):
    for path in ("/", "/queue", "/monitor", "/results", "/edit/enwiki/1"):
        page = guarded.get(path)
        assert page.status_code == 302 and page.headers["Location"].startswith("/login?next=")
    for path in ("/api/recent", "/api/status", "/api/queue"):
        assert guarded.get(path).status_code == 401
    assert guarded.get("/static/style.css").status_code == 200
    page = guarded.get("/login").text
    assert "Review queue" not in page and "Sign out" not in page          # no links before signing in


def test_signing_in_opens_the_pages_and_signing_out_closes_them(guarded):
    done = sign_in(guarded, next_="/queue?wiki=ruwiki")
    assert done.status_code == 302 and done.headers["Location"] == "/queue?wiki=ruwiki"
    page = guarded.get("/queue")
    assert page.status_code == 200 and "Sign out" in page.text
    assert guarded.get("/api/status").status_code == 200
    out = guarded.post("/logout", data={"csrf": token(guarded, "/queue")})
    assert out.status_code == 302 and guarded.get("/queue").status_code == 302
    assert guarded.post("/logout", data={"csrf": "x"}).status_code in (302, 400)


def test_wrong_password_or_user_is_refused_and_a_foreign_next_is_ignored(guarded):
    assert sign_in(guarded, password="wrong password!").status_code == 401
    assert sign_in(guarded, user="other").status_code == 401
    assert guarded.get("/queue").status_code == 302
    for target in ("https://evil.example/", "//evil.example/", "/\\evil.example", "/\t/evil.example", "/\n/x",
                   " /x", "/x\r\n", "javascript:alert(1)"):
        assert sign_in(guarded, next_=target).headers["Location"] == "/"
        guarded.delete_cookie("session")                                    # signed out again


def test_the_form_needs_its_token(guarded):
    token(guarded)
    page = guarded.post("/login", data={"csrf": "x", "user": "aki", "password": PASSWORD})
    assert page.status_code == 400 and guarded.get("/queue").status_code == 302


def test_too_many_wrong_passwords_lock_out_that_address_only(live, models, account):
    now = [1000.0]
    guard = login.Guard(account, clock=lambda: now[0])
    client = web.create_app(models, live.path, clock=lambda: START + 300, guard=guard).test_client()
    for _ in range(login.MAX_FAILURES):
        assert sign_in(client, password="wrong password!").status_code == 401
    assert sign_in(client).status_code == 429                              # even the right password
    assert sign_in(client, addr="10.0.0.6").status_code == 302              # another address
    client.delete_cookie("session")
    now[0] += login.LOCK_S + 1
    assert sign_in(client).status_code == 302


def test_a_new_password_ends_earlier_sign_ins_without_a_restart(guarded, account):
    sign_in(guarded)
    assert guarded.get("/queue").status_code == 200
    login.set_password(account, "aki", "another long password")
    assert guarded.get("/queue").status_code == 302
    assert sign_in(guarded, password="another long password").status_code == 302


def test_a_sign_in_survives_a_restart_because_the_session_key_is_kept(live, models, account, tmp_path):
    key = login.session_key(tmp_path / "session.key")
    assert key == login.session_key(tmp_path / "session.key") and len(key) == 32
    assert stat.S_IMODE((tmp_path / "session.key").stat().st_mode) == 0o600
    first = web.create_app(models, live.path, guard=login.Guard(account), secret_key=key).test_client()
    sign_in(first)
    cookie = first.get_cookie("session")
    second = web.create_app(models, live.path, guard=login.Guard(account), secret_key=key).test_client()
    second.set_cookie("session", cookie.value)
    assert second.get("/queue").status_code == 200


def test_the_network_address_is_accepted_as_host_and_others_are_not(guarded):
    assert guarded.get("/login", headers={"Host": "192.168.1.20:8765"}).status_code == 200
    for path in ("/login", "/queue", "/nothing"):
        assert guarded.get(path, headers={"Host": "evil.example"}).status_code == 400
    assert guarded.get("/nothing").status_code == 404 and "Review queue" not in guarded.get("/nothing").text


def test_parallel_wrong_passwords_cannot_pass_the_limit(account):
    guard = login.Guard(account)
    results = []
    threads = [threading.Thread(target=lambda: results.append(guard.attempt("10.0.0.9", "aki", "wrong password!")))
               for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("wrong") == login.MAX_FAILURES and results.count("locked") == 20 - login.MAX_FAILURES


def test_wrong_passwords_from_many_addresses_close_the_network_but_not_the_tunnel(account):
    guard = login.Guard(account)
    for i in range(login.MAX_ALL_FAILURES):
        assert guard.attempt(f"10.0.2.{i}", "aki", "wrong password!") == "wrong"
    assert guard.attempt("10.0.3.1", "aki", PASSWORD) == "locked"
    assert guard.attempt("127.0.0.1", "aki", PASSWORD) == "ok"              # through the SSH tunnel
    for _ in range(login.MAX_FAILURES):
        guard.attempt("127.0.0.1", "aki", "wrong password!")
    assert guard.attempt("127.0.0.1", "aki", PASSWORD) == "locked"          # its own limit still holds


def test_a_sign_out_keeps_a_password_set_meanwhile_and_a_clock_going_back_does_not_lock_out(account):
    now = [5000.0]
    guard = login.Guard(account, clock=lambda: now[0])
    guard.current()
    login.set_password(account, "aki", "another long password")            # set while the old account is cached
    guard.sign_out_everywhere()
    assert check_hash(account, "another long password")
    now[0] = 4000.0                                                         # the clock stepped back
    assert guard.signed_in_at() > login.load_account(account)["signed_out"]


def check_hash(path, password):
    from werkzeug.security import check_password_hash
    return check_password_hash(login.load_account(path)["hash"], password)


def test_signing_out_ends_a_copied_cookie_too(guarded):
    sign_in(guarded)
    copied = guarded.get_cookie("session").value
    guarded.post("/logout", data={"csrf": token(guarded, "/queue")})
    guarded.set_cookie("session", copied)
    assert guarded.get("/queue").status_code == 302
    assert sign_in(guarded).status_code == 302 and guarded.get("/queue").status_code == 200


def test_the_cookie_is_bound_to_https_and_to_this_host(live, models, account):
    client = web.create_app(models, live.path, guard=login.Guard(account), secure=True).test_client()
    page = client.get("https://localhost/login")
    cookie = page.headers["Set-Cookie"]
    assert cookie.startswith("__Host-wikimon=") and "Secure" in cookie and "HttpOnly" in cookie and "Domain" not in cookie


def test_only_private_ipv4_addresses_of_a_network_may_be_added():
    assert login.check_host("192.168.1.20") == "192.168.1.20" and login.check_host("10.1.2.3") == "10.1.2.3"
    assert login.is_loopback("127.0.0.1") and login.is_loopback("localhost") and not login.is_loopback("10.1.2.3")
    for host in ("0.0.0.0", "::", "8.8.8.8", "169.254.1.1", "server.example", "", "127.0.0.1", "localhost",
                 "127.0.0.2", "::1", "fd00::5"):
        with pytest.raises(login.LoginError):
            login.check_host(host)


def test_the_password_is_not_set_by_root(monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    with pytest.raises(login.LoginError, match="sudo -u wikimon"):
        cli.set_password()


def paths(tmp_path, monkeypatch):
    for name in ("LOGIN_FILE", "SESSION_KEY_FILE", "TLS_CERT", "TLS_KEY"):
        monkeypatch.setattr(config, name, tmp_path / name.lower())


def args(*hosts):
    return types.SimpleNamespace(host=list(hosts) or None)


def certificate():
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes",
                    "-days", "1", "-subj", "/CN=test", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", str(config.TLS_KEY), "-out", str(config.TLS_CERT)], check=True, capture_output=True)


def test_a_network_address_needs_a_password_and_https(tmp_path, monkeypatch):
    paths(tmp_path, monkeypatch)
    assert cli.access(args()) == ([], {"hosts": []})                         # as before on the Mac
    with pytest.raises(login.LoginError, match="set a password"):
        cli.access(args("192.168.1.20"))
    login.set_password(config.LOGIN_FILE, "aki", PASSWORD)
    with pytest.raises(login.LoginError, match="certificate"):
        cli.access(args("192.168.1.20"))
    network, settings = cli.access(args())                                  # an account is needed everywhere
    assert network == [] and settings["guard"] is not None and "context" not in settings
    for host in ("0.0.0.0", "localhost", "fd00::5"):
        with pytest.raises(login.LoginError):
            cli.access(args(host))


needs_openssl = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")


@needs_openssl
def test_a_silent_connection_does_not_block_the_https_page(tmp_path, monkeypatch):
    """Werkzeug's own TLS wrapping shakes hands in accept(): one connection that sends nothing would stop it."""
    from flask import Flask
    from werkzeug.serving import make_server
    paths(tmp_path, monkeypatch)
    local_only(monkeypatch)
    certificate()
    page = Flask(__name__)
    page.get("/")(lambda: "ok")
    server = login.use_tls(make_server("127.0.0.1", 0, page, threaded=True, request_handler=login.Handler),
                           login.tls_context(config.TLS_CERT, config.TLS_KEY))
    serving = threading.Thread(target=server.serve_forever, daemon=True)
    serving.start()
    silent = socket.create_connection(("127.0.0.1", server.server_port))
    try:
        insecure = ssl.create_default_context()
        insecure.check_hostname, insecure.verify_mode = False, ssl.CERT_NONE
        url = f"https://127.0.0.1:{server.server_port}/"
        assert urllib.request.urlopen(url, context=insecure, timeout=5).read() == b"ok"
        started = time.monotonic()
        server.shutdown()
        assert time.monotonic() - started < 5
    finally:
        silent.close()
    serving.join(5)


@needs_openssl
def test_an_address_that_cannot_be_bound_does_not_stop_the_page(live, models, tmp_path, monkeypatch, caplog):
    """At boot the network address may not exist yet: 127.0.0.1 is served, and binding is tried again."""
    paths(tmp_path, monkeypatch)
    login.set_password(config.LOGIN_FILE, "aki", PASSWORD)
    certificate()
    monkeypatch.setattr(bundle, "load", lambda path, **kw: models)
    monkeypatch.setattr(login, "check_host", lambda h: h)
    monkeypatch.setattr(cli, "RETRY_BIND_S", 0.2)
    with socket.socket() as probe:
        try:
            probe.bind(("192.0.2.1", 0))                                    # a documentation address, never local
            pytest.skip("this computer can bind the test address")
        except OSError:
            pass
    timer = threading.Timer(1.5, os.kill, (os.getpid(), signal.SIGINT))
    timer.start()
    with caplog.at_level(logging.WARNING, logger="app.__main__"):
        cli.main(["serve", "--db", str(live.path), "--port", "0", "--host", "192.0.2.1"])
    timer.join()
    tries = [r for r in caplog.records if "cannot listen on 192.0.2.1" in r.getMessage()]
    assert len(tries) >= 2                                                   # tried again, page kept running
