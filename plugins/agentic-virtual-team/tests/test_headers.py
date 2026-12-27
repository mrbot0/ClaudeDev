"""`security-headers.py`: valore delle intestazioni di sicurezza di un ambiente ammesso."""
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
import yaml

from avt import headers

SCRIPT = "skills/security-engineering/scripts/security-headers.py"
CSP = ("default-src 'self'; script-src 'nonce-SEGRETO1' 'strict-dynamic'; object-src 'none'; "
       "base-uri 'none'; frame-ancestors 'none'")
GOOD = [("Content-Type", "text/html; charset=utf-8"),
        ("Strict-Transport-Security", "max-age=63072000; includeSubDomains"),
        ("Content-Security-Policy", CSP),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "strict-origin-when-cross-origin"),
        ("Permissions-Policy", "geolocation=()"),
        ("Set-Cookie", "__Host-sid=SEGRETO2; Path=/; Secure; HttpOnly; SameSite=Lax")]


def _with(*changes, drop=()):
    names = {n.lower() for n, _ in changes} | {n.lower() for n in drop}
    return [h for h in GOOD if h[0].lower() not in names] + list(changes)


def _found(pairs, https=True, status=200):
    return [(d.code, d.severity) for d in headers.evaluate(https, status, pairs)]


ERROR_WEAK, ERROR_MISSING = ("HEADER_WEAK", "error"), ("HEADER_MISSING", "error")
WARN_WEAK, WARN_MISSING = ("HEADER_WEAK", "warning"), ("HEADER_MISSING", "warning")


def test_good_headers():
    assert _found(GOOD) == []


@pytest.mark.parametrize("name", ["Strict-Transport-Security", "Content-Security-Policy",
                                  "X-Content-Type-Options"])
def test_missing(name):
    assert ERROR_MISSING in _found(_with(drop=[name]))


@pytest.mark.parametrize("value", [
    "max-age=0", "max-age=300", "max-age=86399", "includeSubDomains", "max-age=abc", "",
    "max-age=63072000; max-age=63072000", "max-age=-1", "max-age=63072000, max-age=1"])
def test_weak_hsts(value):
    assert ERROR_WEAK in _found(_with(("Strict-Transport-Security", value)))


@pytest.mark.parametrize("value", ['MAX-AGE="31536000" ; IncludeSubDomains', "max-age=31536000;includeSubDomains;preload",
                                   "max-age=" + "9" * 5000 + "; includeSubDomains"])
def test_valid_hsts(value):
    assert _found(_with(("Strict-Transport-Security", value))) == []


def test_hsts_rollout_is_a_warning():
    for value in ("max-age=86400; includeSubDomains", "max-age=31535999; includeSubDomains"):
        assert _found(_with(("Strict-Transport-Security", value))) == [WARN_WEAK]


def test_hsts_scope_repetition_and_http():
    assert _found(_with(("Strict-Transport-Security", "max-age=63072000"))) == [WARN_WEAK]
    long, short = ("Strict-Transport-Security", "max-age=63072000; includeSubDomains"), (
        "Strict-Transport-Security", "max-age=1")
    assert _found(_with(long, short)) == [WARN_WEAK]  # vale la prima
    assert ERROR_WEAK in _found(_with(short, long))
    assert WARN_WEAK in _found(GOOD, https=False)
    assert _found(_with(drop=["Strict-Transport-Security"]), https=False) == [WARN_MISSING]


REST = "; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"


@pytest.mark.parametrize("policy", [
    "default-src *" + REST, "script-src 'self' 'unsafe-inline'" + REST,
    "script-src https:" + REST, "script-src 'self' data:" + REST, "script-src https://*" + REST,
    "script-src *:443" + REST, "SCRIPT-SRC 'SELF' 'UNSAFE-INLINE'" + REST,
    "script-src 'self'; script-src-elem 'unsafe-inline'" + REST,
    "img-src 'self'" + REST,
    "script-src 'unsafe-inline'; script-src 'none'" + REST,  # vale la prima direttiva
    "script-src 'none'; object-src 'none'; base-uri 'none'; frame-ancestors *",
    "", " ; ;"])
def test_weak_csp(policy):
    assert ERROR_WEAK in _found(_with(("Content-Security-Policy", policy)))


@pytest.mark.parametrize("policy", [
    "default-src 'none'; script-src 'self'; base-uri 'none'; frame-ancestors 'self'",
    "default-src 'self'; script-src 'nonce-abc' 'unsafe-inline'" + REST,
    "default-src 'self'; script-src 'sha256-abc=' 'strict-dynamic' https: 'unsafe-inline'" + REST])
def test_accepted_csp(policy):
    assert _found(_with(("Content-Security-Policy", policy))) == []


@pytest.mark.parametrize("policy", [
    "default-src 'self'; frame-ancestors 'none'; object-src 'none'",
    "default-src 'self'; style-src 'unsafe-inline'" + REST,
    "default-src 'self'; script-src 'self' 'unsafe-eval'" + REST,
    "script-src 'self'" + REST])
def test_csp_warnings(policy):
    assert set(_found(_with(("Content-Security-Policy", policy)))) == {WARN_WEAK}


def test_more_policies_only_restrict():
    weak = ("Content-Security-Policy", "script-src 'unsafe-inline' *")
    good = ("Content-Security-Policy", CSP)
    assert _found(_with(weak, good)) == []
    assert _found(_with(("Content-Security-Policy", f"{weak[1]}, {CSP}"))) == []


def test_report_only_does_not_protect():
    assert ERROR_MISSING in _found(_with(("Content-Security-Policy-Report-Only", CSP),
                                         drop=["Content-Security-Policy"]))


def test_framing():
    base = "default-src 'self'; object-src 'none'; base-uri 'none'"
    csp = ("Content-Security-Policy", base)
    assert _found(_with(csp)) == [ERROR_MISSING]
    assert _found(_with(csp, ("X-Frame-Options", "deny"))) == []
    assert _found(_with(csp, ("X-Frame-Options", "ALLOW-FROM https://a.test"))) == [ERROR_WEAK]
    assert _found(_with(csp, ("X-Frame-Options", "DENY"), ("X-Frame-Options", "SAMEORIGIN"))) == [
        ERROR_WEAK]
    # frame-ancestors, se c'e, vince su X-Frame-Options
    assert ERROR_WEAK in _found(_with(("Content-Security-Policy", base + "; frame-ancestors *"),
                                      ("X-Frame-Options", "DENY")))


def test_other_values():
    assert _found(_with(("X-Content-Type-Options", "sniff"))) == [ERROR_WEAK]
    assert _found(_with(("X-Content-Type-Options", "nosniff"),
                        ("X-Content-Type-Options", "nosniff"))) == [WARN_WEAK]
    assert _found(_with(("Referrer-Policy", "unsafe-url"))) == [ERROR_WEAK]
    assert _found(_with(("Referrer-Policy", "unsafe-url, no-referrer"))) == []
    assert _found(_with(("Referrer-Policy", "boh"))) == [WARN_WEAK]
    assert _found(_with(drop=["Referrer-Policy", "Permissions-Policy"])) == [WARN_MISSING] * 2


def test_api_answer_needs_fewer_headers():
    pairs = _with(("Content-Type", "application/json"), drop=["Content-Security-Policy"])
    assert _found(pairs) == [WARN_MISSING]


@pytest.mark.parametrize("cookie,expected", [
    ("sid=X; Secure; HttpOnly; SameSite=Lax", []),
    ("sid=X; HttpOnly; SameSite=Lax", [ERROR_WEAK]),
    ("sid=X; Secure; SameSite=Lax", [ERROR_WEAK]),
    ("lingua=it; Secure; SameSite=Lax", [WARN_WEAK]),
    ("XSRF-TOKEN=X; Secure; SameSite=Lax", [WARN_WEAK]),
    ("sid=X; Secure; HttpOnly", [WARN_WEAK]),
    ("sid=X; HttpOnly; SameSite=None", [ERROR_WEAK, ERROR_WEAK]),
    ("__Host-sid=X; Secure; HttpOnly; SameSite=Lax", [ERROR_WEAK]),
    ("sid=X; Secure; HttpOnly; SameSite=None", [WARN_WEAK]),
    ("mappa=X; Secure; HttpOnly; SameSite=None", []),
    ("sidebar=X; Secure; SameSite=Lax", [WARN_WEAK]),
    ("author=X; Secure; SameSite=Lax", [WARN_WEAK]),
    ("PHPSESSID=X; Secure; SameSite=Lax", [ERROR_WEAK]),
    ("ASP.NET_SessionId=X; Secure; SameSite=Lax", [ERROR_WEAK]),
    ("accessToken=X; Secure; SameSite=Lax", [ERROR_WEAK]),
    ("connect.sid=X; Secure; SameSite=Lax", [ERROR_WEAK]),
    ("sid=; Max-Age=0; Path=/", []), ("sid=; Max-Age=-1", []),
    ("sid=; Expires=Thu, 01 Jan 1970 00:00:00 GMT", []),
    ("sid=X; Max-Age=60; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Secure; SameSite=Lax", [ERROR_WEAK]),
    ("sid=X; Expires=boh; Secure; SameSite=Lax", [ERROR_WEAK]),
    ("__Host-sid=X; Secure; HttpOnly; SameSite=Lax; Path=/; Domain=a.test", [ERROR_WEAK]),
])
def test_cookies(cookie, expected):
    assert _found(_with(("Set-Cookie", cookie))) == expected


def test_no_secret_in_messages():
    pairs = [("Set-Cookie", "SEGRETO3"), ("Set-Cookie", "sid=SEGRETO4"),
             ("Content-Security-Policy", "script-src 'nonce-SEGRETO5' *; report-uri /?k=SEGRETO6"),
             ("X-Frame-Options", "SEGRETO7"), ("Referrer-Policy", "SEGRETO8"),
             ("X-Content-Type-Options", "SEGRETO9"),
             ("Strict-Transport-Security", "SEGRETO10")]
    text = "".join(d.message for d in headers.evaluate(True, 200, pairs))
    assert "SEGRETO" not in text


# ---------------------------------------------------------------- richiesta

@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.hits.append(self.path)
            time.sleep(self.server.delay)
            try:
                self.send_response(self.server.code)
                for key, value in self.server.pairs:
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(b"x" * self.server.size)
            except OSError:
                pass

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.code, srv.pairs, srv.delay, srv.hits, srv.size = 200, GOOD, 0, [], 0
    srv.url = f"http://127.0.0.1:{srv.server_port}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _config(root, url, production="https://app.example.com"):
    cfg = root / ".team-memory/config"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "project.yaml").write_text(yaml.safe_dump({
        "environments": {"dev": url, "production": production}, "dast_allowlist": [url]}),
        encoding="utf-8")


def test_script_passes_and_hides_values(project_root, server, run_script):
    _config(project_root, server.url)
    server.size = 3 * 1024 * 1024  # il corpo non si legge
    env = {"HTTP_PROXY": "http://127.0.0.1:9", "http_proxy": "http://127.0.0.1:9", "NO_PROXY": None,
           "no_proxy": None}
    code, out = run_script(SCRIPT, "--url", server.url + "/a?token=SEGRETO", env=env)
    assert (code, out["status"]) == (0, "pass"), out
    assert server.hits == ["/a?token=SEGRETO"]
    assert "SEGRETO" not in json.dumps(out)


def test_script_fails(project_root, server, run_script):
    _config(project_root, server.url)
    server.pairs = [("Content-Type", "text/html")]
    code, out = run_script(SCRIPT, "--url", server.url)
    assert (code, out["status"]) == (1, "fail")


@pytest.mark.parametrize("code", [302, 404, 500])
def test_other_statuses_never_pass(project_root, server, code):
    _config(project_root, server.url)
    server.code, server.pairs = code, GOOD + [("Location", server.url + "/x?k=SEGRETO")]
    status, _, details = headers.check(project_root, server.url)
    assert status == "not_run" and "PAGE_NOT_CHECKED" in [d.code for d in details]
    assert server.hits == ["/"]  # reindirizzamento non seguito
    assert "SEGRETO" not in "".join(d.message for d in details)


def test_refused_addresses_are_not_contacted(project_root, server, run_script):
    _config(project_root, "http://localhost:1")
    code, out = run_script(SCRIPT, "--url", server.url)
    assert (code, out["details"][0]["code"]) == (1, "TARGET_NOT_ALLOWED")
    _config(project_root, server.url, production=server.url)
    code, out = run_script(SCRIPT, "--url", server.url)
    assert (code, out["details"][0]["code"]) == (1, "PRODUCTION_TARGET")
    assert server.hits == []


def test_no_answer(project_root, server, monkeypatch):
    _config(project_root, server.url)
    monkeypatch.setattr(headers, "TIMEOUT_S", 0.3)
    server.delay = 1
    status, _, details = headers.check(project_root, server.url)
    assert (status, [d.code for d in details]) == ("not_run", ["ENV_NOT_READY"])


def test_too_many_header_bytes(project_root, server):
    _config(project_root, server.url)
    server.pairs = [(f"X-{i}", "a" * 60_000) for i in range(40)]
    status, _, details = headers.check(project_root, server.url)
    assert (status, [d.code for d in details]) == ("not_run", ["ENV_NOT_READY"])


def test_informational_answers_are_skipped(project_root):
    listener = socket.create_server(("127.0.0.1", 0))
    url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    _config(project_root, url)
    head = "".join(f"{name}: {value}\r\n" for name, value in GOOD)

    def serve():
        client, _ = listener.accept()
        with client:
            client.recv(9999)
            client.sendall(f"HTTP/1.1 103 Early Hints\r\nLink: </a.css>\r\n\r\n"
                           f"HTTP/1.1 200 OK\r\n{head}\r\n".encode())
    threading.Thread(target=serve, daemon=True).start()
    with listener:
        status, extra, _ = headers.check(project_root, url)
    assert (status, extra["http_status"]) == ("pass", 200)


@pytest.mark.parametrize("name", [
    ".AspNetCore.Identity.Application", ".AspNetCore.Cookies", ".AspNetCore.CookiesC1", ".ASPXAUTH",
    "wordpress_logged_in_0a1b", "wordpress_sec_0a1b", "REMEMBERME", "rememberMe"])
def test_framework_session_cookies(name):
    assert headers._is_session(name)


@pytest.mark.parametrize("name", [".AspNetCore.Culture", "wordpress_test_cookie", "_ga", "theme"])
def test_other_framework_cookies(name):
    assert not headers._is_session(name)
