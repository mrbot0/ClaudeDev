"""health-check.py: solo l'ambiente dichiarato, nessun reindirizzamento verso un altro host."""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from test_releases import RELEASE, code, outcomes, start

from avt import health, httpget, releases
from avt.errors import AvtError
from avt.paths import area_path

SCRIPT = "skills/deployment-strategy/scripts/health-check.py"
IMAGE = "app@sha256:" + "a" * 64
OTHER = "web@sha256:" + "b" * 64


def serve(answers):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.hits.append(self.path)
            status, place = answers.get(self.path, (404, None))
            self.send_response(status)
            if place:
                self.send_header("Location", place)
            self.end_headers()

        def log_message(self, *args):
            pass
    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.hits, srv.url = [], f"http://127.0.0.1:{srv.server_port}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


@pytest.fixture
def servers():
    made = []

    def _make(answers):
        made.append(serve(answers))
        return made[-1]
    yield _make
    for srv in made:
        srv.shutdown()
        srv.server_close()


@pytest.fixture
def configure(project_root):
    def _configure(staging, production="https://app.example.com", allow=None):
        (area_path(project_root, "config", create=True) / "project.yaml").write_text(
            f"schema_version: 1\nenvironments:\n  staging: \"{staging}\"\n  production: \"{production}\"\n"
            f"  dev: \"{staging}\"\ndast_allowlist: [\"{allow or staging}\"]\n{RELEASE}", encoding="utf-8")
        return project_root
    return _configure


def endpoints(root, text):
    (root / "e.yaml").write_text(text, encoding="utf-8")
    return "e.yaml"


def found(result):
    return result[0], [d.code for d in result[1]]


def test_default_page_and_declared_paths(servers, configure):
    srv = servers({"/": (200, None), "/salute?x=1": (204, None)})
    root = configure(srv.url)
    assert found(health.check(root, "staging", None)) == ("pass", [])
    file = endpoints(root, "endpoints: [{path: '/salute?x=1', status: 204}, {path: /manca}]")
    status, details, extra = health.check(root, "staging", file)
    assert status == "fail" and extra["checked"] == 2
    assert [(d.code, d.where) for d in details] == [("UNHEALTHY", "/manca")]
    assert srv.hits == ["/", "/salute?x=1", "/manca"]


def test_redirect_to_another_host_is_not_followed(servers, configure):
    other = servers({"/": (200, None), "/x": (200, None)})
    srv = servers({"/fuori": (302, other.url + "/x"), "/schema": (302, "//evil.example.test/"),
                   "/senza": (302, None), "/dentro": (302, "/altro")})
    root = configure(srv.url)
    for path in ("/fuori", "/schema", "/senza"):
        for status in (200, 302):
            file = endpoints(root, f"endpoints: [{{path: {path}, status: {status}}}]")
            assert found(health.check(root, "staging", file)) == ("fail", ["UNHEALTHY"]), (path, status)
    assert other.hits == []
    file = endpoints(root, "endpoints: [{path: /dentro, status: 302}]")
    assert found(health.check(root, "staging", file)) == ("pass", [])
    assert "/altro" not in srv.hits


def test_production_only_declared_paths(servers, configure):
    srv = servers({"/salute": (200, None)})
    root = configure("https://staging.example.test", srv.url)
    assert found(health.check(root, "production", None)) == ("not_run", ["ENDPOINTS_NOT_DECLARED"])
    assert srv.hits == []
    file = endpoints(root, "endpoints: [{path: /salute}]")
    assert found(health.check(root, "production", file)) == ("pass", [])


def test_refused_targets(servers, configure):
    srv = servers({"/": (200, None)})
    for config, env, expected in (({"production": srv.url}, "staging", "TARGET_NOT_ALLOWED"),
                                  ({"allow": "http://altro.test"}, "staging", "TARGET_NOT_ALLOWED"),
                                  ({}, srv.url, "ARGS_INVALID"), ({}, "collaudo", "ARGS_INVALID")):
        root = configure(srv.url, **config)
        with pytest.raises(AvtError) as err:
            health.check(root, env, None)
        assert err.value.code == expected
    assert srv.hits == []


@pytest.mark.parametrize("text", [
    "", "endpoints: []", "endpoints: x", "altro: 1", "endpoints: [{path: //evil.test/}]",
    "endpoints: [{path: 'http://evil.test/'}]", "endpoints: [{path: '@evil.test/'}]",
    "endpoints: [{path: /../x}]", "endpoints: [{path: '/a b'}]", "endpoints: [{path: '/a\\b'}]",
    "endpoints: [{path: /x, status: 500}]", "endpoints: [{path: /x, status: '200'}]",
    "endpoints: [{path: /x, method: POST}]", "endpoints: [" + "{path: /x}," * 21 + "]", "{"])
def test_bad_endpoints(servers, configure, text):
    srv = servers({})
    root = configure(srv.url)
    with pytest.raises(AvtError) as err:
        health.check(root, "staging", endpoints(root, text))
    assert err.value.code == "INPUT_INVALID" and err.value.status == "fail" and srv.hits == []


def test_no_answer_is_unhealthy(configure, monkeypatch):
    monkeypatch.setattr(httpget, "TIMEOUT_S", 2.0)
    assert found(health.check(configure("http://127.0.0.1:1"), "staging", None)) == ("fail", ["UNHEALTHY"])


def in_staging(root, version="1.4.0", artifacts=(IMAGE,), result="ok"):
    for artifact in artifacts:
        outcomes(root, version, artifact, names=releases.BEFORE_STAGING)
    assert start(root, "staging", version, artifacts) == []
    if result:
        releases.finish(root, result)


def test_smoke_outcome(servers, configure):
    answers = {"/": (200, None)}
    root = configure(servers(answers).url)

    def smoke(env="staging", version="1.4.0", artifacts=(IMAGE, OTHER)):
        return health.check(root, env, None, version, list(artifacts))

    def status(artifact=IMAGE):
        return releases.read_outcome(root, "smoke", artifact)["status"]
    for args in ({"env": "dev"}, {"env": "production"}, {"artifacts": ()}, {"version": None}, {"version": "1 0"}):
        assert code(smoke, **args) == "ARGS_INVALID"
    assert releases.read_outcome(root, "smoke") is None
    in_staging(root, artifacts=[IMAGE, OTHER])
    assert smoke()[0] == "pass" and status() == status(OTHER) == "pass"
    answers["/"] = (503, None)
    assert smoke()[0] == "fail" and status() == status(OTHER) == "fail"
    answers["/"] = (200, None)
    assert smoke(artifacts=[IMAGE])[0] == "pass" and (status(), status(OTHER)) == ("pass", "fail")
    # un controllo che non si può fare cancella l'esito buono
    assert code(smoke, version="1.5.0") == "VERSION_NOT_DEPLOYED" and status() == "fail"
    assert smoke()[0] == "pass"
    with pytest.raises(AvtError):
        health.check(root, "staging", "manca.yaml", "1.4.0", [IMAGE])
    assert status() == "fail"


@pytest.mark.parametrize("prepare", [
    lambda root: None, lambda root: in_staging(root, result=None), lambda root: in_staging(root, result="failed"),
    lambda root: in_staging(root, artifacts=[OTHER]),
    lambda root: (in_staging(root), in_staging(root, "1.5.0"))],
    ids=["mai", "in-corso", "fallito", "altro", "superato"])
def test_smoke_is_of_what_runs_in_staging(servers, configure, prepare):
    root = configure(servers({"/": (200, None)}).url)
    prepare(root)
    assert code(health.check, root, "staging", None, "1.4.0", [IMAGE]) == "VERSION_NOT_DEPLOYED"
    assert releases.read_outcome(root, "smoke", IMAGE)["status"] == "fail"


def test_in_doubt_an_environment_is_production(servers, configure, project_root):
    srv = servers({"/salute": (200, None)})
    configure("https://staging.example.test")
    path = area_path(project_root, "config") / "project.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("  dev:", "  clienti:").replace(
        "clienti: \"https://staging.example.test", f"clienti: \"{srv.url}"), encoding="utf-8")
    assert found(health.check(project_root, "clienti", None)) == ("not_run", ["ENDPOINTS_NOT_DECLARED"])
    file = endpoints(project_root, "endpoints: [{path: /salute}]")
    assert found(health.check(project_root, "clienti", file)) == ("pass", []) and srv.hits == ["/salute"]


def test_staging_on_the_host_of_a_production_in_doubt(servers, configure, project_root):
    srv = servers({"/": (200, None)})
    configure(srv.url)
    path = area_path(project_root, "config") / "project.yaml"
    path.write_text(path.read_text(encoding="utf-8").replace("  dev:", "  clienti:"), encoding="utf-8")
    assert code(health.check, project_root, "staging", None) == "TARGET_NOT_ALLOWED" and srv.hits == []


def test_an_address_with_a_query_is_refused(servers, configure):
    srv = servers({"/": (200, None)})
    for tail in ("/?x=1", "/#x"):
        root = configure(srv.url + tail, allow=srv.url)
        assert code(health.check, root, "staging", None) == "TARGET_NOT_ALLOWED"
    assert srv.hits == []


def test_script(servers, configure, run_script):
    configure(servers({"/": (200, None)}).url)
    exit_code, out = run_script(SCRIPT, "--env", "staging")
    assert exit_code == 0 and out["checked"] == 1
