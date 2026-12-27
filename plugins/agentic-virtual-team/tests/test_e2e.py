"""`e2e-run.py`: suite end-to-end dichiarate in `checks.e2e`, con l'ambiente controllato prima."""
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import yaml

from avt import e2e, junit, tools
from avt.errors import AvtError

SCRIPT = "skills/e2e-integration-testing/scripts/e2e-run.py"
GREEN = '<testsuite><testcase classname="t" name="test_a"/></testsuite>'


def _config(root, **data):
    cfg = root / ".team-memory/config"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "project.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


@pytest.fixture
def server():
    """Server locale con stato e intestazioni scelti dal test; `hits` sono i percorsi chiesti."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self.server.hits.append(self.path)
            time.sleep(self.server.delay)
            try:
                self.send_response(self.server.code)
                for key, value in self.server.headers.items():
                    self.send_header(key, value)
                self.end_headers()
            except OSError:
                pass

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.code, srv.headers, srv.delay, srv.hits = 200, {}, 0, []
    srv.url = f"http://127.0.0.1:{srv.server_port}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _project(root, url, command, **extra):
    _config(root, environments={"dev": url, "production": "https://app.example.com"},
            dast_allowlist=[url], checks={"e2e": {"ordini": command}}, **extra)


def _suite(report: str | None = None, code: int = 0, body: str = "") -> list[str]:
    """Comando Python che scrive `report` nel percorso `{report}` ed esce con `code`."""
    program = (f"import os,sys\n{body}\n"
               + (f"open(sys.argv[1],'w',encoding='utf-8').write({report!r})\n" if report is not None
                  else "")
               + f"sys.exit({code})")
    return [sys.executable, "-c", program, "{report}"]


def _codes(details):
    return [d.code for d in details]


def _never(monkeypatch):
    def run(*args, **kwargs):
        raise AssertionError("la suite non doveva partire")
    monkeypatch.setattr(tools, "run", run)


def test_green_suite_passes_and_gets_the_environment(project_root, server):
    body = f"assert os.environ['AVT_TARGET']=='dev' and os.environ['AVT_TARGET_URL']=={server.url!r}"
    _project(project_root, server.url, _suite(GREEN, body=body))
    status, extra, details = e2e.run(project_root, "ordini", None)
    assert (status, details) == ("pass", [])
    assert extra["passed"] == 1 and extra["environment"] == "dev"
    assert server.hits == ["/"]


def test_url_placeholder(project_root, server):
    command = [sys.executable, "-c",
               f"import sys; sys.exit(sys.argv[1] != '--base={server.url}')", "--base={url}"]
    _project(project_root, server.url, command)
    status, extra, details = e2e.run(project_root, "ordini", "dev")
    # il comando ha ricevuto l'indirizzo, ma senza {report} non si sa se ha eseguito test
    assert status == "not_run" and _codes(details) == ["NO_TEST_REPORT"]
    assert extra["passed"] is None


def test_failures_are_listed(project_root, server):
    report = ('<testsuites><testsuite><testcase classname="t" name="test_REQ_0001_a">'
              '<failure message="atteso 3"/></testcase><testcase classname="t" name="b"/>'
              '</testsuite></testsuites>')
    _project(project_root, server.url, _suite(report, 1))
    status, extra, details = e2e.run(project_root, "ordini", None)
    assert status == "fail" and _codes(details) == ["TESTS_FAILED"]
    assert "test_REQ_0001_a" in details[0].message and "atteso 3" in details[0].message
    assert extra["failed"] == 1 and extra["passed"] == 1
    # un'uscita 0 non cancella un fallimento del report
    _project(project_root, server.url, _suite(report, 0))
    assert e2e.run(project_root, "ordini", None)[0] == "fail"


def test_nonzero_exit_without_failed_tests(project_root, server):
    _project(project_root, server.url, _suite(GREEN, 1))
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "fail" and _codes(details) == ["RUN_ERROR"]


def test_exit_code_only(project_root, server):
    _project(project_root, server.url, [sys.executable, "-c", "import sys; sys.exit('rotto')"])
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "fail" and _codes(details) == ["TESTS_FAILED", "NO_TEST_REPORT"]
    assert "rotto" in details[0].message


@pytest.mark.parametrize("report", [
    '<testsuite><testcase name="a"><flakyFailure message="x"/></testcase></testsuite>',
    '<testsuite><testcase name="a"><failure/></testcase><testcase name="a"/></testsuite>',
])
def test_flaky_is_a_warning(project_root, server, report):
    _project(project_root, server.url, _suite(report))
    status, extra, details = e2e.run(project_root, "ordini", None)
    assert status == "pass" and _codes(details) == ["TEST_FLAKY"]
    assert details[0].severity == "warning" and extra["flaky"] == 1 and extra["failed"] == 0


@pytest.mark.parametrize("report", [
    "<testsuite/>", '<testsuite><testcase name="a"><skipped/></testcase></testsuite>'])
def test_nothing_executed_is_not_run(project_root, server, report):
    _project(project_root, server.url, _suite(report))
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "not_run" and _codes(details) == ["NO_TESTS_RUN"]


@pytest.mark.parametrize("report", [
    None, "", "<testsuite>", '<!DOCTYPE a [<!ENTITY x "y">]><testsuite/>', "x" * (5 * 1024 * 1024 + 1)],
    ids=["assente", "vuoto", "troncato", "dtd", "enorme"])
def test_unusable_report_is_an_error(project_root, server, report):
    body = f"open(sys.argv[1],'w').write('x'*{len(report)})" if report and len(report) > 9999 else ""
    _project(project_root, server.url, _suite(None if body else report, body=body))
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "error" and _codes(details) == ["TOOL_ERROR"]


def test_pytest_without_tests_is_not_run(project_root, server):
    (project_root / "vuota").mkdir()
    _project(project_root, server.url, [sys.executable, "-m", "pytest", "-p", "no:cacheprovider",
                                        "vuota"])
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "not_run" and _codes(details)[0] == "NO_TESTS_COLLECTED"


def test_browsers_are_not_repetitions(project_root, server):
    report = ('<testsuites><testsuite name="chromium"><testcase classname="a" name="x"><failure/>'
              '</testcase></testsuite><testsuite name="firefox"><testcase classname="a" name="x"/>'
              '</testsuite></testsuites>')
    _project(project_root, server.url, _suite(report))
    status, extra, details = e2e.run(project_root, "ordini", None)
    assert status == "fail" and _codes(details) == ["TESTS_FAILED"] and extra["flaky"] == 0


@pytest.mark.parametrize("command,pytest_runs", [
    ([sys.executable, "-B", "-m", "pytest"], True), (["uv", "run", "pytest"], True),
    (["poetry", "run", "pytest", "tests"], True), (["py.test"], True), (["C:/x/pytest.exe"], True),
    (["node", "pytest"], False)])
def test_pytest_behind_a_launcher(command, pytest_runs):
    result = tools.ToolRun("x", command, 5, "", "", False, False, False, 1)
    status, details = e2e._judge(command, result, None, {})[:2]
    assert status == ("not_run" if pytest_runs else "fail")
    assert _codes(details)[0] == ("NO_TESTS_COLLECTED" if pytest_runs else "TESTS_FAILED")


@pytest.mark.parametrize("secret", [
    "conn postgres://admin:S3gretissima@db/x", "Authorization: Bearer eyJS3gretissima.aa.bb",
    "password=S3gretissima"], ids=["url", "bearer", "password"])
@pytest.mark.parametrize("report", [False, True])
def test_secrets_are_hidden(project_root, server, secret, report):
    xml = (f'<testsuite><testcase name="a[{secret}]"><failure message="{secret}"/></testcase>'
           f'<error message="{secret}"/></testsuite>')
    # nell'uscita il segreto sta a cavallo del taglio: va tolto prima
    command = (_suite(xml, 1) if report else
               [sys.executable, "-c", f"import sys; sys.exit({secret + ' ' + 'x' * 285!r})"])
    _project(project_root, server.url, command)
    _, _, details = e2e.run(project_root, "ordini", None)
    assert details and "etissima" not in " ".join(d.message for d in details)


# ---------------------------------------------------------------- report conservato

KEPT = ".team-memory/stato/e2e/ordini.xml"


def test_report_is_kept_and_replaced(project_root, server):
    _project(project_root, server.url, _suite(GREEN))
    _, extra, _ = e2e.run(project_root, "ordini", None)
    assert extra["report_path"] == KEPT
    kept = (project_root / KEPT).read_text(encoding="utf-8")
    assert junit.parse(kept, "x") == junit.parse(GREEN, "x")
    assert (project_root / KEPT).with_name(".gitignore").read_text(encoding="utf-8") == "*\n"
    server.code = 503  # la suite non parte: il report vecchio non deve restare
    _, extra, _ = e2e.run(project_root, "ordini", None)
    assert extra["report_path"] is None and not (project_root / KEPT).exists()


def test_unusable_report_is_not_kept(project_root, server):
    _project(project_root, server.url, _suite("<testsuite>"))
    _, extra, _ = e2e.run(project_root, "ordini", None)
    assert extra["report_path"] is None and not (project_root / KEPT).exists()


def test_report_folder_link_is_refused(project_root, server, tmp_path, monkeypatch):
    _never(monkeypatch)
    _project(project_root, server.url, _suite(GREEN))
    outside = tmp_path / "fuori"
    outside.mkdir()
    (outside / "ordini.xml").write_text("altrui", encoding="utf-8")
    link = project_root / ".team-memory/stato/e2e"
    link.parent.mkdir(exist_ok=True)
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:
        if subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(outside)],
                          capture_output=True).returncode:
            pytest.skip("collegamenti non disponibili")
    with pytest.raises(AvtError) as exc:
        e2e.run(project_root, "ordini", None)
    assert exc.value.code == "CONFIG_INVALID"
    assert (outside / "ordini.xml").read_text(encoding="utf-8") == "altrui"


def test_missing_program_and_timeout(project_root, server, monkeypatch):
    _project(project_root, server.url, ["programma-che-non-esiste"])
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "not_run" and _codes(details) == ["TOOL_NOT_INSTALLED"]
    monkeypatch.setattr(e2e, "RUN_TIMEOUT_S", 0.5)
    _project(project_root, server.url, [sys.executable, "-c", "import time; time.sleep(30)"])
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "error" and _codes(details) == ["TOOL_TIMEOUT"]


# ---------------------------------------------------------------- ambiente

@pytest.mark.parametrize("code,ready", [(204, True), (404, True), (401, True), (302, True),
                                        (500, False), (503, False)])
def test_readiness_by_status(project_root, server, monkeypatch, code, ready):
    server.code = code
    server.headers = {"Location": server.url + "/altrove"}
    _project(project_root, server.url, _suite(GREEN))
    if not ready:
        _never(monkeypatch)
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == ("pass" if ready else "not_run")
    assert _codes(details) == ([] if ready else ["ENV_NOT_READY"])
    assert server.hits == ["/"]  # il reindirizzamento non si segue


def test_environment_down(project_root, server, monkeypatch):
    _never(monkeypatch)
    server.shutdown()
    server.server_close()
    _project(project_root, server.url, _suite(GREEN))
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "not_run" and _codes(details) == ["ENV_NOT_READY"]


def test_environment_too_slow(project_root, server, monkeypatch):
    _never(monkeypatch)
    monkeypatch.setattr(e2e, "READY_TIMEOUT_S", 0.3)
    server.delay = 1.5
    _project(project_root, server.url, _suite(GREEN))
    start = time.monotonic()
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "not_run" and _codes(details) == ["ENV_NOT_READY"]
    assert time.monotonic() - start < 1.4


@pytest.mark.parametrize("environments,env", [
    ({"production": "https://app.example.com"}, "production"),
    ({"dev": "https://APP.example.com:443/x", "production": "https://app.example.com"}, "dev"),
    ({"dev": "https://altro.example.test", "production": "https://app.example.com"}, "dev"),
])
def test_never_production(project_root, monkeypatch, environments, env):
    _never(monkeypatch)
    monkeypatch.setattr(e2e, "not_ready", lambda url: pytest.fail("indirizzo contattato"))
    _config(project_root, environments=environments, dast_allowlist=["https://app.example.com"],
            checks={"e2e": {"ordini": ["pytest"]}})
    status, _, details = e2e.run(project_root, "ordini", env)
    assert status == "fail" and _codes(details) == ["TARGET_NOT_ALLOWED"]


PROD = "https://app.example.com/"


@pytest.mark.parametrize("argument,code", [
    (PROD + "api", "PRODUCTION_TARGET"),
    ("{url}/," + PROD, "PRODUCTION_TARGET"),
    ("{url}/;" + PROD, "PRODUCTION_TARGET"),
    ("{url}," + PROD, "PRODUCTION_TARGET"),
    ("{url}/?next=" + PROD, "PRODUCTION_TARGET"),
    ("{url}/?next=https%253A%252F%252Fapp.example.com", "PRODUCTION_TARGET"),
    ("{url},APP.example.com:443", "PRODUCTION_TARGET"),
    ("wss://app.example.com/x", "PRODUCTION_TARGET"),
    ("postgres://u:p@app.example.com:5432/x", "PRODUCTION_TARGET"),
    ("{url}@altro.example.test/", "TARGET_NOT_ALLOWED"),
    ("app.example.com.", "PRODUCTION_TARGET"),
    ("mongodb://u:p@127.0.0.1:1,app.example.com:2/x", "PRODUCTION_TARGET"),
    ("u:p@app.example.com", "PRODUCTION_TARGET"),
    ("{url}/,http://altro.example.test/", "TARGET_NOT_ALLOWED"),
    ("ws://altro.example.test/x", "TARGET_NOT_ALLOWED"),
])
def test_addresses_in_the_command(project_root, server, monkeypatch, argument, code):
    _never(monkeypatch)
    _project(project_root, server.url, ["pytest", "--u=" + argument])
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "fail" and _codes(details) == [code]
    assert server.hits == [] and "u:p" not in details[0].message


@pytest.mark.parametrize("production,command,refused", [
    ("https://app.example.com", ["ssh", "deploy@app.example.com", "ls"], True),
    ("https://app.example.com", ["--map=web:app.example.com"], True),
    ("https://app.example.com", ["--resolve=x:443:app.example.com"], True),
    ("https://app.example.com", ["-L", "8080:app.example.com:443"], True),
    ("https://app.example.com", ["registro/app.example.com/x"], True),
    ("https://app.example.com", ["_app.example.com"], True),
    ("https://app.example.com", ["--h=app\u3002example.com"], True),
    ("https://app.example.com", ["-Dtest=com.example.app.OTest"], False),
    ("https://example.com", ["--user=prova@example.com"], False),
    ("https://example.com", ["--test-email", "prova@example.com"], False),
    ("https://example.com", ["--to=prova@example.com"], True),
    ("https://example.com", ["--user=prova@example.com:22"], True),
    ("http://app", ["tests/app"], False), ("http://app", ["--dir=tests/app"], False),
    ("http://app", ["cartella"], False), ("http://app", ["app"], True),
    ("http://cartella", ["cartella"], False), ("http://cartella", ["cartella:80"], True),
    ("http://app", ["--h=app:80/x"], True), ("http://app", ["redis://app/1"], True),
    ("http://app", ["--u=u@app/x"], True), ("http://app", ["--l=tests/x,app"], True),
    ("http://10.0.0.5", ["--host=0x0a000005"], True), ("http://10.0.0.5", ["167772165"], True),
    ("http://[2001:db8::5]", ["-h", "[2001:db8:0::5]:80"], True),
    ("http://[2001:db8::5]", ["--host=2001:db8::5"], True),
    ("http://localhost:9000", ["--host=localhost:9000"], True),
    ("http://localhost:9000", ["-L", "x:127.0.0.1:9000"], True),
    ("http://localhost:9000", ["-L", "8080:127.0.0.1:9000"], True),
    ("http://localhost:9000", ["--host=127.0.0.1:9001"], False),
    ("http://localhost", ["--retries=0"], False),
    # l'eccezione per le email vale per poche opzioni esatte, mai per chi si collega a un host
    ("https://example.com", ["--user-host", "u@example.com"], True),
    ("https://example.com", ["rsync", "--user", "u@example.com"], True),
    ("https://example.com", ["/usr/bin/ssh.exe", "--user", "u@example.com"], True),
    # nomi non ASCII: caratteri invisibili e forma punycode
    ("https://app.example.com", ["--h=app.exam\u00adple.com"], True),
    ("https://app.example.com", ["--h=app.exam\u200bple.com"], True),
    ("https://app.example.com", ["--h=app.exam\u180bple.com"], True),
    ("https://app.example.com", ["--h=app.exam\U000e0100ple.com"], True),
    ("https://xn--caff-8oa.example", ["--h=caffè.example"], True),
    ("https://xn--strae-oqa.example", ["--h=straße.example"], True),
    ("https://app.example.com", ["-k", "caffè.spec.ts", "tests/più"], False),
])
def test_production_host_in_the_command(project_root, production, command, refused):
    (project_root / "cartella").mkdir()
    project = {"environments": {"dev": "http://localhost:8000", "production": production},
               "dast_allowlist": ["http://localhost:8000"]}
    try:
        e2e._check_command(project, command, "http://localhost:8000", project_root)
        found = False
    except AvtError as exc:
        assert exc.code == "PRODUCTION_TARGET"
        found = True
    assert found is refused


def test_allowed_addresses_in_the_command(project_root, server):
    _project(project_root, server.url,
             [*_suite(GREEN), "--a={url}/x,{url}/y", server.url.replace("http", "ws") + "/z",
              "postgres://u:p@127.0.0.1:5432/prova", "file:///tmp/x", "not-app.example.com.it"])
    assert e2e.run(project_root, "ordini", None)[0] == "pass"


def test_environment_on_the_production_host_with_another_port(project_root, monkeypatch):
    monkeypatch.setattr(e2e, "not_ready", lambda url: None)
    monkeypatch.setattr(tools, "run", lambda argv, *a, **k: tools.ToolRun(
        "x", argv, 0, "", "", False, False, False, 1))
    for argument, status in (("{url}/x", "not_run"), ("{url}/,https://app.example.com", "fail"),
                             ("{url}0/", "fail")):
        _project(project_root, "https://app.example.com:8443", ["prova", argument])
        assert e2e.run(project_root, "ordini", None)[0] == status


# ---------------------------------------------------------------- configurazione

@pytest.mark.parametrize("checks", [None, {}, {"e2e": None}, {"e2e": {}}])
def test_without_configuration(project_root, checks):
    _config(project_root, checks=checks)
    status, _, details = e2e.run(project_root, "ordini", None)
    assert status == "not_run" and _codes(details) == ["NO_CHECKS_CONFIGURED"]


@pytest.mark.parametrize("value", [
    ["pytest"], "pytest", {"ordini": "pytest tests"}, {"ordini": []}, {"ordini": ["pytest", 3]},
    {"ordini": ["pytest", ""]}, {"ordini": ["a\x00b"]}, {"no spazi": ["pytest"]},
    {"ordini": ["a"] * 1001}, {"altra": None}, {"con": ["a"]}, {"x.": ["a"]},
    {"ordini": ["a"], "Ordini": ["a"]}])
def test_invalid_configuration(project_root, value):
    _config(project_root, checks={"e2e": value})
    with pytest.raises(AvtError) as exc:
        e2e.run(project_root, "ordini", None)
    assert exc.value.code == "CONFIG_INVALID" and exc.value.status == "error"


def test_unknown_suite_and_environment(project_root, server):
    _project(project_root, server.url, ["pytest"])
    for suite, env in (("altra", None), ("ordini", "boh")):
        with pytest.raises(AvtError) as exc:
            e2e.run(project_root, suite, env)
        assert exc.value.code == "ARGS_INVALID"


def test_cli(project_root, server, run_script):
    _project(project_root, server.url, _suite(GREEN))
    code, out = run_script(SCRIPT, "--suite", "ordini", "--env", "dev")
    assert code == 0 and out["status"] == "pass" and out["passed"] == 1
    assert run_script(SCRIPT)[1]["details"][0]["code"] == "ARGS_INVALID"
    code, out = run_script(SCRIPT, "--suite", "ordini", env={"AVT_PROJECT_ROOT": None})
    assert code == 2 and out["details"][0]["code"] == "ROOT_MISSING"
    server.code = 503
    code, out = run_script(SCRIPT, "--suite", "ordini")
    assert code == 3 and out["details"][0]["code"] == "ENV_NOT_READY"


def test_staging_that_ends_the_production_name():
    project = {"environments": {"dev": "http://shop.example.com", "production":
                                "https://my-shop.example.com"},
               "dast_allowlist": ["http://shop.example.com"]}
    e2e._check_command(project, ["--h=shop.example.com"], "http://shop.example.com")
    for argument in ("--h=my-shop.example.com", "x@my-shop.example.com", "my-shop.example.com:80"):
        with pytest.raises(AvtError) as exc:
            e2e._check_command(project, [argument], "http://shop.example.com")
        assert exc.value.code == "PRODUCTION_TARGET"


def test_kept_report_has_no_secrets(project_root, server):
    xml = ('<testsuite tests="1" hostname="h"><properties><property name="token" '
           'value="S3gretissima"/></properties><testcase classname="a" '
           'name="REQ-0001 token: scaduto[password=S3gretissima]"><failure message="password=S3gretissima">'
           'password=S3gretissima</failure><system-out>S3gretissima</system-out></testcase>'
           '<system-err>S3gretissima</system-err></testsuite>')
    _project(project_root, server.url, _suite(xml, 1))
    e2e.run(project_root, "ordini", None)
    kept = (project_root / KEPT).read_text(encoding="utf-8")
    assert "S3gret" not in kept
    case = junit.parse(kept, "x").cases[0]
    assert case.name.startswith("REQ-0001 token: scaduto[") and case.outcome == "failed"
