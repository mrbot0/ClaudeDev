"""Rilievi della revisione finale del gruppo 2A: proprieta che attraversano piu moduli."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import avt
from avt import (acceptance, approvals, authz, checks, checks_target, contracttest, dast, e2e, junit,
                 messages, openapi, sast)
from avt.errors import AvtError
from avt.jsonschema_lite import Schemas
from reqfactory import make_requirements, write_requirements

REQS = ".team-memory/progetto/requisiti/requisiti.md"
SECRET = "Sup3rSegreta99"


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_interrupted_walk_is_never_a_pass(project_root, monkeypatch):
    _write(project_root, "s.json", json.dumps({"type": "object", "required": ["id"]}))
    for name in "abc":
        _write(project_root, f"m/{name}.json", '{"id": 1}')
    assert messages.check(project_root, "s.json", "m")[0] == "pass"
    monkeypatch.setattr(messages, "MAX_ENTRIES", 2)
    status, details, _ = messages.check(project_root, "s.json", "m")
    assert status == "not_run" and "WALK_TRUNCATED" in [d.code for d in details]


@pytest.mark.parametrize("name", ["prod", "Prod-EU", "live", "production"])
def test_any_production_name_guards_the_address(name):
    project = {"environments": {name: "https://shop.example.com", "dev": "https://shop.example.com"},
               "dast_allowlist": ["https://shop.example.com"]}
    assert checks_target.target_url(project, name)[0] is None
    assert checks_target.target_url(project, "dev")[0] is None


def test_preproduction_is_a_test_environment():
    project = {"environments": {"pre-prod": "https://pre.example.com"},
               "dast_allowlist": ["https://pre.example.com"]}
    assert checks_target.target_url(project, "pre-prod")[0] == "https://pre.example.com"


def test_undeclared_keys_are_not_shown():
    schema = {"type": "object", "properties": {"id": {"type": "integer"}},
              "additionalProperties": {"type": "integer"}}
    found = Schemas(schema).violations({"mario@azienda.it": "x", "id": "y"}, schema)
    text = contracttest._describe(found)
    assert "mario" not in text and "*" in text and "id" in text


def test_tool_errors_hide_credentials():
    assert SECRET not in sast._tool_error(f"fatal password={SECRET}")[1][0].message


def test_e2e_location_hides_credentials():
    report = junit.parse(f'<testsuite><testcase name="t" file="https://u:{SECRET}@host/a.js">'
                         "<failure/></testcase></testsuite>", "r.xml")
    details = e2e._case_details(report, 1, {})
    assert details[0].code == "TESTS_FAILED" and SECRET not in (details[0].where or "")


def test_versioned_matrix_hides_credentials(project_root):
    write_requirements(project_root, make_requirements())
    _write(project_root, "tests/test_a.py", "def test_x():\n    pass\n")
    _write(project_root, "r.xml", '<testsuite><testcase name="REQ-0012 login password='
           f'{SECRET}"><failure/></testcase></testsuite>')
    _, extra, _ = acceptance.trace(project_root, REQS, "tests", ["r.xml"])
    assert "REQ-0012 login" in extra["matrix_md"] and SECRET not in extra["matrix_md"]


def test_unread_authorization_test_is_not_a_pass(project_root):
    matrix = ("### Matrice ruoli × risorse\n\n| Risorsa | Cliente |\n|---|---|\n"
              "| ordini | negato |\n")
    write_requirements(project_root, make_requirements(bodies={"Utenti e attori": matrix}))
    _write(project_root, "tests/test_a.py",
           "def test_a():\n    # authz: cliente | ordini | negato\n    pass\n")
    assert authz.check(project_root, REQS, "tests")[0] == "pass"
    _write(project_root, "tests/test_b.py",
           "def test_b(:\n    # authz: ospite | ordini | consentito\n    pass\n")
    status, _, details = authz.check(project_root, REQS, "tests")
    assert status == "not_run" and "FILE_SKIPPED" in [d.code for d in details]


# ---------------------------------------------------------------- passaggi tra agenti

def _message(tmp_path):
    path = tmp_path / "m.md"
    path.write_text('---\nquestion: "Procedo con la scansione?"\noptions:\n'
                    '  - {id: ok, label: "Sì", consequences: "Parte"}\n'
                    '  - {id: reject, label: "No", consequences: "Non parte"}\n'
                    "recommendation: ok\n---\nTesto.\n", encoding="utf-8")
    return path


def test_yes_to_an_action_does_not_approve_the_phase(project_root, tmp_path):
    apr = approvals.create(project_root, "requisiti", "action", _message(tmp_path))
    approvals.record(project_root, apr, "ok")
    approvals.require_approved(project_root, apr, kinds=approvals.DECISIONS)
    assert approvals.latest(project_root, "requisiti") is None
    assert not approvals.is_approved(project_root, "requisiti")


def test_action_can_be_refused(project_root, tmp_path):
    apr = approvals.create(project_root, "requisiti", "action", _message(tmp_path))
    with pytest.raises(AvtError, match="attesa"):
        approvals.require_approved(project_root, apr, kinds=approvals.DECISIONS)
    approvals.record(project_root, apr, "reject")
    with pytest.raises(AvtError, match="respinto"):
        approvals.require_approved(project_root, apr, kinds=approvals.DECISIONS)


def test_declared_tool_is_used_for_e2e_suites():
    project = {"checks": {"e2e": {"api": ["pytest", "tests/integration"], "x": ["npm", "test"]}},
               "tools": {"pytest": ["python", "-m", "pytest"]}}
    assert e2e.suites(project) == {"api": ["python", "-m", "pytest", "tests/integration"],
                                   "x": ["npm", "test"]}


def test_missing_yaml_library_is_not_run(tmp_path):
    code = ("import sys, importlib.util as u; real = u.find_spec\n"
            "u.find_spec = lambda n, *a: None if n == 'yaml' else real(n, *a)\n"
            f"sys.path.insert(0, {str(Path(avt.__file__).parents[1])!r})\nimport avt")
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=30)
    out = json.loads(run.stdout)
    assert run.returncode == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "LIBRARY_MISSING"


def test_triage_accepts_the_release_phase(project_root):
    _write(project_root, "r.json", json.dumps({"site": [{"@name": "https://s.example.com", "alerts": [
        {"pluginid": "1", "alert": "X", "name": "X", "riskcode": "3", "confidence": "2",
         "instances": [{"uri": "https://s.example.com/a", "method": "GET"}]}]}]}))
    _, extra, _ = dast.triage(project_root, "r.json", task="rilascio")
    assert extra["findings"][0]["task"] == "rilascio"
    with pytest.raises(AvtError):
        dast.triage(project_root, "r.json", task="altro")


def test_every_skipped_test_file_removes_the_pass(project_root):
    matrix = ("### Matrice ruoli × risorse\n\n| Risorsa | Cliente |\n|---|---|\n"
              "| ordini | negato |\n")
    write_requirements(project_root, make_requirements(bodies={"Utenti e attori": matrix}))
    _write(project_root, "tests/test_a.py",
           "def test_a():\n    # authz: cliente | ordini | negato\n    pass\n")
    (project_root / "tests/test_big.py").write_bytes(b"#" * (6 * 1024 * 1024))
    status, _, details = authz.check(project_root, REQS, "tests")
    assert status == "not_run" and "FILE_SKIPPED" in [d.code for d in details]


def test_unexpected_property_shows_only_plain_names():
    schema = {"type": "object", "properties": {}, "additionalProperties": False}
    found = Schemas(schema).violations({"mario@azienda.it": 1, "tok3n99": 1, "extra": 1}, schema)
    assert [v.path for v in found] == ["*", "*", "extra"]


@pytest.mark.skipif(os.name != "nt", reason="regola di cmd.exe")
def test_every_runner_uses_the_same_environment(tmp_path, monkeypatch):
    monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)
    code = "import os; print(os.environ.get('NoDefaultCurrentDirectoryInExePath')); raise SystemExit({})"
    out = checks.run_tool("x", [sys.executable, "-c", code.format(1)], tmp_path / "f", 30)
    assert out["output"].strip() == "1"
    assert openapi.run_tool([sys.executable, "-c", code.format(0)]).strip() == "1"


def test_check_wants_the_exact_action(project_root, tmp_path, run_script):
    script = "skills/user-checkpoint/scripts/approval.py"
    line = "git push origin 0a1b2c:feat/x"
    path = tmp_path / "m.md"
    path.write_text(f"""---
question: |-
  Pubblico il ramo?
  {line}
options:
  - {{id: approve, label: "Sì", consequences: "Parte"}}
  - {{id: reject, label: "No", consequences: "Non parte"}}
recommendation: approve
---
Testo.
""", encoding="utf-8")

    def git(*args):
        subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", "-c",
                        "commit.gpgsign=false", *args], cwd=project_root, check=True, capture_output=True)

    def check(apr, text=line):
        code, out = run_script(script, "check", "--id", apr, "--line", text)
        return code, out["details"][0]["code"] if out["details"] else None

    apr = approvals.create(project_root, "rilascio", "action", path)
    assert check(apr) == (1, "APPROVAL_PENDING")
    approvals.record(project_root, apr, "approve")
    assert check(apr) == (2, "GIT_FAILED")  # senza repository non si sa da dove viene il sì
    git("init", "-q")
    assert check(apr) == (0, None)
    assert check(apr, line + "-altro") == (1, "APPROVAL_MISMATCH")
    assert check(apr, "git push") == (1, "APPROVAL_MISMATCH")
    assert check(apr, " ") == (2, "ARGS_INVALID")
    phase = approvals.create(project_root, "rilascio", "action", path)
    entry = project_root / f".team-memory/stato/approvazioni/{phase}.md"  # scritta a mano come `approval`
    entry.write_text(entry.read_text("utf-8").replace("kind: action", "kind: approval"), encoding="utf-8")
    approvals.record(project_root, phase, "approve")
    assert check(phase) == (1, "APPROVAL_NOT_FOUND")  # il sì a una fase non autorizza un push


def test_a_committed_entry_is_not_a_yes(project_root, tmp_path, run_script):
    """Un ramo altrui può portare una APR già approvata: vale solo un sì non ancora in un commit."""
    line = "git push: a.b/c/d x 0a1b"
    message = tmp_path / "m.md"
    message.write_text(f"""---
question: "{line}"
options:
  - {{id: approve, label: "Sì", consequences: "Parte"}}
  - {{id: reject, label: "No", consequences: "Non parte"}}
recommendation: approve
---
$Id$
""", encoding="utf-8")

    def git(*args):
        subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", "-c",
                        "commit.gpgsign=false", "-c", "core.autocrlf=false", *args], cwd=project_root,
                       check=True, capture_output=True)

    def check():
        code, out = run_script("skills/user-checkpoint/scripts/approval.py", "check", "--id", apr,
                               "--line", line)
        return code, out["details"][0]["code"] if out["details"] else None

    refused = (1, "APPROVAL_COMMITTED")
    git("init", "-q")
    apr = approvals.create(project_root, "rilascio", "action", message)
    path = project_root / f".team-memory/stato/approvazioni/{apr}.md"
    approvals.record(project_root, apr, "approve")
    assert check() == (0, None)
    git("commit", "-q", "--allow-empty", "-m", "chore: inizio")
    assert check() == (0, None)  # c'è un commit, ma senza la voce
    git("add", "-f", "-A")
    assert check() == refused  # un merge non concluso porta le voci altrui nell'indice
    git("commit", "-q", "-m", "chore: risposta")
    assert check() == refused
    path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert check() == refused  # fini riga diverse, stesso sì
    path.write_text(path.read_text(encoding="utf-8").replace("$Id$", "$Id: 1 $"), encoding="utf-8")
    assert check() == refused  # attributo `ident`: il testo cambia, la risposta no
    git("rm", "-q", "--cached", str(path))
    assert check() == refused
    git("commit", "-q", "-m", "chore: via la voce")
    path.write_text(path.read_text(encoding="utf-8").replace("answer: approve", "answer: null"),
                    encoding="utf-8")
    git("add", "-f", "-A")
    git("commit", "-q", "-m", "chore: domanda senza risposta")
    approvals.record(project_root, apr, "approve")
    assert check() == refused  # anche la sola domanda: il contenuto non conta
    git("rm", "-q", "--cached", str(path))
    if os.name == "nt":
        other = path.with_name(apr.lower() + ".md")
        git("commit", "-q", "-m", "chore: via")
        assert check() == (0, None)
        path.rename(other)
        git("-c", "core.ignorecase=false", "add", "-f", str(other))
        git("commit", "-q", "-m", "chore: minuscolo")
        assert check() == refused


@pytest.mark.parametrize("folder", [".team-memory/stato/approvazioni", ".team-memory"])
@pytest.mark.parametrize("bare", [True, False])
def test_embedded_repository_does_not_answer_for_the_project(project_root, tmp_path, run_script, folder,
                                                             bare):
    """Un ramo ostile può portare un repository dentro la memoria: la voce già approvata, che lì non
    c'è, sembrerebbe un sì appena dato."""
    message = tmp_path / "m.md"
    message.write_text("""---
question: "riga"
options:
  - {id: approve, label: "Sì", consequences: "Parte"}
  - {id: reject, label: "No", consequences: "Non parte"}
recommendation: approve
---
Testo.
""", encoding="utf-8")

    def git(*args):
        subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", "-c",
                        "commit.gpgsign=false", *args], cwd=project_root, check=True, capture_output=True)

    git("init", "-q")
    apr = approvals.create(project_root, "rilascio", "action", message)
    approvals.record(project_root, apr, "approve")
    git("add", "-f", "-A")
    git("commit", "-q", "-m", "chore: voce altrui")
    git("init", "-q", *(["--bare"] if bare else []), folder)
    code, out = run_script("skills/user-checkpoint/scripts/approval.py", "check", "--id", apr,
                           "--line", "riga")
    assert (code, out["details"][0]["code"]) == (2, "GIT_FAILED"), out


@pytest.mark.skipif(os.name != "nt", reason="nomi brevi 8.3 di Windows")
@pytest.mark.parametrize("depth", [1, 3])
def test_short_name_in_a_commit_is_the_same_entry(project_root, tmp_path, depth):
    """`TEAM-M~1/...` per git è un altro percorso, ma sul disco è la stessa voce."""
    import ctypes
    message = tmp_path / "m.md"
    message.write_text("""---
question: "riga"
options:
  - {id: approve, label: "Sì", consequences: "Parte"}
  - {id: reject, label: "No", consequences: "Non parte"}
recommendation: approve
---
Testo.
""", encoding="utf-8")

    def git(*args):
        return subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@example.invalid", "-c",
                               "commit.gpgsign=false", *args], cwd=project_root, check=True,
                              capture_output=True, text=True).stdout

    apr = approvals.create(project_root, "rilascio", "action", message)
    approvals.record(project_root, apr, "approve")
    parts = [".team-memory", "stato", "approvazioni"]
    buffer = ctypes.create_unicode_buffer(1000)
    folder = project_root.joinpath(*parts[:depth])
    ctypes.windll.kernel32.GetShortPathNameW(str(folder), buffer, 1000)
    parts[depth - 1] = Path(buffer.value).name
    if "~" not in parts[depth - 1]:
        pytest.skip("nomi brevi non attivi su questo volume")
    git("init", "-q")
    assert approvals.missing_lines(project_root, apr, ["riga"]) == []
    blob = git("hash-object", "-w", f".team-memory/stato/approvazioni/{apr}.md").strip()
    git("update-index", "--add", "--cacheinfo", f"100644,{blob},{'/'.join(parts)}/{apr}.md")

    def refused():
        with pytest.raises(AvtError) as exc:
            approvals.missing_lines(project_root, apr, ["riga"])
        assert approvals.missing_lines(project_root, apr, ["riga"], lasting=True) == []  # un'accettazione
        return exc.value.code == "APPROVAL_COMMITTED"

    assert refused()  # nell'indice
    git("commit", "-q", "-m", "chore: alias")
    git("rm", "-q", "--cached", "-r", ".")
    assert refused()  # solo in HEAD
