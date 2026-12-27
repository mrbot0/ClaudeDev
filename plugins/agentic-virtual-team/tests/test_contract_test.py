"""`contract-test.py`: esempi del contratto contro i loro schemi, e risposte GET di un fornitore."""
import json
import os
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import yaml

from avt import contracttest, httpget
from avt.errors import AvtError

SCRIPT = "skills/integration-engineering/scripts/contract-test.py"
ORDER = {"type": "object", "required": ["id"], "properties": {"id": {"type": "integer"}}}


def _ok(schema=None, **media):
    return {"200": {"description": "ok", "content": {"application/json": {
        "schema": ORDER if schema is None else schema, **media}}}}


def _doc(paths, version="3.1.0", **extra):
    return {"openapi": version, "info": {"title": "t", "version": "1"}, "paths": paths, **extra}


def _codes(details):
    return [d.code for d in details]


def _examples(paths, **kw):
    return contracttest.check_examples(_doc(paths, **kw))


# ---------------------------------------------------------------- esempi

def test_valid_examples_pass():
    status, details, extra = _examples({"/o": {"get": {"responses": _ok(example={"id": 1})}}})
    assert (status, details) == ("pass", []) and extra["examples_checked"] == 1


@pytest.mark.parametrize("operation,where", [
    ({"responses": _ok(example={"id": "x"})}, "GET /o risposta 200 application/json"),
    ({"responses": _ok(examples={"a": {"value": {}}})}, "GET /o risposta 200 application/json (a)"),
    ({"responses": _ok({**ORDER, "example": {}})}, "GET /o risposta 200 application/json schema"),
    ({"responses": {}, "requestBody": {"content": {"application/problem+json": {
        "schema": ORDER, "example": []}}}}, "GET /o richiesta application/problem+json"),
    ({"responses": {}, "parameters": [{"name": "n", "in": "query", "schema": {"type": "integer"},
                                       "example": "x"}]}, "GET /o parametro n"),
    ({"responses": {"200": {"description": "", "headers": {"X-N": {
        "schema": {"type": "integer"}, "example": "x"}}}}}, "GET /o risposta 200 intestazione X-N"),
])
def test_violations_say_where(operation, where):
    status, details, _ = _examples({"/o": {"get": operation}})
    assert status == "fail" and _codes(details) == ["CONTRACT_VIOLATION"]
    assert details[0].where == where


def test_refs_components_webhooks_and_callbacks():
    bad = {"post": {"responses": {}, "requestBody": {"content": {"application/json": {
        "schema": {"$ref": "#/components/schemas/O"}, "examples": {
            "e": {"$ref": "#/components/examples/E"}}}}}}}
    components = {"schemas": {"O": ORDER, "Solo": {"type": "string", "example": 3}},
                  "examples": {"E": {"value": {"id": "x"}}}}
    status, details, _ = _examples({"/o": {**bad, "get": {
        "responses": {}, "callbacks": {"c": {"{$url}": bad}}}}},
        webhooks={"nuovo": bad}, components=components)
    assert status == "fail" and _codes(details) == ["CONTRACT_VIOLATION"] * 4
    assert details[-1].where == "#/components/schemas/Solo"


def test_schema_example_shared_by_ref_is_checked_once():
    doc = {"/a": {"get": {"responses": _ok({"$ref": "#/components/schemas/O"})}},
           "/b": {"get": {"responses": _ok({"$ref": "#/components/schemas/O"})}}}
    _, _, extra = _examples(doc, components={"schemas": {"O": {**ORDER, "example": {"id": 1}}}})
    assert extra["examples_checked"] == 1


def test_unsupported_keyword_is_declared_not_ignored():
    schema = {"contains": {"type": "string"}}
    status, details, extra = _examples({"/o": {"get": {"responses": _ok(schema, example=[1])}}})
    assert status == "not_run" and extra["examples_unchecked"] == 1
    assert _codes(details) == ["SCHEMA_KEYWORD_UNSUPPORTED"]
    assert "contains" in details[0].message


def test_malformed_schema_fails():
    status, details, _ = _examples({"/o": {"get": {"responses": _ok({"type": "x"}, example=1)}}})
    assert status == "fail" and _codes(details) == ["SCHEMA_INVALID"]


def test_malformed_schema_fails_even_without_examples():
    status, details, _ = _examples({"/o": {"get": {"responses": _ok({"type": "x"})}}})
    assert status == "fail" and _codes(details) == ["SCHEMA_INVALID", "NO_EXAMPLES"]


def test_no_examples_is_not_a_success():
    status, details, _ = _examples({"/o": {"get": {"responses": _ok()}}})
    assert status == "not_run" and _codes(details) == ["NO_EXAMPLES"]
    assert _examples({})[0] == "not_run"


def test_examples_that_cannot_be_checked():
    csv = {"200": {"description": "", "content": {"text/csv": {"schema": ORDER, "example": "a;b"}}}}
    external = _ok(examples={"a": {"externalValue": "https://x.example/a.json"}})
    status, details, extra = _examples({"/a": {"get": {"responses": csv}},
                                        "/b": {"get": {"responses": external}},
                                        "/c": {"get": {"responses": _ok(example={"id": 1})}}})
    assert status == "not_run" and extra["examples_unchecked"] == 2
    assert extra["examples_checked"] == 1
    assert _codes(details) == ["EXAMPLE_NOT_CHECKED"] * 2


def test_read_only_is_optional_in_requests():
    schema = {"required": ["id"], "properties": {"id": {"readOnly": True}}}
    body = {"content": {"application/json": {"schema": schema, "example": {}}}}
    assert _examples({"/o": {"post": {"requestBody": body, "responses": {}}}})[0] == "pass"
    assert _examples({"/o": {"post": {"responses": _ok(schema, example={})}}})[0] == "fail"


def test_malformed_sections_do_not_crash():
    for op in ({"responses": []}, {"responses": {"200": 3}}, {"parameters": "x"},
               {"requestBody": []}, {"requestBody": {"content": {"application/json": 1}}},
               {"responses": {"200": {"content": {"application/json": {"examples": []}}}}},
               {"callbacks": {"a": 3}}):
        assert _examples({"/o": {"get": op}})[0] == "not_run"


# ---------------------------------------------------------------- fornitore

@pytest.fixture
def server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.hits.append((self.path, dict(self.headers)))
            code, headers, body = self.server.answer(self.path)
            try:
                self.send_response(code)
                for key, value in headers.items():
                    self.send_header(key, value)
                self.end_headers()
                for chunk in body if isinstance(body, list) else [body]:
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    if isinstance(body, list):
                        time.sleep(0.05)
            except OSError:
                pass

        def log_message(self, *args):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    srv.daemon_threads = True
    srv.hits, srv.url = [], f"http://127.0.0.1:{srv.server_port}"
    srv.answer = lambda path: (200, {"Content-Type": "application/json"}, b'{"id": 1}')
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _config(root, url, production="https://app.example.com"):
    cfg = root / ".team-memory/config"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "project.yaml").write_text(yaml.safe_dump(
        {"environments": {"production": production}, "dast_allowlist": [url]}), encoding="utf-8")


def _provider(root, server, paths, base="", **kw):
    _config(root, server.url)
    return contracttest.check_provider(root, _doc(paths, **kw), server.url + base)


def test_provider_that_respects_the_contract(project_root, server):
    status, details, extra = _provider(project_root, server, {"/o": {
        "get": {"responses": _ok()}, "post": {"responses": _ok()}}}, base="/v1/")
    assert status == "pass" and extra["operations_verified"] == 1
    assert [d.severity for d in details] == ["info"]  # la POST non si chiama e si dichiara
    assert [path for path, _ in server.hits] == ["/v1/o"]


@pytest.mark.parametrize("answer,text", [
    ((200, {"Content-Type": "application/json"}, b'{"id": "segreto"}'), "id"),
    ((200, {"Content-Type": "application/json"}, b'{'), "JSON"),
    ((200, {"Content-Type": "application/json"}, b'{"id": NaN}'), "JSON"),
    ((200, {"Content-Type": "text/html"}, b'<p>'), "text/html"),
    ((200, {}, b'{"id": 1}'), "Content-Type"),
    ((500, {}, b''), "500"),
    ((302, {"Location": "https://altrove.example/"}, b''), "302"),
])
def test_provider_violations(project_root, server, answer, text):
    server.answer = lambda path: answer
    status, details, _ = _provider(project_root, server, {"/o": {"get": {"responses": _ok()}}})
    assert status == "fail" and _codes(details) == ["CONTRACT_VIOLATION"]
    assert text in details[0].message and "segreto" not in details[0].message
    assert len(server.hits) == 1  # nessun reindirizzamento seguito


def test_required_response_header(project_root, server):
    responses = _ok()
    responses["200"]["headers"] = {"X-Total": {"required": True, "schema": {"type": "integer"}}}
    status, details, _ = _provider(project_root, server, {"/o": {"get": {"responses": responses}}})
    assert status == "fail" and "X-Total" in details[0].message


def test_parameters_come_from_examples(project_root, server):
    parameters = [
        {"name": "id", "in": "path", "required": True, "example": "a b?c#d", "schema": {}},
        {"name": "q", "in": "query", "required": True, "schema": {"type": "string", "example": "è&x"}},
        {"name": "l", "in": "query", "required": True, "example": [1, 2], "schema": {}},
        {"name": "X-T", "in": "header", "required": True, "examples": {"a": {"value": True}}},
        {"name": "libero", "in": "query", "schema": {}}]
    status, _, _ = _provider(project_root, server, {"/o/{id}": {
        "parameters": parameters, "get": {"responses": _ok()}}})
    assert status == "pass"
    path, headers = server.hits[0]
    assert path == "/o/a%20b%3Fc%23d?q=%C3%A8%26x&l=1&l=2" and headers["X-T"] == "true"
    assert "Authorization" not in headers


@pytest.mark.parametrize("path,op,extra", [
    ("/o/{id}", {"parameters": [{"name": "id", "in": "path", "required": True}]}, {}),
    ("/o/{id}", {}, {}),
    ("/o/{id}", {"parameters": [{"name": "id", "in": "path", "required": True,
                                 "example": ".."}]}, {}),
    ("/o", {"parameters": [{"name": "Host", "in": "header", "required": True,
                            "example": "evil.example"}]}, {}),
    ("/o", {"parameters": [{"name": "X-A", "in": "header", "required": True,
                            "example": "a\r\nX-B: 1"}]}, {}),
    ("/o", {"security": [{"token": []}]}, {}),
    ("/o", {}, {"security": [{"token": []}]}),
    ("/o", {"requestBody": {"required": True, "content": {}}}, {}),
    ("//evil.example/o", {}, {}), ("http://evil.example/o", {}, {}), ("@evil.example", {}, {}),
    ("/../o", {}, {}), ("/a%2fb", {}, {}), ("/a%5Cb", {}, {}), ("/..;/o", {}, {}),
    ("/%2e%2E;x/o", {}, {}), ("/a\\b", {}, {}),
    ("/o/{id}", {"parameters": [{"name": "id", "in": "path", "required": True,
                                 "example": "a/b"}]}, {}),
    ("/o/{id}", {"parameters": [{"name": "id", "in": "path", "required": True,
                                 "example": "..;"}]}, {}),
    ("/o/{id}", {"parameters": [{"name": "id", "in": "path", "required": True,
                                 "example": "\ud800"}]}, {}),
    ("/o", {"parameters": [{"name": "\ud800", "in": "query", "required": True,
                            "example": "a"}]}, {}), ("/a b", {}, {}), ("/a?b=1", {}, {}),
])
def test_operations_that_cannot_be_called(project_root, server, path, op, extra):
    status, details, out = _provider(project_root, server, {
        path: {"get": {"responses": _ok(), **op}}}, **extra)
    assert status == "not_run" and server.hits == []
    assert _codes(details) == ["OPERATION_NOT_VERIFIED"] and out["operations_unverified"] == 1


@pytest.mark.parametrize("name", [
    "X-HTTP-Method-Override", "x_http_method_override", "X-HTTP-Method", "X-Method-Override",
    "X-Original-URL", "X-Rewrite-URL", "Forwarded", "X-Forwarded-Host", "X_Forwarded_For",
    "X-Real-IP", "X-Original-Method", "X-Host", "X-HTTP-Host-Override", "X-Forwarded",
    "True-Client-IP", "CF-Connecting-IP", "X-Remote-User", "X-Original-Host"])
def test_headers_that_change_the_request_are_not_sent(project_root, server, name):
    status, details, _ = _provider(project_root, server, {"/o": {"get": {
        "responses": _ok(), "parameters": [{"name": name, "in": "header", "required": True,
                                            "example": "DELETE"}]}}})
    assert status == "not_run" and server.hits == []
    assert _codes(details) == ["OPERATION_NOT_VERIFIED"]


@pytest.mark.parametrize("name,sent", [
    ("_method", False), ("$method", False), ("X-HTTP-Method-Override", False), ("methodOverride", False),
    ("method_override", False), ("method", True), ("payment_method", True), ("host", True)])
def test_query_names_that_change_the_method_are_not_sent(project_root, server, name, sent):
    status, _, _ = _provider(project_root, server, {"/o": {"get": {
        "responses": _ok(), "parameters": [{"name": name, "in": "query", "required": True,
                                            "example": "DELETE"}]}}})
    assert (status, len(server.hits)) == (("pass", 1) if sent else ("not_run", 0))


@pytest.mark.parametrize("name", ["X-Request-Id", "X-Api-Version", "Accept-Language", "X-Tenant", "If-Match"])
def test_ordinary_headers_are_sent(project_root, server, name):
    status, _, _ = _provider(project_root, server, {"/o": {"get": {
        "responses": _ok(), "parameters": [{"name": name, "in": "header", "required": True,
                                            "example": "1"}]}}})
    assert status == "pass" and server.hits[0][1][name] == "1"


def test_optional_security_is_called(project_root, server):
    status, _, _ = _provider(project_root, server, {"/o": {"get": {
        "responses": _ok(), "security": [{}, {"token": []}]}}})
    assert status == "pass"


def test_documented_error_does_not_verify_the_operation(project_root, server):
    server.answer = lambda path: (404, {}, b"")
    status, details, _ = _provider(project_root, server, {"/o": {"get": {
        "responses": {**_ok(), "404": {"description": ""}}}}})
    assert status == "not_run" and _codes(details) == ["OPERATION_NOT_VERIFIED"]


@pytest.mark.parametrize("answer,responses,text", [
    ((503, {"Content-Type": "application/json"}, b'{"id": 1}'), {"default": _ok()["200"]}, "503"),
    ((200, {"Content-Type": "application/xml"}, b"<o/>"),
     {"200": {"description": "", "content": {"application/xml": {"schema": ORDER}}}}, "xml"),
])
def test_answers_that_prove_nothing(project_root, server, answer, responses, text):
    server.answer = lambda path: answer
    status, details, _ = _provider(project_root, server, {"/o": {"get": {"responses": responses}}})
    assert status == "not_run" and _codes(details) == ["OPERATION_NOT_VERIFIED"]
    assert text in details[0].message


def test_one_unverified_operation_is_not_a_success(project_root, server):
    status, _, extra = _provider(project_root, server, {
        "/o": {"get": {"responses": _ok()}},
        "/x": {"get": {"responses": _ok(), "security": [{"token": []}]}}})
    assert status == "not_run"
    assert (extra["operations_verified"], extra["operations_unverified"]) == (1, 1)


def test_provisional_answers_are_skipped(project_root, server):
    """103 Early Hints prima della risposta vera."""
    with socket.create_server(("127.0.0.1", 0)) as listener:
        def serve():
            peer, _ = listener.accept()
            with peer:
                peer.recv(65536)
                peer.sendall(b"HTTP/1.1 103 Early Hints\r\nLink: </a.css>\r\n\r\n"
                             b"HTTP/1.1 200 OK\r\nX-B: 1\r\nX-A: 2\r\nX-B: 3\r\n\r\nciao")
        threading.Thread(target=serve, daemon=True).start()
        answer = httpget.get(f"http://127.0.0.1:{listener.getsockname()[1]}/")
    assert (answer.status, answer.body) == (200, b"ciao")
    assert answer.pairs == [("X-B", "1"), ("X-A", "2"), ("X-B", "3")]
    assert answer.headers == {"x-b": "1, 3", "x-a": "2"}


def test_endless_provisional_answers(monkeypatch):
    monkeypatch.setattr(httpget, "MAX_HEADER_BYTES", 10_000)
    with socket.create_server(("127.0.0.1", 0)) as listener:
        def serve():
            peer, _ = listener.accept()
            with peer:
                try:
                    while True:
                        peer.sendall(b"HTTP/1.1 103 Early Hints\r\nX-A: 1\r\n\r\n" * 100)
                except OSError:
                    pass
        threading.Thread(target=serve, daemon=True).start()
        with pytest.raises(httpget.RequestFailed, match="intestazioni oltre"):
            httpget.get(f"http://127.0.0.1:{listener.getsockname()[1]}/")


def test_failure_does_not_repeat_the_server(server):
    with socket.create_server(("127.0.0.1", 0)) as listener:
        def serve():
            peer, _ = listener.accept()
            with peer:
                peer.recv(65536)
                peer.sendall(b"segreto\r\n\r\n")
        threading.Thread(target=serve, daemon=True).start()
        with pytest.raises(httpget.RequestFailed) as exc:
            httpget.get(f"http://127.0.0.1:{listener.getsockname()[1]}/")
    assert str(exc.value) == "BadStatusLine"


def test_get_without_body(server):
    server.answer = lambda path: (200, {}, [b"a"] * 100)
    start = time.monotonic()
    answer = httpget.get(server.url, body=False, timeout_s=3)
    assert (answer.status, answer.body) == (200, b"") and time.monotonic() - start < 2


def test_costly_schema_does_not_hide_other_findings(monkeypatch):
    from avt import jsonschema_lite
    monkeypatch.setattr(jsonschema_lite, "MAX_STEPS", 2000)
    levels = {f"L{i}": {"anyOf": [{"$ref": f"#/components/schemas/L{i + 1}"}] * 2 + [
        {"type": "string"}]} for i in range(30)}
    components = {"schemas": {**levels, "L30": {"type": "string"}}}
    status, details, _ = _examples({
        "/a": {"get": {"responses": _ok({"$ref": "#/components/schemas/L0"}, example=1)}},
        "/b": {"get": {"responses": _ok(example={"id": "x"})}}}, components=components)
    assert status == "fail"
    assert _codes(details) == ["EXAMPLE_NOT_CHECKED", "CONTRACT_VIOLATION"]


def test_huge_body_is_read_up_to_the_limit(project_root, server):
    server.answer = lambda path: (200, {"Content-Type": "application/json"},
                                  b'"' + b"a" * (3 * 1024 * 1024) + b'"')
    status, details, _ = _provider(project_root, server, {"/o": {"get": {"responses": _ok({})}}})
    assert status == "not_run" and "1048576" in details[0].message


def test_slow_answer_has_one_deadline(project_root, server, monkeypatch):
    """Un server che manda un byte ogni tanto non allunga l'attesa."""
    monkeypatch.setattr(httpget, "TIMEOUT_S", 0.4)
    server.answer = lambda path: (200, {"Content-Type": "application/json"}, [b" "] * 100)
    start = time.monotonic()
    status, details, _ = _provider(project_root, server, {"/o": {"get": {"responses": _ok()}}})
    assert status == "not_run" and time.monotonic() - start < 3
    assert _codes(details) == ["OPERATION_NOT_VERIFIED", "ENV_NOT_READY"]


def test_provider_down(project_root, server):
    server.shutdown()
    server.server_close()
    paths = {f"/o{i}": {"get": {"responses": _ok()}} for i in range(20)}
    status, details, extra = _provider(project_root, server, paths)
    assert status == "not_run" and "ENV_NOT_READY" in _codes(details)
    assert extra["operations_unverified"] == 20


def test_environment_proxy_is_not_used(project_root, server, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "")
    assert _provider(project_root, server, {"/o": {"get": {"responses": _ok()}}})[0] == "pass"


@pytest.mark.parametrize("url,code", [("https://app.example.com", "PRODUCTION_TARGET"),
                                      ("http://127.0.0.1:9", "TARGET_NOT_ALLOWED"),
                                      ("file:///etc/passwd", "TARGET_NOT_ALLOWED")])
def test_url_goes_through_the_guard(project_root, server, url, code):
    _config(project_root, server.url)
    with pytest.raises(AvtError) as exc:
        contracttest.check_provider(project_root, _doc({}), url)
    assert exc.value.code == code


def test_base_url_with_query_is_refused(project_root, server):
    _config(project_root, server.url)
    with pytest.raises(AvtError) as exc:
        contracttest.check_provider(project_root, _doc({}), server.url + "/a?x=1")
    assert exc.value.code == "ARGS_INVALID"


# ---------------------------------------------------------------- script

def _write(root, name, data):
    (root / name).write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


def test_script_examples(run_script, project_root):
    _write(project_root, "c.json", _doc({"/o": {"get": {"responses": _ok(example={"id": 1})}}}))
    code, out = run_script(SCRIPT, "--contract", "c.json")
    assert code == 0 and out["status"] == "pass" and out["mode"] == "examples"


def test_script_provider(run_script, project_root, server):
    _config(project_root, server.url)
    _write(project_root, "c.json", _doc({"/o": {"get": {"responses": _ok()}}}))
    code, out = run_script(SCRIPT, "--contract", "c.json", "--provider-url", server.url)
    assert code == 0 and out["mode"] == "provider" and out["operations_verified"] == 1
    _write(project_root, "c.json", _doc({"/o": {"get": {"responses": _ok()},
                                                "post": {"responses": _ok()}}}))
    code, out = run_script(SCRIPT, "--contract", "c.json", "--provider-url", server.url)
    assert code == 0 and out["operations_never_called"] == 1
    assert "1 non GET mai chiamate" in out["summary"]
    code, out = run_script(SCRIPT, "--contract", "c.json", "--provider-url",
                           "https://app.example.com")
    assert code == 1 and out["details"][0]["code"] == "PRODUCTION_TARGET"


@pytest.mark.parametrize("text,expected,status", [
    ("", "CONTRACT_INVALID", 1), ("a: [", "CONTRACT_INVALID", 1), ("[]", "CONTRACT_INVALID", 1),
    ("asyncapi: 3.0.0", "CONTRACT_FORMAT_UNSUPPORTED", 3),
    ("openapi: 4.0.0", "CONTRACT_FORMAT_UNSUPPORTED", 3),
    ("openapi: 3.1.0\nx: " + "a" * 5_300_000, "INPUT_TOO_LARGE", 1)],
    ids=["vuoto", "yaml", "lista", "asyncapi", "versione", "enorme"])
def test_script_bad_contracts(run_script, project_root, text, expected, status):
    _write(project_root, "c.yaml", text)
    code, out = run_script(SCRIPT, "--contract", "c.yaml")
    assert code == status and out["details"][0]["code"] == expected
    assert run_script(SCRIPT, "--contract", "manca.yaml")[1]["details"][0]["code"] == \
        "CONTRACT_NOT_FOUND"
