"""proto-smoke.py e feedback.py: prototipo statico servito in locale, etichetta, commenti."""
import http.server
import json
import re
import socket
import threading
import time
from pathlib import Path

import pytest

import reqfactory as rf
from avt import prototype

SMOKE = "skills/prototyping/scripts/proto-smoke.py"
FEEDBACK = "skills/prototyping/scripts/feedback.py"
SKILL = Path(__file__).resolve().parent.parent / "skills/prototyping/SKILL.md"
LABEL = prototype.LABEL
PAGE = "<!doctype html><title>x</title><body>" + LABEL + "{}</body>"


@pytest.fixture
def smoke(project_root, run_script):
    def _smoke(files, *args, path="prototipi/ordini"):
        for name, text in files.items():
            target = project_root / path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        code, out = run_script(SMOKE, "--path", path, *args)
        assert code == {"pass": 0, "fail": 1, "error": 2, "not_run": 3}[out["status"]]
        return out["status"], {d["code"] for d in out["details"]}, out
    return _smoke


def test_static_prototype(smoke):
    status, codes, out = smoke({
        "index.html": PAGE.format('<script src="js/a.js?v=1"></script><img src="data:,x">'
                                  '<script src="https://cdn.example/x.js"></script>'),
        "js/a.js": "1", "due pagine/index.html": PAGE.format('<link rel="stylesheet" href="/s.css">'),
        "s.css": ""})
    assert (status, codes) == ("pass", set()), out
    assert out["pages"] == ["due pagine/index.html", "index.html"] and out["mode"] == "static"


def test_skill_gives_the_exact_label():
    block = re.search(r"^```html\n(.*?)^```$", SKILL.read_text(encoding="utf-8"), re.S | re.M)[1]
    assert LABEL in block and prototype._Page(block).label


@pytest.mark.parametrize("page", [
    "<body>\n  <!-- nota -->\n  {}", "<BODY class='x' data-a=\"a\">{}", "<!--><body>{}", "<body>{}<body>x",
    "<!-- <body> --><script>var s = '<!-- <body>'</script><title><body></title><body>{}"])
def test_label_is_the_first_thing_in_body(smoke, page):
    status, codes, out = smoke({"index.html": page.replace("{}", LABEL)})
    assert (status, codes) == ("pass", set()), out


@pytest.mark.parametrize("page", [
    "<body></body>", "{}", "<body><p>x</p>{}", "<body>x{}", "<body><!-- {} -->",
    "<body><script>'{}'</script>", "<!-- <body>{} --><body>x", "<script>'<body>{}'</script><body>x",
    '<body><p title="{}">', "<body><p>PROTOTIPO</p>", '<body data-x=">{}">x', "<body><div hidden>{}</div>"])
def test_label_missing(smoke, page):
    status, codes, out = smoke({"index.html": page.replace("{}", LABEL)})
    assert status == "fail" and codes == {"LABEL_MISSING"}
    assert LABEL in out["details"][0]["message"]


@pytest.mark.parametrize("old,new", [
    ("PROTOTIPO:", "Prototipo:"), ("<div ", "<div hidden "), ("#111827", "#fde047"),
    ('role="note" ', ""), ("position:", "display:none;position:"), (" finti", "  finti")])
def test_label_changed_by_a_letter(smoke, old, new):
    assert old in LABEL
    status, codes, _ = smoke({"index.html": "<body>" + LABEL.replace(old, new)})
    assert status == "fail" and codes == {"LABEL_MISSING"}


def test_only_so_many_pages_and_files(smoke):
    many = "".join(f'<img src="{i}.png">' for i in range(501))
    files = {"index.html": PAGE.format(many), **{f"{i}.png": "" for i in range(501)}}
    status, codes, _ = smoke(files)
    assert status == "not_run" and codes == {"PAGE_NOT_CHECKED", "PROTOTYPE_TOO_LARGE"}
    pages = {f"{i:03d}.html": PAGE for i in range(101)}
    status, _, out = smoke({"index.html": PAGE, **pages}, path="prototipi/altro")
    assert status == "not_run" and len(out["pages"]) == 100


def test_label_in_every_page(smoke):
    status, codes, out = smoke({"index.html": PAGE, "b.html": "<p>ciao</p>"})
    assert status == "fail" and codes == {"LABEL_MISSING"}
    assert [d["where"] for d in out["details"]] == ["prototipi/ordini/b.html"]


def test_no_start_page(smoke):
    assert smoke({"altro.html": PAGE})[1] == {"START_FAILED"}


def test_missing_resource(smoke):
    status, codes, out = smoke({"index.html": PAGE.format('<script src="app.js"></script>')})
    assert status == "fail" and codes == {"NOT_RESPONDING"} and "app.js" in str(out["details"])


def test_base_is_followed(smoke):
    page = "<head><base href='assets/'><base href='altro/'></head>" + PAGE.format("<img src=a.png>")
    assert smoke({"index.html": page, "assets/a.png": ""})[0] == "pass"
    status, codes, out = smoke({"index.html": page.replace("a.png", "b.png")})
    assert status == "fail" and codes == {"NOT_RESPONDING"} and "assets/b.png" in str(out)


def test_node_modules_is_declared(smoke):
    status, codes, out = smoke({
        "index.html": PAGE.format('<script src="node_modules/vue/vue.js"></script>'),
        "node_modules/vue/vue.js": "1"})
    assert status == "not_run" and codes == {"PAGE_NOT_CHECKED"}
    assert "node_modules/vue/vue.js" in out["details"][0]["message"]


def test_attribute_with_an_angle_bracket_is_not_a_tag(smoke):
    page = PAGE.format("""<p title="a > <img src='manca.png'>">x</p>""")
    assert smoke({"index.html": page})[0] == "pass"


def test_page_read_only_in_part(smoke):
    status, codes, _ = smoke({"index.html": PAGE.format("x" * (1024 * 1024))})
    assert status == "not_run" and codes == {"PAGE_NOT_CHECKED"}


def test_large_resource_leaves_no_noise(smoke, capfd):
    status = smoke({"index.html": PAGE.format('<img src="g.png">'), "g.png": "x" * 15_000_000})[0]
    assert status == "pass"


def test_server_listens_only_on_this_machine(tmp_path, monkeypatch, capfd):
    (tmp_path / "a.bin").write_bytes(b"x" * 15_000_000)
    made = []
    original = http.server.ThreadingHTTPServer

    class Spy(original):
        def __init__(self, *args):
            super().__init__(*args)
            made.append(self)

    monkeypatch.setattr(prototype.http.server, "ThreadingHTTPServer", Spy)
    with prototype._serve({"a.bin": tmp_path / "a.bin"}) as origin:
        assert made[0].socket.getsockname()[0] == "127.0.0.1"
        assert origin == f"http://127.0.0.1:{made[0].server_port}/"
        prototype._get(origin + "a.bin", body=False)
        try:
            raise ConnectionResetError
        except ConnectionResetError:  # come quando chi prova un file chiude senza leggerlo
            made[0].handle_error(None, ("127.0.0.1", 1))
        for path in ("../b", "%2e%2e/b", "b", "C:/Windows/win.ini") * 5:
            with pytest.raises(prototype.httpget.RequestFailed, match="404"):
                prototype._get(origin + path, body=False)
    assert made[0].socket.fileno() == -1  # chiuso alla fine
    assert capfd.readouterr().err == ""


def test_too_many_files_is_a_warning(smoke):
    files = {"index.html": PAGE, **{f"{i}.js": "" for i in range(15)}}
    status, codes, _ = smoke(files)
    assert status == "pass" and codes == {"PROTOTYPE_TOO_LARGE"}


@pytest.mark.parametrize("path", ["src", "prototipi", ".", "prototipi/../src"])
def test_only_under_prototipi(smoke, path):
    status, codes, _ = smoke({"index.html": PAGE}, path=path)
    assert status == "error" and codes == {"ARGS_INVALID"}


def test_folder_errors(project_root, run_script, tmp_path):
    assert run_script(SMOKE, "--path", "prototipi/x")[1]["details"][0]["code"] == "PATH_NOT_FOUND"
    code, out = run_script(SMOKE, "--path", str(tmp_path))
    assert code == 1 and out["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"


def test_link_is_not_served(smoke, project_root, tmp_path):
    (project_root / "prototipi/ordini").mkdir(parents=True)
    (tmp_path / "segreto.html").write_text("segreto", encoding="utf-8")
    try:
        (project_root / "prototipi/ordini/b.html").symlink_to(tmp_path / "segreto.html")
    except OSError:
        pytest.skip("collegamenti non permessi")
    status, codes, out = smoke({"index.html": PAGE})
    assert status == "not_run" and codes == {"FILE_SKIPPED"} and out["pages"] == ["index.html"]


def test_junction_is_not_served(smoke, project_root, tmp_path):
    _winapi = pytest.importorskip("_winapi")
    (tmp_path / "fuori").mkdir()
    (tmp_path / "fuori/b.html").write_text("segreto", encoding="utf-8")
    (project_root / "prototipi/ordini").mkdir(parents=True)
    _winapi.CreateJunction(str(tmp_path / "fuori"), str(project_root / "prototipi/ordini/sub"))
    status, codes, out = smoke({"index.html": PAGE.format('<img src="sub/b.html">')})
    assert status == "fail" and codes == {"FILE_SKIPPED", "NOT_RESPONDING"}
    assert out["pages"] == ["index.html"]


@pytest.mark.parametrize("url", ["https://example.com/", "http://10.0.0.1/", "http://127.0.0.2/",
                                 "http://localhost.example.com/", "http://localhost@example.com/",
                                 "file:///etc/passwd", "http://0.0.0.0/", "x"])
def test_external_url_refused(smoke, url):
    status, codes, _ = smoke({"index.html": PAGE}, "--url", url)
    assert status == "fail" and codes == {"TARGET_NOT_ALLOWED"}


@pytest.fixture
def server():
    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            extra = {"/js": '<script src="/rotto"></script>',
                     "/altrove": '<img src="http://example.invalid/x.png"><img src="/ok">'}
            body = (PAGE.format(extra.get(self.path, "")).encode()
                    if self.path in ("/ok", "/", *extra) else b"<body><p>niente</p>")
            self.send_response({"/via": 302, "/rotto": 500}.get(self.path, 200))
            if self.path == "/via":
                self.send_header("Location", "https://example.com/")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    instance = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=instance.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{instance.server_port}"
    instance.shutdown()
    instance.server_close()


@pytest.mark.parametrize("path,expected", [
    ("/ok", ("pass", set())), ("/senza", ("fail", {"LABEL_MISSING"})),
    ("/js", ("fail", {"NOT_RESPONDING"})), ("/altrove", ("pass", set())),
    ("/via", ("fail", {"NOT_RESPONDING"})), ("/rotto", ("fail", {"NOT_RESPONDING"}))])
def test_running_prototype(smoke, server, path, expected):
    assert smoke({"package.json": "{}"}, "--url", server + path)[:2] == expected


def test_running_prototype_of_an_empty_folder(smoke, server, project_root):
    (project_root / "prototipi/ordini").mkdir(parents=True)
    status, codes, _ = smoke({}, "--url", server + "/ok")
    assert status == "not_run" and codes == {"NO_FILES"}


@pytest.mark.parametrize("url,expected", [
    ("http://[::1]/", ("::1", 80)), ("https://[::1]/", ("::1", 443)), ("http://localhost/", ("localhost", 80)),
    ("http://[::1]:8080/", ("::1", 8080))])
def test_default_port(monkeypatch, url, expected):
    asked = []

    def connect(address, *args, **kw):
        asked.append(address)
        raise ConnectionRefusedError

    monkeypatch.setattr(socket, "create_connection", connect)
    with pytest.raises(prototype.httpget.RequestFailed):
        prototype.httpget.get(url)
    assert asked == [expected]


def test_redirect_is_named(smoke, server):
    out = smoke({"a.js": ""}, "--url", server + "/via")[2]
    assert "reindirizza" in out["details"][0]["message"]


def test_nothing_listening(smoke, server):
    port = int(server.rpartition(":")[2])
    # una porta appena liberata: nessuno risponde
    probe = http.server.HTTPServer(("127.0.0.1", 0), http.server.BaseHTTPRequestHandler)
    free = probe.server_port
    probe.server_close()
    assert free != port
    status, codes, _ = smoke({"a.js": ""}, "--url", f"http://localhost:{free}/")
    assert status == "fail" and codes == {"NOT_RESPONDING"}


@pytest.mark.parametrize("noise", ["<!--", "<a ", "<", "</", "<script>", "<div>", '<p x="', "<!",
                                   "<div></p>", "&", "<script></style", "a='\"", "<a b= ", "x ", "<a x ", "<a b='", "<!-->", "<body>", "<body x='>'"])
def test_linear(noise):
    text = (noise * 1_000_000)[:1_000_000]
    start = time.monotonic()
    prototype._Page(text + ">")
    prototype._Page("<a " + text)
    assert time.monotonic() - start < 5


# ---------------------------------------------------------------- feedback.py

def add(run_script, req, text):
    code, out = run_script(FEEDBACK, "add", "--req", req, "--text", text)
    return code, out["details"][0]["code"] if out["details"] else None


def test_feedback(project_root, run_script):
    assert add(run_script, "REQ-0012", "x") == (1, "REQUIREMENTS_NOT_FOUND")
    rf.write_requirements(project_root, rf.make_requirements(
        reqs=(rf.EXAMPLE_REQ, rf.EXAMPLE_REQ.replace("0012", "0013").replace("approvato", "rimosso"))))
    code, out = run_script(FEEDBACK, "list")
    assert code == 0 and out["feedback"] == [] and out["total"] == 0
    assert add(run_script, "REQ-0012", "manca \"annulla\"\nè lento") == (0, None)
    assert add(run_script, "NFR-0004", "password=segretissima") == (0, None)
    for wrong in ("REQ-0099", "REQ-12", "REQ-0013", "req-0012"):
        assert add(run_script, wrong, "x") == (1, "REQ_NOT_FOUND")
    assert add(run_script, "REQ-0012", "  ") == (2, "ARGS_INVALID")
    assert add(run_script, "REQ-0012", "x" * 2001) == (2, "ARGS_INVALID")
    out = run_script(FEEDBACK, "list")[1]
    assert [e["req"] for e in out["feedback"]] == ["REQ-0012", "NFR-0004"]
    assert out["feedback"][0]["text"] == "manca \"annulla\"\nè lento"
    assert "segretissima" not in json.dumps(out)
    assert out["feedback"][0]["created"].startswith("2026-10-17T10:00")
    assert run_script(FEEDBACK, "list", "--req", "NFR-0004")[1]["total"] == 1
    assert run_script(FEEDBACK, "list", "--req", "REQ-0013")[1]["status"] == "pass"  # rimosso, ma esiste
    code, out = run_script(FEEDBACK, "list", "--req", "REQ-0099")
    assert code == 1 and out["details"][0]["code"] == "REQ_NOT_FOUND"
    (project_root / prototype.REQUIREMENTS).unlink()
    assert run_script(FEEDBACK, "list", "--req", "REQ-0099")[1]["status"] == "pass"
    for wrong in ("REQ-12", "req-0012", "", "REQ-0012 "):
        code, out = run_script(FEEDBACK, "list", "--req", wrong)
        assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_corrupt_feedback_is_kept(project_root, run_script):
    rf.write_requirements(project_root, rf.make_requirements())
    add(run_script, "REQ-0012", "uno")
    path = project_root / ".team-memory/progetto/ux/feedback.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "{rotto\n", encoding="utf-8")
    before = path.read_bytes()
    assert run_script(FEEDBACK, "list")[1]["details"][0]["code"] == "STATE_CORRUPT"
    assert add(run_script, "REQ-0012", "due") == (2, "STATE_CORRUPT")
    assert path.read_bytes() == before


def test_only_the_latest_comments_are_listed(project_root):
    path = project_root / prototype.FEEDBACK
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"req": "REQ-0012", "text": str(i), "created": "x"}) + "\n"
                            for i in range(1001)), encoding="utf-8")
    out = prototype.list_feedback(project_root, None)
    assert out["total"] == 1001 and len(out["feedback"]) == 1000 and out["feedback"][-1]["text"] == "1000"
