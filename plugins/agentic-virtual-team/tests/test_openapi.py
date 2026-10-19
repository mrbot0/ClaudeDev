import copy
import importlib.util
import json
import shutil
import socket
import sys
import time
import urllib.request
from pathlib import Path

import pytest
import yaml

from avt import openapi
from avt.errors import AvtError
from reqfactory import make_openapi

SCRIPT = "skills/api-design/scripts/openapi-lint.py"
PLUGIN_ROOT = Path(__file__).resolve().parent.parent

GOOD_OP = {
    "operationId": "getOrdine", "summary": "Legge un ordine",
    "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string"}}],
    "responses": {"200": {"description": "ok", "content": {"application/json": {
        "example": {"id": "1"}}}}},
}


def _clean():
    return make_openapi({"/ordini/{id}": {"get": copy.deepcopy(GOOD_OP)}})


def _codes(details):
    return [d.code for d in details]


def _put(root, name, content):
    path = root / name
    path.write_text(content if isinstance(content, str) else yaml.safe_dump(content),
                    encoding="utf-8", newline="\n")
    return name


def _script_module():
    spec = importlib.util.spec_from_file_location("openapi_lint_script", PLUGIN_ROOT / SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_inprocess(monkeypatch, capsys, *argv):
    mod = _script_module()
    monkeypatch.setattr(sys, "argv", ["openapi-lint.py", *argv])
    code = mod.main()
    return code, json.loads(capsys.readouterr().out)


def test_lint_clean():
    assert openapi.lint_internal(_clean()) == []


def test_lint_errors():
    def op(**kw):
        base = {**GOOD_OP, **kw}
        return {k: v for k, v in base.items() if v is not None}

    doc = _clean()
    doc["openapi"] = "2.0"
    assert "LINT_ERROR" in _codes(openapi.lint_internal(doc))

    doc = _clean()
    del doc["info"]["version"]
    errs = [d for d in openapi.lint_internal(doc) if d.code == "LINT_ERROR"]
    assert [d.where for d in errs] == ["info.version"]

    errs = openapi.lint_internal(make_openapi({"/a": {"get": op(responses=None)}}))
    assert [d.code for d in errs] == ["LINT_ERROR"] and "responses" in errs[0].message

    two = make_openapi({"/a": {"get": op(operationId="x", parameters=None)},
                        "/b": {"get": op(operationId="x", parameters=None)}})
    dup = [d for d in openapi.lint_internal(two) if "duplicato" in d.message]
    assert len(dup) == 1 and dup[0].code == "LINT_ERROR"

    undeclared = make_openapi({"/ordini/{id}": {"get": op(parameters=None)}})
    found = openapi.lint_internal(undeclared)
    assert _codes(found) == ["LINT_ERROR"] and "{id}" in found[0].message
    not_required = make_openapi({"/ordini/{id}": {"get": op(
        parameters=[{"name": "id", "in": "path", "schema": {"type": "string"}}])}})
    assert _codes(openapi.lint_internal(not_required)) == ["LINT_ERROR"]

    missing = _clean()
    missing["paths"]["/ordini/{id}"]["get"]["responses"]["200"]["content"][
        "application/json"] = {"schema": {"$ref": "#/components/schemas/Manca"}, "example": 1}
    found = openapi.lint_internal(missing)
    assert _codes(found) == ["LINT_ERROR"] and "Manca" in found[0].message

    found = openapi.lint_internal(make_openapi({"/a": {"get": op(operationId=None)}}))
    assert [d.code for d in found if "operationId" in d.message] == ["LINT_WARNING"]
    assert not any(d.code == "LINT_ERROR" for d in found)

    del_paths = _clean()
    del del_paths["paths"]
    assert _codes(openapi.lint_internal(del_paths)) == ["LINT_ERROR"]


def test_lint_external_ref_warns_without_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("richiesta di rete")

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    monkeypatch.setattr(socket, "socket", boom)
    doc = _clean()
    doc["paths"]["/ordini/{id}"]["get"]["responses"]["200"]["content"][
        "application/json"] = {"schema": {"$ref": "https://x/schema.yaml"}, "example": 1}
    found = openapi.lint_internal(doc)
    assert _codes(found) == ["LINT_WARNING"] and "https://x/schema.yaml" in found[0].message


def test_example_missing(project_root, run_script):
    doc = _clean()
    responses = doc["paths"]["/ordini/{id}"]["get"]["responses"]
    responses["201"] = {"description": "creato", "content": {"application/json": {
        "schema": {"type": "object"}}}}
    responses["404"] = {"description": "no", "content": {"application/json": {
        "schema": {"type": "object"}}}}
    found = openapi.lint_internal(doc)
    assert _codes(found) == ["EXAMPLE_MISSING"]
    assert "201" in found[0].where
    _put(project_root, "c.yaml", doc)
    code, out = run_script(SCRIPT, "c.yaml")
    assert code == 1 and out["status"] == "fail" and out["engine"] == "internal"
    # un esempio nello schema basta; la richiesta senza esempio e segnalata
    responses["201"]["content"]["application/json"]["schema"]["example"] = {"a": 1}
    doc["paths"]["/ordini/{id}"]["get"]["requestBody"] = {"content": {"application/json": {
        "schema": {"type": "object"}}}}
    found = openapi.lint_internal(doc)
    assert _codes(found) == ["EXAMPLE_MISSING"] and "requestBody" in found[0].where


def test_hostile_contracts(project_root):
    circular = _clean()
    circular["components"] = {"schemas": {"A": {"$ref": "#/components/schemas/B"},
                                          "B": {"$ref": "#/components/schemas/A"}}}
    circular["paths"]["/ordini/{id}"]["get"]["responses"]["200"]["content"][
        "application/json"] = {"schema": {"$ref": "#/components/schemas/A"}}
    start = time.perf_counter()
    found = openapi.lint_internal(circular)
    assert time.perf_counter() - start < 2
    assert _codes(found) == ["EXAMPLE_MISSING"]
    node = {"$ref": "#/components/schemas/A"}
    assert openapi.resolve(circular, node) == {"$ref": "#/components/schemas/A"}
    assert openapi.resolve(circular, {"$ref": "#/components/schemas/Manca"})
    self_ref = {"openapi": "3.0.3", "a": {"$ref": "#/a"}}
    assert openapi.resolve(self_ref, self_ref["a"]) == {"$ref": "#/a"}

    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
    for i in range(1, 10):
        refs = ", ".join([f"*a{i - 1}"] * 10)
        lines.append(f"a{i}: &a{i} [{refs}]")
    _put(project_root, "bomba.yaml", "openapi: 3.0.3\n" + "\n".join(lines) + "\n")
    with pytest.raises(AvtError) as err:
        openapi.load(project_root, "bomba.yaml")
    assert err.value.code == "INPUT_TOO_LARGE" and err.value.status == "fail"


def test_oversized_file_is_not_read(project_root, monkeypatch):
    big = project_root / "grande.yaml"
    big.write_bytes(b"#" * (6 * 1024 * 1024))

    def no_read(*a, **k):
        raise AssertionError("file letto")

    monkeypatch.setattr(Path, "read_text", no_read)
    with pytest.raises(AvtError) as err:
        openapi.load(project_root, "grande.yaml")
    assert err.value.code == "INPUT_TOO_LARGE"


def test_load_errors(project_root):
    with pytest.raises(AvtError) as err:
        openapi.load(project_root, "assente.yaml")
    assert err.value.code == "CONTRACT_NOT_FOUND" and err.value.status == "fail"
    for name, text in (("lista.yaml", "- a\n"), ("rotto.yaml", "a: [1, 2\n"),
                       ("senza.yaml", "info: {}\n")):
        _put(project_root, name, text)
        with pytest.raises(AvtError) as err:
            openapi.load(project_root, name)
        assert err.value.code == "CONTRACT_INVALID" and err.value.status == "fail"
    (project_root / "c.json").write_text(json.dumps(_clean()), encoding="utf-8")
    assert openapi.load(project_root, "c.json")["openapi"] == "3.0.3"


def test_operations():
    doc = make_openapi({"/a": {"get": {}, "post": {}, "parameters": []}, "/b": {"delete": {}}})
    assert [(m, p) for m, p, _ in openapi.operations(doc)] == [
        ("GET", "/a"), ("POST", "/a"), ("DELETE", "/b")]


def test_asyncapi(project_root, run_script):
    _put(project_root, "e.yaml", "asyncapi: 2.6.0\ninfo: {title: t, version: '1'}\n")
    code, out = run_script(SCRIPT, "e.yaml")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "CONTRACT_FORMAT_UNSUPPORTED"


SPECTRAL_OUT = json.dumps([
    {"code": "operation-tags", "severity": 1, "path": ["paths", "/a", "get"], "message": "m"},
    {"code": "x", "severity": 0, "path": [], "message": "e"},
    {"code": "y", "severity": 2, "path": ["info"], "message": "ignorato"}])


def _fake_spectral(monkeypatch, output, calls=None):
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/spectral")

    def fake(argv, cwd=None):
        if calls is not None:
            calls.append((argv, cwd))
        return output

    monkeypatch.setattr(openapi, "run_tool", fake)


def test_spectral_adapter(project_root, monkeypatch, capsys):
    _put(project_root, "c.yaml", _clean())
    calls = []
    _fake_spectral(monkeypatch, SPECTRAL_OUT, calls)
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "spectral", "c.yaml")
    assert out["engine"] == "spectral" and code == 1
    assert [(d["code"], d["where"]) for d in out["details"]] == [
        ("LINT_WARNING", "paths./a.get"), ("LINT_ERROR", None)]
    argv, cwd = calls[0]
    assert argv[0] == "/bin/spectral" and argv[1] == "lint" and argv[-2:] == ["-f", "json"]
    ruleset = Path(argv[argv.index("--ruleset") + 1])
    assert ruleset.is_absolute() and ruleset.is_file()
    assert ruleset == PLUGIN_ROOT / "skills/api-design/references/spectral-ruleset.yaml"
    assert "spectral:oas" in ruleset.read_text(encoding="utf-8")
    assert cwd and Path(cwd) != project_root and not Path(cwd).exists()  # cartella temporanea

    monkeypatch.setattr(openapi, "run_tool", lambda argv, cwd=None: "non e json")
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "spectral", "c.yaml")
    assert code == 2 and out["status"] == "error" and out["details"][0]["code"] == "TOOL_FAILED"


def test_spectral_warnings_only_pass_and_clean_run(project_root, monkeypatch, capsys):
    _put(project_root, "c.yaml", _clean())
    _fake_spectral(monkeypatch, json.dumps(
        [{"code": "a", "severity": 1, "path": ["info"], "message": "m"}]))
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "spectral", "c.yaml")
    assert code == 0 and out["status"] == "pass" and out["engine"] == "spectral"
    _fake_spectral(monkeypatch, "")  # uscita pulita: nessun rilievo
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "spectral", "c.yaml")
    assert code == 0 and out["details"] == []


def test_examples_checked_under_spectral(project_root, monkeypatch, capsys):
    doc = _clean()
    doc["paths"]["/ordini/{id}"]["get"]["responses"]["201"] = {
        "description": "creato", "content": {"application/json": {"schema": {"type": "object"}}}}
    _put(project_root, "c.yaml", doc)
    _fake_spectral(monkeypatch, "[]")
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "spectral", "c.yaml")
    assert code == 1 and out["engine"] == "spectral"
    assert [d["code"] for d in out["details"]] == ["EXAMPLE_MISSING"]


def test_default_engine_never_starts_a_tool(project_root, monkeypatch, capsys):
    _put(project_root, "c.yaml", _clean())
    calls = []
    _fake_spectral(monkeypatch, "[]", calls)
    for extra in ((), ("--engine", "auto")):
        code, out = _run_inprocess(monkeypatch, capsys, *extra, "c.yaml")
        assert code == 0 and out["engine"] == "internal"
    assert calls == []


def test_spectral_refuses_external_refs(project_root, monkeypatch, capsys):
    doc = _clean()
    doc["paths"]["/ordini/{id}"]["get"]["responses"]["200"]["content"][
        "application/json"]["schema"] = {"$ref": "other.yaml#/x"}
    _put(project_root, "c.yaml", doc)
    calls = []
    _fake_spectral(monkeypatch, "[]", calls)
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "spectral", "c.yaml")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "EXTERNAL_REF_PRESENT" and calls == []
    assert openapi.has_external_refs(doc) and not openapi.has_external_refs(_clean())


def test_cmd_launcher_rejects_shell_metacharacters(project_root, monkeypatch, capsys):
    name = "a&b.yaml"
    _put(project_root, name, _clean())
    calls = []
    _fake_spectral(monkeypatch, "[]", calls)
    monkeypatch.setattr(shutil, "which", lambda n: "C:/tools/spectral.cmd")
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "spectral", name)
    assert code == 1 and out["details"][0]["code"] == "ARGS_INVALID" and calls == []
    with pytest.raises(AvtError) as err:
        openapi.check_argv(["x.bat", "a|b"])
    assert err.value.code == "ARGS_INVALID" and err.value.status == "fail"
    openapi.check_argv(["spectral.exe", "a&b"])  # un eseguibile vero non passa da cmd.exe


def test_run_tool_passes_cwd_and_accepts_clean_exit(monkeypatch, tmp_path):
    import subprocess
    seen = {}

    class Done:
        returncode, stdout, stderr = 0, "", ""

    def fake(argv, **kw):
        seen.update(kw)
        return Done

    monkeypatch.setattr(subprocess, "run", fake)
    assert openapi.run_tool(["spectral"], cwd=str(tmp_path)) == ""
    assert seen["cwd"] == str(tmp_path) and seen["shell"] is False and seen["timeout"] == 120
    with pytest.raises(AvtError) as err:
        openapi.run_tool(["x.cmd", "a^b"])
    assert err.value.code == "ARGS_INVALID"


def test_spectral_details_rejects_non_list():
    with pytest.raises(AvtError) as err:
        openapi.spectral_details('{"a": 1}')
    assert err.value.code == "TOOL_FAILED"


def test_run_tool_failures(monkeypatch):
    import subprocess

    def timeout(*a, **k):
        raise subprocess.TimeoutExpired("x", 120)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(AvtError) as err:
        openapi.run_tool(["spectral"])
    assert err.value.code == "TOOL_FAILED" and err.value.status == "error"

    class Done:
        returncode, stdout, stderr = 2, "", "crash"

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: Done)
    with pytest.raises(AvtError) as err:
        openapi.run_tool(["spectral"])
    assert err.value.code == "TOOL_FAILED"


def test_engine_selection(project_root, monkeypatch, capsys):
    _put(project_root, "c.yaml", _clean())
    monkeypatch.setattr(shutil, "which", lambda name: None)
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "auto", "c.yaml")
    assert code == 0 and out["status"] == "pass" and out["engine"] == "internal"
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "spectral", "c.yaml")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "TOOL_NOT_FOUND"
    code, out = _run_inprocess(monkeypatch, capsys, "--engine", "internal", "c.yaml")
    assert code == 0 and out["engine"] == "internal"


def test_cli_missing_contract(project_root, run_script):
    code, out = run_script(SCRIPT, "assente.yaml")
    assert code == 1 and out["details"][0]["code"] == "CONTRACT_NOT_FOUND"


def test_spectral_details_odd_shapes():
    found = openapi.spectral_details(json.dumps([
        {"code": "a", "severity": 0, "path": "paths", "message": "stringa"},
        {"code": "b", "severity": "0", "path": ["x"], "message": "ignorata"},
        {"code": "c", "severity": 1, "path": ["info", 3]}]))
    assert [(d.code, d.where) for d in found] == [("LINT_ERROR", None), ("LINT_WARNING", "info.3")]
    assert found[1].message == " (c)" or found[1].message.endswith("(c)")


def test_non_ascii_digit_pointer_is_unresolved():
    doc = _clean()
    doc["tags"] = [{"name": "x"}]
    doc["paths"]["/ordini/{id}"]["get"]["responses"]["200"]["content"][
        "application/json"]["schema"] = {"$ref": "#/tags/²"}
    found = openapi.lint_internal(doc)
    assert _codes(found) == ["LINT_ERROR"] and "non risolto" in found[0].message
    assert found[0].where.endswith("schema")


def test_ref_walk_memory_is_linear(project_root):
    import tracemalloc
    text = ("openapi: 3.0.3" + chr(10) + "x: " + "[" * 300 + ", ".join(["[]"] * 190_000)
            + "]" * 300 + chr(10))
    _put(project_root, "profondo.yaml", text)
    doc = openapi.load(project_root, "profondo.yaml")
    tracemalloc.start()
    start = time.perf_counter()
    try:
        openapi.lint_internal(doc)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 100 * 1024 * 1024 and time.perf_counter() - start < 10


def test_operations_follow_document_order():
    doc = make_openapi({"/z": {"post": {}, "get": {}}, "/a": {"get": {}}})
    assert [(m, p) for m, p, _ in openapi.operations(doc)] == [
        ("GET", "/z"), ("POST", "/z"), ("GET", "/a")]
