"""`cicd-lint.py`: adattatore di actionlint, hadolint, tflint e checkov (N6), con strumenti finti."""
import json
import os
import sys
from pathlib import Path

import pytest
import yaml

from avt import cicd, tools
from avt.errors import AvtError

SCRIPT = "skills/review-cicd/scripts/cicd-lint.py"
WF, DOCKER, TF, K8S = ".github/workflows/ci.yml", "app/Dockerfile", "infra/main.tf", "k8s/web.yaml"
TEXTS = {WF: "on: push\njobs: {}\n", DOCKER: "FROM a:1\n", TF: 'resource "a" "b" {}\n',
         K8S: "apiVersion: v1\nkind: Pod\n"}


def _write(root, rel, text=None):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(TEXTS[rel] if text is None else text, encoding="utf-8")
    return rel


def _checkov(failed=(), passed=(), skipped=(), errors=(), kind="kubernetes"):
    def item(entry):
        path, check, line = entry
        return {"check_id": check, "check_name": "nome", "file_path": path,
                "file_line_range": [line, line + 3], "severity": None}
    return json.dumps({"check_type": kind, "results": {
        "failed_checks": [item(e) for e in failed], "passed_checks": [item(e) for e in passed],
        "skipped_checks": [item(e) for e in skipped], "parsing_errors": list(errors)},
        "summary": {"failed": len(failed), "parsing_errors": len(errors)}})


CLEAN = {"actionlint": "[]", "hadolint": "[]", "tflint": '{"issues": [], "errors": []}',
         "checkov": _checkov(passed=[("/d0/web.yaml", "CKV_K8S_1", 1)])}


class Fake:
    """Sostituto di `tools.run`: guarda la cartella di lavoro mentre esiste."""

    def __init__(self, monkeypatch, **specs):
        self.specs = {name: {"stdout": out} for name, out in CLEAN.items()}
        self.specs.update(specs)
        self.calls = []
        monkeypatch.setattr(tools, "run", self)

    def __call__(self, argv, cwd, timeout_s, env=None):
        name = Path(argv[0]).stem
        cwd = Path(cwd)
        self.calls.append({"name": name, "argv": argv, "cwd": cwd, "env": env or {}, "files": {
            p.relative_to(cwd).as_posix(): p.read_text(encoding="utf-8")
            for p in cwd.rglob("*") if p.is_file()}})
        spec = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False, "truncated": False,
                "missing": False, **self.specs[name]}
        if name == "checkov" and spec["stdout"] == CLEAN[name]:  # un checkov sano cita ogni file
            spec["stdout"] = _checkov(passed=[("/" + rel, "CKV_1", 1) for rel in self.calls[-1]["files"]])
        return tools.ToolRun(name=name, argv=argv, duration_ms=0, **spec)

    def names(self):
        return [c["name"] for c in self.calls]


def _codes(details):
    return [d.code for d in details]


# ---------------------------------------------------------------- scelta dello strumento

@pytest.mark.parametrize("path,text,kind", [
    (WF, "", "workflow"), ("a/.github/workflows/x.yaml", "", None), (".github/workflows/a/b.yml", "", None),
    ("Dockerfile", "", "dockerfile"), ("x/Containerfile", "", "dockerfile"),
    ("Dockerfile.prod", "", "dockerfile"), ("web.dockerfile", "", "dockerfile"),
    ("Dockerfile.dockerignore", "", None), (TF, "", "terraform"), ("x.tf.json", "{}", None),
    ("x.tfvars", "", None), (K8S, TEXTS[K8S], "kubernetes"),
    ("k8s/a.yaml", "---\n# x\nkind: Pod\napiVersion: v1\n", "kubernetes"),
    ("k8s/a.yaml", "x: 1\n", None), ("chart/templates/a.yaml", "apiVersion: v1\nkind: {{ .K }}\n", None),
    (".gitlab-ci.yml", "a: 1\n", None), ("azure-pipelines.yml", "a: 1\n", None),
    (".nascosto.tf", "", None), (".github/actions/x/action.yml", "name: x\n", None),
])
def test_kind(path, text, kind):
    assert cicd.kind_of(path, text) == kind


def test_each_file_goes_to_its_tool(project_root, monkeypatch):
    fake = Fake(monkeypatch)
    for rel in TEXTS:
        _write(project_root, rel)
    status, details, extra = cicd.check(project_root, list(TEXTS))
    assert status == "pass", details
    assert fake.names() == ["actionlint", "hadolint", "tflint", "checkov", "checkov"]
    assert extra["files"] == 4 and extra["unchecked"] == []
    for call in fake.calls:
        assert not call["cwd"].is_relative_to(project_root) and not call["cwd"].exists()


def test_unsupported_file_is_declared(project_root, monkeypatch):
    Fake(monkeypatch)
    _write(project_root, ".gitlab-ci.yml", "a: 1\n")
    _write(project_root, WF)
    status, details, extra = cicd.check(project_root, [".gitlab-ci.yml", WF])
    assert status == "not_run" and _codes(details) == ["FILE_UNSUPPORTED"]
    assert extra["unchecked"] == [".gitlab-ci.yml"]


def test_no_files(project_root):
    assert _codes(cicd.check(project_root, [])[1]) == ["NO_FILES"]


# ---------------------------------------------------------------- isolamento

def test_project_configuration_is_not_used(project_root, monkeypatch):
    fake = Fake(monkeypatch)
    for rel in TEXTS:
        _write(project_root, rel)
    for rel in (".github/actionlint.yaml", "app/.hadolint.yaml", "infra/.tflint.hcl",
                "infra/.checkov.yaml", "k8s/.checkov.yaml", ".shellcheckrc"):
        _write(project_root, rel, "ostile")
    for name in ("HADOLINT_IGNORE", "TFLINT_CONFIG_FILE", "CKV_SKIP_CHECK", "CHECKOV_X", "BC_API_KEY",
                 "PRISMA_API_URL", "TF_VAR_x", "LOG_LEVEL"):
        monkeypatch.setenv(name, "ostile")
    cicd.check(project_root, list(TEXTS))
    for call in fake.calls:
        assert "ostile" not in "".join(call["files"].values())
        merged = {**os.environ, **call["env"]}
        assert "ostile" not in [v for v in merged.values() if v is not None]
        assert call["env"]["HTTPS_PROXY"] == "http://127.0.0.1:9"  # nessuna rete
        assert not any("://" in a for a in call["argv"])
    by_name = {c["name"]: c for c in fake.calls}
    argv = by_name["actionlint"]["argv"]
    assert "-shellcheck=" in argv and "-pyflakes=" in argv and "-config-file" in argv
    assert "--disable-ignore-pragma" in by_name["hadolint"]["argv"]
    assert "--config" in by_name["hadolint"]["argv"]
    assert "--call-module-type=none" in by_name["tflint"]["argv"]
    assert Path(by_name["tflint"]["env"]["TFLINT_PLUGIN_DIR"]).name == "plugins"
    assert "--skip-download" in by_name["checkov"]["argv"]
    assert by_name["checkov"]["env"]["HOME"] == by_name["checkov"]["env"]["USERPROFILE"]


def test_code_cannot_silence_the_tools(project_root, monkeypatch):
    fake = Fake(monkeypatch)
    _write(project_root, TF, "# checkov:skip=CKV_1:x\n# tflint-ignore: a\n#bridgecrew:skip=CKV_2\n")
    _write(project_root, K8S, "apiVersion: v1\nkind: Pod\nmetadata:\n  annotations:\n"
                              "    checkov.io/skip1: CKV_K8S_1=x\n")
    cicd.check(project_root, [TF, K8S])
    seen = "".join("".join(c["files"].values()) for c in fake.calls)
    for word in ("checkov:skip", "bridgecrew:skip", "tflint-ignore", "checkov.io/skip"):
        assert word not in seen
    assert seen.count("\n") and "CKV_1" in seen


def test_skipped_check_is_a_finding(project_root, monkeypatch):
    out = _checkov(skipped=[("/d0/web.yaml", "CKV_K8S_9", 2)])
    Fake(monkeypatch, checkov={"stdout": out})
    _write(project_root, K8S)
    status, details, _ = cicd.check(project_root, [K8S])
    assert status == "fail" and "disattivato" in details[0].message


def test_terraform_sees_its_folder_but_reports_the_asked_file(project_root, monkeypatch):
    issue = [{"rule": {"name": "r", "severity": "warning"}, "message": "m",
              "range": {"filename": name, "start": {"line": 1}}} for name in ("main.tf", "altro.tf")]
    fake = Fake(monkeypatch, tflint={"returncode": 2,
                                     "stdout": json.dumps({"issues": issue, "errors": []})})
    _write(project_root, TF)
    _write(project_root, "infra/altro.tf", "variable x {}\n")
    status, details, extra = cicd.check(project_root, [TF])
    assert set(fake.calls[0]["files"]) == {"main.tf", "altro.tf"}
    assert status == "fail" and [d.where for d in details] == ["infra/main.tf:1"]
    assert extra["other_files_findings"] == 1


# ---------------------------------------------------------------- risultati

def test_results(project_root, monkeypatch):
    Fake(monkeypatch,
         actionlint={"returncode": 1, "stdout": json.dumps([
             {"message": "m1 password=segretissima1", "filepath": "d0/ci.yml", "line": 3,
              "column": 1, "kind": "expression"}])},
         hadolint={"returncode": 1, "stdout": json.dumps([
             {"line": 1, "code": "DL3006", "message": "m2", "column": 1, "file": "d0\\Dockerfile",
              "level": "error"},
             {"line": 2, "code": "DL3059", "message": "m3", "column": 1, "file": "d0/Dockerfile",
              "level": "info"}])},
         checkov={"returncode": 1, "stdout": _checkov(failed=[("/d0/web.yaml", "CKV_K8S_1", 4)])})
    for rel in (WF, DOCKER, K8S):
        _write(project_root, rel)
    status, details, extra = cicd.check(project_root, [WF, DOCKER, K8S])
    assert status == "fail" and _codes(details) == ["CHECK_FAILED"] * 4
    assert [(f["tool"], f["rule"], f["file"], f["line"], f["severity"]) for f in extra["findings"]] == [
        ("actionlint", "expression", WF, 3, "important"), ("hadolint", "DL3006", DOCKER, 1, "important"),
        ("hadolint", "DL3059", DOCKER, 2, "minor"), ("checkov", "CKV_K8S_1", K8S, 4, "important")]
    assert "segretissima1" not in json.dumps([d.message for d in details])


FAULTS = [({"returncode": None, "timed_out": True}, "TOOL_TIMEOUT"),
          ({"returncode": None, "stderr": "Avvio non riuscito"}, "TOOL_ERROR"),
          ({"stdout": ""}, "TOOL_ERROR"), ({"stdout": "non json"}, "TOOL_ERROR"),
          ({"stdout": "null"}, "TOOL_ERROR"), ({"stdout": '"x"'}, "TOOL_ERROR"),
          ({"stdout": "[" * 100_000}, "TOOL_ERROR"), ({"stdout": "[1]"}, "TOOL_ERROR"),
          ({"returncode": 3}, "TOOL_ERROR"), ({"returncode": 1}, "TOOL_ERROR"),
          ({"truncated": True}, "TOOL_ERROR")]


@pytest.mark.parametrize("tool,rel", [("actionlint", WF), ("hadolint", DOCKER), ("tflint", TF),
                                      ("checkov", K8S)])
@pytest.mark.parametrize("spec,code", FAULTS)
def test_faults_are_never_a_success(project_root, monkeypatch, tool, rel, spec, code):
    Fake(monkeypatch, **{tool: {"stdout": CLEAN[tool], **spec}})
    _write(project_root, rel)
    status, details, extra = cicd.check(project_root, [rel])
    assert status == "error" and code in _codes(details) and extra["unchecked"] == [rel]


@pytest.mark.parametrize("tool,rel", [("actionlint", WF), ("hadolint", DOCKER), ("tflint", TF),
                                      ("checkov", TF)])
def test_missing_tool(project_root, monkeypatch, tool, rel):
    Fake(monkeypatch, **{tool: {"missing": True, "returncode": None}})
    _write(project_root, rel)
    status, details, extra = cicd.check(project_root, [rel])
    assert status == "not_run" and _codes(details) == ["TOOL_NOT_INSTALLED"]
    assert extra["unchecked"] == [rel] and extra["tools"][tool] == "not_run"


@pytest.mark.parametrize("tool,rel,out", [
    ("tflint", TF, '{"issues": [], "errors": [{"message": "x", "severity": "error"}]}'),
    ("tflint", TF, '{"issues": []}'), ("checkov", K8S, _checkov(errors=["/d0/web.yaml"])),
    ("checkov", K8S, '{"passed": 0, "failed": 0, "parsing_errors": 1, "resource_count": 0}'),
    ("checkov", K8S, "{}")])
def test_partial_analysis_is_an_error(project_root, monkeypatch, tool, rel, out):
    Fake(monkeypatch, **{tool: {"stdout": out}})
    _write(project_root, rel)
    assert cicd.check(project_root, [rel])[0] == "error"


def test_manifest_never_examined_is_not_a_success(project_root, monkeypatch):
    empty = '{"passed": 0, "failed": 0, "skipped": 0, "parsing_errors": 0, "resource_count": 0}'
    Fake(monkeypatch, checkov={"stdout": empty})
    _write(project_root, K8S)
    _write(project_root, TF)
    status, details, extra = cicd.check(project_root, [K8S])
    assert status == "not_run" and extra["unchecked"] == [K8S]
    status, details, extra = cicd.check(project_root, [TF])
    assert status == "not_run" and extra["unchecked"] == [TF] and _codes(details) == ["FILE_SKIPPED"]
    for text in ('variable "a" {}\n', '# resource "a" "b" {}\n', "resource_id = 1\nresource = 2\n"):
        _write(project_root, TF, text)
        assert cicd.check(project_root, [TF])[0] == "pass"  # nessuna risorsa: riepilogo a zero normale
    for text in ('  resource "a" "b" {}\n', "resource a b {}\n", '/* x */ resource"a""b"{}\n'):
        _write(project_root, TF, text)
        assert cicd.check(project_root, [TF])[0] == "not_run", text


def test_each_terraform_file_must_be_examined(project_root, monkeypatch):
    Fake(monkeypatch, checkov={"stdout": _checkov(passed=[("/d0/main.tf", "CKV_1", 1)], kind="terraform")})
    _write(project_root, "infra/main.tf", TEXTS[TF])
    _write(project_root, "infra/b.tf", TEXTS[TF])
    status, _, extra = cicd.check(project_root, ["infra/main.tf", "infra/b.tf"])
    assert status == "not_run" and extra["unchecked"] == ["infra/b.tf"]
    assert cicd.check(project_root, ["infra/main.tf"])[0] == "pass"  # b.tf è solo contesto


@pytest.mark.skipif(os.name != "nt", reason="nomi senza distinzione di maiuscole")
def test_other_case_is_the_same_file(project_root, monkeypatch):
    Fake(monkeypatch)
    _write(project_root, "infra/main.tf", 'variable "a" {}\n')
    status, _, extra = cicd.check(project_root, ["INFRA/Main.TF", "infra/main.tf"])
    assert status == "pass" and extra["files"] == 1


def test_findings_win_over_a_fault_elsewhere(project_root, monkeypatch):
    Fake(monkeypatch, actionlint={"missing": True}, hadolint={"returncode": 1, "stdout": json.dumps(
        [{"line": 1, "code": "DL1", "message": "m", "file": "d0/Dockerfile", "level": "error"}])})
    _write(project_root, WF)
    _write(project_root, DOCKER)
    status, details, extra = cicd.check(project_root, [WF, DOCKER])
    assert status == "fail" and set(_codes(details)) == {"CHECK_FAILED", "TOOL_NOT_INSTALLED"}
    assert extra["unchecked"] == [WF]


def test_result_for_an_unknown_file_is_an_error(project_root, monkeypatch):
    Fake(monkeypatch, hadolint={"returncode": 1, "stdout": json.dumps(
        [{"line": 1, "code": "DL1", "message": "m", "file": "altrove", "level": "error"}])})
    _write(project_root, DOCKER)
    assert cicd.check(project_root, [DOCKER])[0] == "error"


# ---------------------------------------------------------------- file in ingresso

def test_bad_inputs(project_root, tmp_path, monkeypatch):
    Fake(monkeypatch)
    (tmp_path / "Dockerfile").write_text("FROM a\n", encoding="utf-8")
    _write(project_root, "grande/Dockerfile", "#" * (5 * 1024 * 1024 + 1))
    (project_root / "latin").mkdir()
    (project_root / "latin/Dockerfile").write_bytes(b"# \xe8\n")
    for arg, code in (("../Dockerfile", "INPUT_OUTSIDE_ROOT"), ("manca/Dockerfile", "INPUT_NOT_FOUND"),
                      ("grande/Dockerfile", "INPUT_TOO_LARGE"), ("latin/Dockerfile", "INPUT_UNREADABLE")):
        with pytest.raises(AvtError) as exc:
            cicd.check(project_root, [arg])
        assert exc.value.code == code


def test_link_is_refused(project_root, tmp_path, monkeypatch):
    Fake(monkeypatch)
    (tmp_path / "Dockerfile").write_text("FROM a\n", encoding="utf-8")
    try:
        os.symlink(tmp_path / "Dockerfile", project_root / "Dockerfile")
    except OSError:
        pytest.skip("collegamenti non disponibili")
    with pytest.raises(AvtError) as exc:
        cicd.check(project_root, ["Dockerfile"])
    assert exc.value.code == "INPUT_UNREADABLE"


def test_too_many_files(project_root, monkeypatch):
    monkeypatch.setattr(cicd, "MAX_FILES", 1)
    _write(project_root, WF)
    _write(project_root, DOCKER)
    with pytest.raises(AvtError) as exc:
        cicd.check(project_root, [WF, DOCKER])
    assert exc.value.code == "INPUT_TOO_LARGE"


@pytest.mark.parametrize("tool,name", [("actionlint", ".github/workflows/{}.yml"),
                                       ("hadolint", "{}/Dockerfile")])
def test_many_files_are_split_into_more_commands(project_root, monkeypatch, tool, name):
    fake = Fake(monkeypatch)
    monkeypatch.setattr(tools, "LINE_LIMIT", 1200)
    monkeypatch.setattr(tools, "CMD_LINE_LIMIT", 1200)
    names = [name.format(f"nome-abbastanza-lungo-{i}") for i in range(120)]
    for rel in names:
        _write(project_root, rel, "FROM a:1\n")
    assert cicd.check(project_root, names)[0] == "pass"
    given = [arg for call in fake.calls for arg in call["argv"] if arg.startswith("d")]
    assert len(fake.calls) > 1 and len(given) == len(set(given)) == 120
    assert all(len(" ".join(call["argv"])) <= 1300 for call in fake.calls)


def test_a_fault_in_one_command_keeps_the_findings_of_the_others(project_root, monkeypatch):
    fake = Fake(monkeypatch)
    monkeypatch.setattr(tools, "LINE_LIMIT", 1200)
    monkeypatch.setattr(tools, "CMD_LINE_LIMIT", 1200)
    names = [f"nome-abbastanza-lungo-{i}/Dockerfile" for i in range(90)]
    for rel in names:
        _write(project_root, rel, "FROM a:1\n")

    def run(argv, cwd, timeout_s, env=None):
        first = not fake.calls
        fake.specs["hadolint"] = {"returncode": 1, "stdout": json.dumps(
            [{"line": 1, "code": "DL1", "message": "m", "file": "d0/Dockerfile", "level": "error"}])
            if first else "rotto"}
        return fake(argv, cwd, timeout_s, env)

    monkeypatch.setattr(tools, "run", run)
    status, details, extra = cicd.check(project_root, names)
    assert status == "fail" and set(_codes(details)) == {"CHECK_FAILED", "TOOL_ERROR"}
    assert extra["tools"] == {"hadolint": "error"} and len(extra["unchecked"]) == 90


def test_same_file_twice_and_same_names(project_root, monkeypatch):
    fake = Fake(monkeypatch)
    _write(project_root, DOCKER)
    _write(project_root, "b/Dockerfile", "FROM b\n")
    assert cicd.check(project_root, [DOCKER, "./app/Dockerfile", "b/Dockerfile"])[0] == "pass"
    assert len(fake.calls[0]["files"]) == 2


# ---------------------------------------------------------------- script, con un processo vero

def test_script_with_a_real_process(project_root, tmp_path, run_script):
    module = tmp_path / "mod"
    module.mkdir()
    (module / "finto_hadolint.py").write_text(
        "import json, sys\nprint(json.dumps([{'line': 1, 'code': 'DL3006', 'message': 'è',"
        " 'column': 1, 'file': sys.argv[-1], 'level': 'warning'}], ensure_ascii=True))\nsys.exit(1)\n",
        encoding="utf-8")
    config = project_root / ".team-memory/config/project.yaml"
    config.parent.mkdir(parents=True)
    config.write_text(yaml.safe_dump({"schema_version": 1, "tools": {
        "hadolint": [sys.executable, "-m", "finto_hadolint"]}}), encoding="utf-8")
    _write(project_root, DOCKER)
    code, data = run_script(SCRIPT, "--files", DOCKER, env={"PYTHONPATH": str(module)})
    assert code == 1 and data["details"][0]["where"] == f"{DOCKER}:1", data
    assert data["findings"][0]["severity"] == "minor"
    code, data = run_script(SCRIPT, "--files", WF)
    assert code == 1 and data["details"][0]["code"] == "INPUT_NOT_FOUND"


def test_script_without_tools(project_root, run_script):
    _write(project_root, WF)
    code, data = run_script(SCRIPT, "--files", WF, env={"PATH": ""})
    assert code == 3 and data["status"] == "not_run"
