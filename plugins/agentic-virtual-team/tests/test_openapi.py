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
    assert Path(argv[2]).parent == Path(cwd) and Path(argv[2]).name == "contract.json"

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
    # il file dell'utente non arriva mai allo strumento: il nome con `&` non e nell'argv
    assert code == 0 and len(calls) == 1 and not any("&" in a for a in calls[0][0][1:])
    with pytest.raises(AvtError) as err:
        openapi.check_argv(["x.bat", "a|b"])
    assert err.value.code == "ARGS_INVALID" and err.value.status == "error"  # S16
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


# ---- api-breaking.py (H14) ----

BREAKING = "skills/api-design/scripts/api-breaking.py"
OBJ = {"type": "object", "properties": {"id": {"type": "string"}, "total": {"type": "integer"}}}


def _bi(old, new):
    """Voci mostrate da `breaking_internal` (al massimo MAX_CHANGES); il totale si controlla a parte."""
    changes, total = openapi.breaking_internal(old, new)
    assert total >= len(changes) and len(changes) <= openapi.MAX_CHANGES
    return changes


def _op(**extra):
    op = {"operationId": "op", "summary": "s",
          "responses": {"200": {"description": "ok", "content": {"application/json": {
              "schema": copy.deepcopy(OBJ)}}}}}
    op.update(extra)
    return op


def _old():
    return make_openapi({
        "/ordini": {"get": _op(parameters=[
            {"name": "sort", "in": "query", "required": False, "schema": {"type": "string"}}]),
                    "post": _op(requestBody={"required": False, "content": {"application/json": {
                        "schema": {"$ref": "#/components/schemas/Nuovo"}}}})},
        "/ordini/{id}": {"get": _op(), "delete": _op()},
        "/gone": {"get": _op()}},
        components={"schemas": {"Nuovo": {"type": "object", "properties": {
            "note": {"type": "string"}, "qty": {"type": "integer"}}, "required": ["qty"]}}})


def _changed(mutate):
    new = _old()
    mutate(new)
    return _bi(_old(), new)


def _rules(changes):
    return [(c["rule"], c["method"], c["path"]) for c in changes]


def test_breaking_rules():
    def path_removed(d):
        del d["paths"]["/gone"]

    def op_removed(d):
        del d["paths"]["/ordini/{id}"]["delete"]

    def param_new(d):
        d["paths"]["/ordini"]["get"]["parameters"].append(
            {"name": "limit", "in": "query", "required": True, "schema": {"type": "integer"}})

    def param_made_required(d):
        d["paths"]["/ordini"]["get"]["parameters"][0]["required"] = True

    def body_required(d):
        d["paths"]["/ordini"]["post"]["requestBody"]["required"] = True

    def prop_required(d):
        d["components"]["schemas"]["Nuovo"]["required"].append("note")

    def response_removed(d):
        del d["paths"]["/ordini/{id}"]["get"]["responses"]["200"]

    def prop_removed(d):
        del d["paths"]["/ordini/{id}"]["get"]["responses"]["200"]["content"][
            "application/json"]["schema"]["properties"]["total"]

    def type_changed(d):
        d["paths"]["/ordini/{id}"]["get"]["responses"]["200"]["content"][
            "application/json"]["schema"]["properties"]["total"]["type"] = "string"

    def param_type_changed(d):
        d["paths"]["/ordini"]["get"]["parameters"][0]["schema"]["type"] = "integer"

    cases = [
        (path_removed, ("PATH_REMOVED", "GET", "/gone")),
        (op_removed, ("OPERATION_REMOVED", "DELETE", "/ordini/{id}")),
        (param_new, ("PARAM_REQUIRED_ADDED", "GET", "/ordini")),
        (param_made_required, ("PARAM_REQUIRED_ADDED", "GET", "/ordini")),
        (body_required, ("REQUEST_BODY_REQUIRED", "POST", "/ordini")),
        (response_removed, ("RESPONSE_REMOVED", "GET", "/ordini/{id}")),
        (prop_removed, ("RESPONSE_PROPERTY_REMOVED", "GET", "/ordini/{id}")),
        (type_changed, ("TYPE_CHANGED", "GET", "/ordini/{id}")),
        (param_type_changed, ("TYPE_CHANGED", "GET", "/ordini")),
    ]
    for mutate, expected in cases:
        assert _rules(_changed(mutate)) == [expected], mutate.__name__
    # un cambio dentro un componente: rilievo una volta sul componente + puntatore dell'operazione
    changes = _changed(prop_required)
    assert [(c["rule"], c["method"], c["path"]) for c in changes] == [
        ("REQUEST_PROPERTY_REQUIRED_ADDED", "", "#/components/schemas/Nuovo"),
        ("SCHEMA_CHANGED", "POST", "/ordini")]


def test_breaking_cli_reports_fail_with_where(project_root, run_script):
    new = _old()
    del new["paths"]["/ordini/{id}"]["delete"]
    _put(project_root, "v1.yaml", _old())
    _put(project_root, "v2.yaml", new)
    code, out = run_script(BREAKING, "--root", str(project_root), "v1.yaml", "v2.yaml")
    assert code == 1 and out["status"] == "fail" and out["engine"] == "internal"
    assert [(d["code"], d["where"]) for d in out["details"]] == [
        ("BREAKING_CHANGE", "DELETE /ordini/{id}")]
    assert out["changes"][0]["rule"] == "OPERATION_REMOVED"


def test_compatible_changes(project_root, run_script):
    new = _old()
    new["paths"]["/nuovo"] = {"get": _op()}
    new["paths"]["/ordini"]["get"]["parameters"].append(
        {"name": "q", "in": "query", "required": False, "schema": {"type": "string"}})
    new["paths"]["/ordini/{id}"]["get"]["responses"]["200"]["content"][
        "application/json"]["schema"]["properties"]["extra"] = {"type": "string"}
    new["paths"]["/ordini/{id}"]["get"]["responses"]["404"] = {"description": "no"}
    new["paths"]["/ordini"]["post"]["requestBody"]["required"] = False
    assert _bi(_old(), new) == []
    _put(project_root, "v1.yaml", _old())
    _put(project_root, "v2.yaml", new)
    code, out = run_script(BREAKING, "--root", str(project_root), "v1.yaml", "v2.yaml")
    assert code == 0 and out["status"] == "pass" and out["changes"] == []


def _cyclic():
    return make_openapi(
        {"/n": {"get": {"responses": {"200": {"description": "ok", "content": {
            "application/json": {"schema": {"$ref": "#/components/schemas/A"}}}}}}}},
        components={"schemas": {
            "A": {"type": "object", "properties": {"b": {"$ref": "#/components/schemas/B"},
                                                   "me": {"$ref": "#/components/schemas/A"}}},
            "B": {"type": "object", "properties": {"a": {"$ref": "#/components/schemas/A"}}}}})


def test_breaking_cyclic_refs():
    assert _bi(_cyclic(), _cyclic()) == []
    new = _cyclic()
    del new["components"]["schemas"]["B"]["properties"]["a"]
    changes = _bi(_cyclic(), new)
    assert [(c["rule"], c["path"]) for c in changes] == [
        ("RESPONSE_PROPERTY_REMOVED", "#/components/schemas/B"), ("SCHEMA_CHANGED", "/n")]


def test_breaking_wide_fan_out_is_linear():
    def wide(extra=None):
        props = {f"p{i}": {"$ref": "#/components/schemas/Shared"} for i in range(3000)}
        shared = {"type": "object", "properties": {"x": {"type": "string"}, **(extra or {})}}
        return make_openapi(
            {"/w": {"get": {"responses": {"200": {"description": "ok", "content": {
                "application/json": {"schema": {"type": "object", "properties": props}}}}}}}},
            components={"schemas": {"Shared": shared}})
    start = time.perf_counter()
    same = {"y": {"type": "integer"}}
    assert _bi(wide(same), wide(same)) == []
    changes = _bi(wide(same), wide())
    component = [c for c in changes if c["rule"] == "RESPONSE_PROPERTY_REMOVED"]
    assert len(component) == 1 and component[0]["path"] == "#/components/schemas/Shared"
    assert len(changes) == 1 + 1 and changes[1]["rule"] == "SCHEMA_CHANGED"
    assert time.perf_counter() - start < 30


def test_breaking_deep_nesting_is_iterative():
    def deep(depth):
        schema = {"type": "string"}
        for _ in range(depth):
            schema = {"type": "object", "properties": {"n": schema}}
        return make_openapi({"/d": {"get": {"responses": {"200": {"description": "ok", "content": {
            "application/json": {"schema": schema}}}}}}})
    changes = _bi(deep(1500), deep(1499))
    assert [c["rule"] for c in changes] == ["TYPE_CHANGED"]


OASDIFF_OUT = json.dumps([
    {"id": "response-property-removed", "level": "ERR", "operation": "GET", "path": "/a",
     "text": "tolta la proprieta total"},
    {"id": "x", "level": "WARN", "operation": "GET", "path": "/b", "text": "avviso"}])


def _fake_oasdiff(monkeypatch, output, calls=None):
    monkeypatch.setattr(shutil, "which", lambda name: "/bin/oasdiff")

    def fake(argv, cwd=None):
        if calls is not None:
            calls.append((argv, cwd))
        return output

    monkeypatch.setattr(openapi, "run_tool", fake)


def _run_breaking(monkeypatch, capsys, *argv):
    spec = importlib.util.spec_from_file_location("api_breaking_script", PLUGIN_ROOT / BREAKING)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(sys, "argv", ["api-breaking.py", *argv])
    code = mod.main()
    return code, json.loads(capsys.readouterr().out)


def test_oasdiff_adapter(project_root, monkeypatch, capsys):
    _put(project_root, "v1.yaml", _old())
    _put(project_root, "v2.yaml", _old())
    calls = []
    _fake_oasdiff(monkeypatch, OASDIFF_OUT, calls)
    code, out = _run_breaking(monkeypatch, capsys, "--engine", "oasdiff", "v1.yaml", "v2.yaml")
    assert code == 1 and out["engine"] == "oasdiff" and len(out["changes"]) == 1
    assert out["details"][0]["where"] == "GET /a"
    argv, cwd = calls[0]
    assert argv[:2] == ["/bin/oasdiff", "breaking"] and argv[-2:] == ["-f", "json"]
    assert Path(argv[2]).is_absolute() and cwd and Path(cwd) != project_root
    assert Path(argv[2]).parent == Path(cwd) and Path(argv[3]).parent == Path(cwd)
    assert [Path(argv[2]).name, Path(argv[3]).name] == ["old.json", "new.json"]
    assert not Path(cwd).exists()  # cartella temporanea
    _fake_oasdiff(monkeypatch, "")  # nessuna modifica
    code, out = _run_breaking(monkeypatch, capsys, "--engine", "oasdiff", "v1.yaml", "v2.yaml")
    assert code == 0 and out["changes"] == []
    _fake_oasdiff(monkeypatch, "non e json")
    code, out = _run_breaking(monkeypatch, capsys, "--engine", "oasdiff", "v1.yaml", "v2.yaml")
    assert code == 2 and out["details"][0]["code"] == "TOOL_FAILED"
    found = openapi.oasdiff_changes(json.dumps([{"level": 3, "id": "a", "text": "t"}]))
    assert found[0]["rule"] == "a"


def test_oasdiff_missing_and_default_never_starts(project_root, monkeypatch, capsys):
    _put(project_root, "v1.yaml", _old())
    _put(project_root, "v2.yaml", _old())
    monkeypatch.setattr(shutil, "which", lambda name: None)
    code, out = _run_breaking(monkeypatch, capsys, "--engine", "oasdiff", "v1.yaml", "v2.yaml")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "TOOL_NOT_FOUND"
    calls = []
    _fake_oasdiff(monkeypatch, OASDIFF_OUT, calls)
    for extra in ((), ("--engine", "auto"), ("--engine", "internal")):
        code, out = _run_breaking(monkeypatch, capsys, *extra, "v1.yaml", "v2.yaml")
        assert code == 0 and out["engine"] == "internal"
    assert calls == []


def test_oasdiff_refuses_external_refs(project_root, monkeypatch, capsys):
    ext = _old()
    ext["paths"]["/ordini/{id}"]["get"]["responses"]["200"]["content"][
        "application/json"]["schema"] = {"$ref": "other.yaml#/x"}
    _put(project_root, "v1.yaml", _old())
    _put(project_root, "v2.yaml", ext)
    calls = []
    _fake_oasdiff(monkeypatch, "[]", calls)
    code, out = _run_breaking(monkeypatch, capsys, "--engine", "oasdiff", "v1.yaml", "v2.yaml")
    assert code == 3 and out["details"][0]["code"] == "EXTERNAL_REF_PRESENT" and calls == []


def test_breaking_missing_contract(project_root, run_script):
    _put(project_root, "v1.yaml", _old())
    code, out = run_script(BREAKING, "--root", str(project_root), "v1.yaml", "nope.yaml")
    assert code == 1 and out["details"][0]["code"] == "CONTRACT_NOT_FOUND"


# ---- fix round 1 ----

def _capture_run_tool(monkeypatch, output):
    """Sostituisce run_tool: registra argv, cwd e il contenuto dei file .json passati."""
    seen = []

    def fake(argv, cwd=None):
        files = {a: Path(a).read_text(encoding="utf-8") for a in argv if a.endswith(".json")}
        seen.append((argv, cwd, files))
        return output

    monkeypatch.setattr(shutil, "which", lambda name: "/bin/tool")
    monkeypatch.setattr(openapi, "run_tool", fake)
    return seen


def test_tools_run_on_canonical_copies(project_root, monkeypatch, capsys):
    _put(project_root, "v1.yaml", _old())
    _put(project_root, "v2.yaml", _old())
    seen = _capture_run_tool(monkeypatch, "[]")
    _run_breaking(monkeypatch, capsys, "--engine", "oasdiff", "v1.yaml", "v2.yaml")
    argv, cwd, files = seen[0]
    originals = {str(project_root / "v1.yaml"), str(project_root / "v2.yaml"), "v1.yaml", "v2.yaml"}
    assert not originals & set(argv)
    for arg in argv[2:4]:
        assert Path(arg).parent == Path(cwd) and arg.endswith(".json")
    expected = json.dumps(openapi.load(project_root, "v1.yaml"), ensure_ascii=False)
    assert files[argv[2]] == expected and files[argv[3]] == expected

    _put(project_root, "c.yaml", _clean())
    seen.clear()
    _run_inprocess(monkeypatch, capsys, "--engine", "spectral", "c.yaml")
    argv, cwd, files = seen[0]
    assert str(project_root / "c.yaml") not in argv and "c.yaml" not in argv
    assert Path(argv[2]).parent == Path(cwd) and argv[2].endswith(".json")
    assert files[argv[2]] == json.dumps(openapi.load(project_root, "c.yaml"), ensure_ascii=False)


def test_non_string_ref_counts_as_external(project_root, monkeypatch, capsys):
    for bad in ("2024-01-01", "{a: 1}", "5"):
        doc = "\n".join(["openapi: 3.0.3", "info: {title: t, version: '1'}", "paths:",
                         "  /a:", "    get:", "      responses:", "        '200':",
                         f"          $ref: {bad}", ""])
        _put(project_root, "e.yaml", doc)
        assert openapi.has_external_refs(openapi.load(project_root, "e.yaml"))
        calls = _capture_run_tool(monkeypatch, "[]")
        code, out = _run_inprocess(monkeypatch, capsys, "--engine", "spectral", "e.yaml")
        assert code == 3 and out["details"][0]["code"] == "EXTERNAL_REF_PRESENT"
        code, out = _run_breaking(monkeypatch, capsys, "--engine", "oasdiff", "e.yaml", "e.yaml")
        assert code == 3 and out["details"][0]["code"] == "EXTERNAL_REF_PRESENT"
        assert calls == []


def test_shared_schema_across_operations_is_memoised():
    def build(extra):
        props = {f"p{i}": {"type": "string"} for i in range(5000)}
        props.update(extra)
        paths = {f"/o{i}": {"get": {"responses": {"200": {"description": "ok", "content": {
            "application/json": {"schema": {"$ref": "#/components/schemas/Big"}}}}}}}
                 for i in range(1000)}
        return make_openapi(paths, components={"schemas": {"Big": {
            "type": "object", "properties": props}}})
    old, new = build({"gone": {"type": "string"}}), build({})
    start = time.perf_counter()
    changes, total = openapi.breaking_internal(old, new)
    assert time.perf_counter() - start < 30
    assert total == 1001  # un rilievo sul componente + una voce per operazione
    assert len(changes) == openapi.MAX_CHANGES  # la raccolta si ferma a 1000 voci
    assert changes[0]["rule"] == "RESPONSE_PROPERTY_REMOVED" and "gone" in changes[0]["detail"]
    assert len({c["path"] for c in changes if c["rule"] == "SCHEMA_CHANGED"}) == 999


def test_comparison_budget_is_run_wide(monkeypatch):
    monkeypatch.setattr(openapi, "MAX_NODES", 50)

    def build(n):
        paths = {f"/o{i}": {"get": {"responses": {"200": {"description": "ok", "content": {
            "application/json": {"schema": {"type": "object", "properties": {
                "a": {"type": "string"}, "b": {"type": "string"}}}}}}}}} for i in range(n)}
        return make_openapi(paths)
    with pytest.raises(AvtError) as err:
        _bi(build(40), build(40))
    assert err.value.code == "INPUT_TOO_LARGE"


def test_allof_members_are_walked():
    def doc(members):
        return make_openapi({"/a": {"get": {"responses": {"200": {"description": "ok", "content": {
            "application/json": {"schema": {"allOf": members}}}}}}}})
    base = {"type": "object", "properties": {"id": {"type": "string"}}}
    extra = {"type": "object", "properties": {"total": {"type": "integer"}}}
    changes = _bi(doc([base, extra]), doc([base, {"type": "object"}]))
    assert [c["rule"] for c in changes] == ["RESPONSE_PROPERTY_REMOVED"]
    assert "total" in changes[0]["detail"]
    req = {"type": "object", "required": ["x"], "properties": {"x": {"type": "string"}}}

    def body(members):
        return make_openapi({"/a": {"post": {"requestBody": {"content": {"application/json": {
            "schema": {"allOf": members}}}}, "responses": {"200": {"description": "ok"}}}}})
    changes = _bi(body([base]), body([base, req]))
    assert [c["rule"] for c in changes] == ["REQUEST_PROPERTY_REQUIRED_ADDED"]


def test_renamed_path_parameter_is_not_a_removal():
    def doc(name):
        return make_openapi({f"/a/{{{name}}}": {"get": {
            "parameters": [{"name": name, "in": "path", "required": True,
                            "schema": {"type": "string"}}],
            "responses": {"200": {"description": "ok"}}}}})
    assert _bi(doc("id"), doc("userId")) == []
    other = make_openapi({"/a/{id}/b": {"get": {"responses": {"200": {"description": "ok"}}}}})
    changes = _bi(doc("id"), other)
    assert [c["rule"] for c in changes] == ["PATH_REMOVED"]


def test_detail_names_the_ref_target():
    def doc(props):
        return make_openapi(
            {"/a": {"get": {"responses": {"200": {"description": "ok", "content": {
                "application/json": {"schema": {"type": "object", "properties": {
                    "x": {"$ref": "#/components/schemas/Ordine"}}}}}}}}}},
            components={"schemas": {"Ordine": {"type": "object", "properties": props}}})
    changes = _bi(doc({"total": {"type": "integer"}}), doc({}))
    finding = [c for c in changes if c["rule"] == "RESPONSE_PROPERTY_REMOVED"]
    assert len(finding) == 1 and finding[0]["path"] == "#/components/schemas/Ordine"
    assert "total" in finding[0]["detail"] and "(schema Ordine)" in finding[0]["detail"]
    assert [c["detail"] for c in changes if c["rule"] == "SCHEMA_CHANGED"] == [
        "usa lo schema Ordine nella risposta, che ha modifiche incompatibili"]


# ---- fix round 2 ----

def test_canonical_copy_is_byte_capped(project_root, tmp_path):
    big = "x" * (1024 * 1024)
    refs = ", ".join(["*big"] * 200)
    text = "\n".join(["openapi: 3.0.3", f"big: &big \"{big}\"", f"many: [{refs}]", ""])
    _put(project_root, "alias.yaml", text)
    doc = openapi.load(project_root, "alias.yaml")
    work = tmp_path / "work"
    work.mkdir()
    start = time.perf_counter()
    with pytest.raises(AvtError) as err:
        openapi.write_canonical(doc, work, "contract.json")
    assert err.value.code == "INPUT_TOO_LARGE" and err.value.status == "fail"
    assert list(work.iterdir()) == [] and time.perf_counter() - start < 5
    small = openapi.write_canonical(_clean(), work, "ok.json")
    assert json.loads(small.read_text(encoding="utf-8")) == _clean()


def _wrapped(n_ops, n_props, drop=False):
    props = {f"p{i}": {"type": "string"} for i in range(n_props)}
    if drop:
        del props["p0"]
    paths = {f"/o{i}": {"get": {"responses": {"200": {"description": "ok", "content": {
        "application/json": {"schema": {"type": "object", "properties": {
            "data": {"$ref": "#/components/schemas/Big"}}}}}}}}} for i in range(n_ops)}
    return make_openapi(paths, components={"schemas": {"Big": {
        "type": "object", "properties": props}}})


def test_nested_shared_schema_is_memoised_at_every_level():
    start = time.perf_counter()
    assert _bi(_wrapped(100, 3000), _wrapped(100, 3000)) == []
    changes = _bi(_wrapped(100, 3000), _wrapped(100, 3000, drop=True))
    assert time.perf_counter() - start < 3
    assert len(changes) == 101
    findings = [c for c in changes if c["rule"] == "RESPONSE_PROPERTY_REMOVED"]
    assert len(findings) == 1 and findings[0]["path"] == "#/components/schemas/Big"
    assert "p0" in findings[0]["detail"]
    usage = [c for c in changes if c["rule"] == "SCHEMA_CHANGED"]
    assert len(usage) == 100 and len({c["path"] for c in usage}) == 100


def test_allof_chain_cost_is_budgeted():
    def chain(n):
        schemas = {"M0": {"type": "object", "properties": {"a": {"type": "string"}}}}
        for i in range(1, n):
            schemas[f"M{i}"] = {"allOf": [{"$ref": f"#/components/schemas/M{i - 1}"}]}
        for i in range(n):
            schemas[f"S{i}"] = {"type": "object", "properties": {
                "next": {"$ref": f"#/components/schemas/S{i + 1}" if i + 1 < n else
                         "#/components/schemas/M0"}},
                "allOf": [{"$ref": f"#/components/schemas/M{n - 1}"}]}
        return make_openapi(
            {"/c": {"get": {"responses": {"200": {"description": "ok", "content": {
                "application/json": {"schema": {"$ref": "#/components/schemas/S0"}}}}}}}},
            components={"schemas": schemas})
    start = time.perf_counter()
    try:
        _bi(chain(3000), chain(3000))
    except AvtError as err:
        assert err.code == "INPUT_TOO_LARGE"
    assert time.perf_counter() - start < 30


def test_allof_duplicate_property_and_items_are_compared():
    def doc(first, second):
        return make_openapi({"/a": {"get": {"responses": {"200": {"description": "ok", "content": {
            "application/json": {"schema": {"allOf": [
                {"type": "object", "properties": {"p": first}},
                {"type": "object", "properties": {"p": second}},
                {"type": "array", "items": {"type": "object", "properties": {
                    "q": {"type": "string"}}}}]}}}}}}}})
    old = doc({"type": "object", "properties": {"x": {"type": "string"}}},
              {"type": "object", "properties": {"y": {"type": "string"}}})
    new = doc({"type": "object", "properties": {"x": {"type": "string"}}},
              {"type": "object", "properties": {}})
    changes = _bi(old, new)
    assert any("p.y" in c["detail"] for c in changes)
    new_items = copy.deepcopy(old)
    new_items["paths"]["/a"]["get"]["responses"]["200"]["content"]["application/json"][
        "schema"]["allOf"][2]["items"]["properties"] = {}
    changes = _bi(old, new_items)
    assert any("[]" in c["detail"] and "q" in c["detail"] for c in changes)


def test_paths_differing_only_by_parameter_name():
    def op(extra):
        return {"get": {"responses": {"200": {"description": "ok", "content": {
            "application/json": {"schema": {"type": "object", "properties": extra}}}}}}}
    old = make_openapi({"/a/{id}": op({"x": {"type": "string"}}),
                        "/a/{name}": op({"y": {"type": "string"}})})
    new = make_openapi({"/a/{id}": op({"x": {"type": "string"}}),
                        "/a/{name}": op({})})
    changes = _bi(old, new)
    assert [(c["path"], c["rule"]) for c in changes] == [("/a/{name}", "RESPONSE_PROPERTY_REMOVED")]


# ---- fix round 3 (S12: pair graph) ----

def _users(changes):
    return {c["path"] for c in changes if c["rule"] == "SCHEMA_CHANGED"}


def _op_on(schema_name, extra_paths=None):
    return {"get": {"responses": {"200": {"description": "ok", "content": {
        "application/json": {"schema": {"$ref": f"#/components/schemas/{schema_name}"}}}}}}}


def test_cycle_findings_reach_every_operation():
    def build(drop):
        a = {"type": "object", "properties": {"x": {"type": "string"},
                                              "b": {"$ref": "#/components/schemas/B"}}}
        if drop:
            del a["properties"]["x"]
        b = {"type": "object", "properties": {"a": {"$ref": "#/components/schemas/A"}}}
        return a, b

    for first, second in (("/1", "/2"), ("/2", "/1")):
        def doc(drop):
            a, b = build(drop)
            ops = {first: _op_on("A" if first == "/1" else "B"),
                   second: _op_on("B" if first == "/1" else "A")}
            return make_openapi(ops, components={"schemas": {"A": a, "B": b}})
        changes = _bi(doc(False), doc(True))
        assert _users(changes) == {"/1", "/2"}
        assert [c["path"] for c in changes if c["rule"] == "RESPONSE_PROPERTY_REMOVED"] == [
            "#/components/schemas/A"]


def test_diamond_chain_is_linear_in_findings_and_memory():
    import tracemalloc

    def build(drop):
        schemas = {}
        depth = 25
        for i in range(depth):
            schemas[f"S{i}"] = {"type": "object", "properties": {
                "a": {"$ref": f"#/components/schemas/S{i + 1}"},
                "b": {"$ref": f"#/components/schemas/S{i + 1}"}}}
        schemas[f"S{depth}"] = {"type": "object", "properties": {
            "gone": {"type": "string"}, "keep": {"type": "string"}}}
        if drop:
            del schemas[f"S{depth}"]["properties"]["gone"]
        return make_openapi({"/d": _op_on("S0")}, components={"schemas": schemas})
    old, new = build(False), build(True)
    tracemalloc.start()
    start = time.perf_counter()
    try:
        changes = _bi(old, new)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert time.perf_counter() - start < 30 and peak < 100 * 1024 * 1024
    assert [c["rule"] for c in changes] == ["RESPONSE_PROPERTY_REMOVED", "SCHEMA_CHANGED"]
    assert changes[0]["path"] == "#/components/schemas/S25"


def test_allof_cross_product_is_deduplicated():
    def build(drop):
        members = [{"type": "object", "properties": {"p": {"$ref": "#/components/schemas/X"}}}
                   for _ in range(1000)]
        x = {"type": "object", "properties": {"k": {"type": "string"}, "g": {"type": "string"}}}
        if drop:
            del x["properties"]["g"]
        paths = {f"/o{i}": {"get": {"responses": {"200": {"description": "ok", "content": {
            "application/json": {"schema": {"allOf": copy.deepcopy(members)}}}}}}}
                 for i in range(200)}
        return make_openapi(paths, components={"schemas": {"X": x}})
    start = time.perf_counter()
    changes = _bi(build(False), build(True))
    assert time.perf_counter() - start < 30  # tetto largo: il comportamento e nelle righe sotto
    assert len([c for c in changes if c["rule"] == "RESPONSE_PROPERTY_REMOVED"]) == 1
    assert len(_users(changes)) == 200 and len(changes) == 201


def test_distinct_allof_product_is_budgeted(monkeypatch):
    monkeypatch.setattr(openapi, "MAX_NODES", 5000)
    members = [{"type": "object", "properties": {"p": {"type": "object", "properties": {
        f"k{i}": {"type": "string"}}}}} for i in range(100)]
    doc = make_openapi({"/a": {"get": {"responses": {"200": {"description": "ok", "content": {
        "application/json": {"schema": {"allOf": members}}}}}}}})
    with pytest.raises(AvtError) as err:
        _bi(doc, copy.deepcopy(doc))
    assert err.value.code == "INPUT_TOO_LARGE"


def test_output_is_capped(project_root, run_script):
    def build(drop):
        paths = {}
        for i in range(1200):
            paths[f"/o{i}"] = {"get": {"responses": {"200": {"description": "ok", "content": {
                "application/json": {"schema": {"type": "object", "properties": {"a": {
                    "type": "string"}}}}}}}}}
        if drop:
            for i in range(1200):
                del paths[f"/o{i}"]["get"]["responses"]["200"]["content"][
                    "application/json"]["schema"]["properties"]["a"]
        return make_openapi(paths)
    _put(project_root, "v1.yaml", build(False))
    _put(project_root, "v2.yaml", build(True))
    code, out = run_script(BREAKING, "--root", str(project_root), "v1.yaml", "v2.yaml")
    assert code == 1 and out["status"] == "fail"
    assert out["changes_total"] == 1200 and len(out["changes"]) == 1000
    assert len(out["details"]) == 1001
    assert out["details"][-1]["message"] == "... altre 200 modifiche omesse"


# ---- fix round 4 (S13: ogni $ref locale e un confine; raccolta limitata) ----
# I tetti di tempo sono larghi (30 s) per non dipendere dal carico; i tempi misurati sono nel report.

MB = 1024 * 1024


def _measure(fn):
    import tracemalloc
    tracemalloc.start()
    start = time.perf_counter()
    try:
        result = fn()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    return result, time.perf_counter() - start, peak


def _outcome(old, new):
    try:
        return openapi.breaking_internal(old, new)
    except AvtError as err:
        return err.code


def _xchain(depth, drop=False):
    x = {f"S{i}": {"type": "object", "properties": {"n": {"$ref": f"#/x-s/S{i + 1}"}}}
         for i in range(depth)}
    x[f"S{depth}"] = {"type": "object", "properties": {} if drop else {"z": {"type": "string"}}}
    doc = make_openapi({"/d": {"get": {"responses": {"200": {"description": "ok", "content": {
        "application/json": {"schema": {"$ref": "#/x-s/S0"}}}}}}}})
    doc["x-s"] = x
    return doc


def test_local_ref_chain_is_a_shared_boundary():
    from avt.options import MAX_NODES, count_nodes
    depth = 19000  # 190041 nodi, sotto il tetto (20000 livelli sono 200041 nodi)
    old = _xchain(depth)
    assert count_nodes(old, MAX_NODES) <= MAX_NODES
    result, elapsed, peak = _measure(lambda: _outcome(old, _xchain(depth)))
    assert result == ([], 0) and elapsed < 30 and peak < 100 * MB
    result, elapsed, peak = _measure(lambda: _outcome(old, _xchain(depth, drop=True)))
    assert elapsed < 30 and peak < 100 * MB
    changes, total = result
    assert [(c["rule"], c["method"], c["path"]) for c in changes] == [
        ("RESPONSE_PROPERTY_REMOVED", "", f"#/x-s/S{depth}"), ("SCHEMA_CHANGED", "GET", "/d")]
    assert total == 2
    assert changes[0]["detail"] == f"z non e piu nella risposta (schema #/x-s/S{depth})"
    assert changes[1]["detail"] == \
        "usa lo schema #/x-s/S0 nella risposta, che ha modifiche incompatibili"


def test_deep_inline_nesting_renders_paths_lazily():
    def deep(depth, leaf):
        schema = {"type": leaf}
        for _ in range(depth):
            schema = {"type": "object", "properties": {"n": schema}}
        return make_openapi({"/d": {"get": {"responses": {"200": {"description": "ok", "content": {
            "application/json": {"schema": schema}}}}}}})
    old = deep(5000, "string")
    result, _elapsed, peak = _measure(lambda: _outcome(old, deep(5000, "string")))
    assert result == ([], 0) and peak < 100 * MB
    result, _elapsed, peak = _measure(lambda: _outcome(old, deep(5000, "integer")))
    changes, total = result
    assert total == 1 and changes[0]["rule"] == "TYPE_CHANGED" and peak < 100 * MB
    detail = changes[0]["detail"]
    assert detail.startswith("200 ….n.n") and detail.endswith(".n.n: string -> integer")
    assert len(detail) <= 1300


def _shared_response(n_ops, n_props, drop=False):
    props = {} if drop else {f"p{i}": {"type": "string"} for i in range(n_props)}
    paths = {f"/o{i}": {"get": {"responses": {"200": {"$ref": "#/components/responses/R"}}}}
             for i in range(n_ops)}
    return make_openapi(paths, components={"responses": {"R": {"description": "ok", "content": {
        "application/json": {"schema": {"type": "object", "properties": props}}}}}})


def test_shared_response_is_reported_once_and_collected_bounded():
    old = _shared_response(300, 3000)
    result, elapsed, _peak = _measure(lambda: _outcome(old, _shared_response(300, 3000)))
    assert result == ([], 0) and elapsed < 30
    result, elapsed, peak = _measure(lambda: _outcome(old, _shared_response(300, 3000, drop=True)))
    changes, total = result
    assert total == 3000 + 300  # una voce per proprieta sul riferimento + un puntatore per operazione
    assert len(changes) == openapi.MAX_CHANGES and peak < 100 * MB and elapsed < 30
    # prima la causa: i rilievi sul riferimento condiviso, una volta sola
    assert {(c["rule"], c["path"]) for c in changes} == {
        ("RESPONSE_PROPERTY_REMOVED", "#/components/responses/R")}
    assert changes[0]["detail"] == "p0 non e piu nella risposta (schema #/components/responses/R)"
    few = _shared_response(3, 2)
    changes, total = openapi.breaking_internal(few, _shared_response(3, 2, drop=True))
    assert total == 2 + 3 and [c["path"] for c in changes if c["rule"] == "SCHEMA_CHANGED"] == [
        "/o0", "/o1", "/o2"]
    assert changes[-1]["detail"] == ("usa lo schema #/components/responses/R nella risposta, "
                                     "che ha modifiche incompatibili")


def test_aliased_inline_schema_is_walked_once_and_budgeted():
    def build(drop):
        props = {} if drop else {f"p{i}": {"type": "string"} for i in range(3000)}
        schema = {"type": "object", "properties": props}  # lo stesso oggetto in ogni operazione
        return make_openapi({f"/o{i}": {"get": {"responses": {"200": {
            "description": "ok", "content": {"application/json": {"schema": schema}}}}}}
            for i in range(300)})
    old = build(False)
    result, elapsed, _peak = _measure(lambda: _outcome(old, build(False)))
    assert result == ([], 0) and elapsed < 30
    result, elapsed, peak = _measure(lambda: _outcome(old, build(True)))
    assert result == "INPUT_TOO_LARGE"  # 900000 rilievi superano il budget, mai una lista intera
    assert peak < 100 * MB and elapsed < 30


def test_many_operations_on_a_large_shared_response_finish():
    from avt.options import MAX_NODES, count_nodes
    old = _shared_response(2000, 20000)
    assert count_nodes(old, MAX_NODES) <= MAX_NODES
    for drop in (False, True):
        start = time.perf_counter()
        result = _outcome(old, _shared_response(2000, 20000, drop=drop))
        assert time.perf_counter() - start < 30
        if result != "INPUT_TOO_LARGE":
            assert result[1] == (20000 + 2000 if drop else 0)


def test_request_and_response_pointers_are_distinct():
    def doc(drop):
        x = {"type": "object", "properties": {"k": {"type": "string"}}}
        if drop:
            x["properties"]["k"]["type"] = "integer"
        return make_openapi({"/a": {"post": {
            "requestBody": {"content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/X"}}}},
            "responses": {"200": {"description": "ok", "content": {"application/json": {
                "schema": {"$ref": "#/components/schemas/X"}}}}}}}},
            components={"schemas": {"X": x}})
    changes, total = openapi.breaking_internal(doc(False), doc(True))
    assert [c["detail"] for c in changes if c["rule"] == "SCHEMA_CHANGED"] == [
        "usa lo schema X nella richiesta, che ha modifiche incompatibili",
        "usa lo schema X nella risposta, che ha modifiche incompatibili"]
    assert [(c["rule"], c["path"]) for c in changes if c["rule"] != "SCHEMA_CHANGED"] == [
        ("TYPE_CHANGED", "#/components/schemas/X")]
    assert total == 3


# ---- fix round 5: uscita limitata in byte ----

BIG = "x" * (1024 * 1024)
CLIPPED = "x" * 199 + "…"  # un nome di 1 MB mostrato con al massimo 200 caratteri


def _get(schema):
    return {"get": {"responses": {"200": {"description": "ok", "content": {
        "application/json": {"schema": schema}}}}}}


def _props200(drop):
    return {} if drop else {f"p{i}": {"type": "string"} for i in range(200)}


def _bytes(changes):
    return len(json.dumps(changes, ensure_ascii=False))


def test_long_property_name_is_truncated():
    def doc(drop, in_component):
        schema = {"type": "object", "properties": {BIG: {
            "type": "object", "properties": _props200(drop)}}}
        if in_component:
            return make_openapi({"/b": _get({"$ref": "#/components/schemas/C"})},
                                components={"schemas": {"C": schema}})
        return make_openapi({"/b": _get(schema)})
    for in_component in (False, True):
        old, new = doc(False, in_component), doc(True, in_component)
        result, elapsed, peak = _measure(lambda: _outcome(old, new))
        changes, total = result
        assert total == 200 + (1 if in_component else 0)  # + il puntatore dell'operazione
        assert peak < 50 * MB and elapsed < 30
        removed = [c for c in changes if c["rule"] == "RESPONSE_PROPERTY_REMOVED"]
        assert len(removed) == 200 and CLIPPED + ".p0 non e piu nella risposta" in removed[0]["detail"]
        assert _bytes(changes) < 200 * 1024


def test_long_ref_label_is_truncated():
    ref = "#/x/" + BIG

    def doc(drop):
        d = make_openapi({"/b": _get({"$ref": ref})})
        d["x"] = {BIG: {"type": "object", "properties": _props200(drop)}}
        return d
    old, new = doc(False), doc(True)
    result, elapsed, peak = _measure(lambda: _outcome(old, new))
    changes, total = result
    assert total == 200 + 1 and peak < 50 * MB and elapsed < 30
    removed = [c for c in changes if c["rule"] == "RESPONSE_PROPERTY_REMOVED"]
    assert len(removed) == 200
    assert removed[0]["path"] == ref[:199] + "…" and removed[0]["detail"].endswith(
        f"(schema {ref[:199]}…)")
    assert _bytes(changes) < 200 * 1024


def test_long_aliased_label_through_load(project_root):
    key = "k" * (2 * 1024 * 1024)

    def text(drop):
        props = ", ".join(f"p{i}: {{type: string}}" for i in range(200))
        ops = "".join(
            f"  /o{i}:\n    get:\n      responses:\n        '200':\n          description: ok\n"
            f"          content:\n            application/json:\n"
            f"              schema: {{$ref: *r}}\n" for i in range(300))
        return (f"openapi: 3.0.3\ninfo: {{title: t, version: '1'}}\n"
                f"x-ref: &r \"#/x/{key}\"\n"
                f"x:\n  ? {key}\n  : {{type: object, properties: {{{'' if drop else props}}}}}\n"
                f"paths:\n{ops}")
    _put(project_root, "v1.yaml", text(False))
    _put(project_root, "v2.yaml", text(True))
    old, new = openapi.load(project_root, "v1.yaml"), openapi.load(project_root, "v2.yaml")
    result, elapsed, peak = _measure(lambda: _outcome(old, new))
    changes, total = result
    assert total == 200 + 300 and len(changes) == 500  # rilievi sul $ref + un puntatore per operazione
    assert peak < 50 * MB and elapsed < 30
    label = f"#/x/{key}"[:199] + "…"
    assert {c["path"] for c in changes if c["rule"] != "SCHEMA_CHANGED"} == {label}
    assert changes[-1]["detail"] == f"usa lo schema {label} nella risposta, che ha modifiche incompatibili"
    assert _bytes(changes) < 512 * 1024


# ---- api-trace.py -------------------------------------------------------------------------

TRACE = "skills/api-design/scripts/api-trace.py"


def _req_block(rid, title="Titolo", interface=None, state="approvato"):
    lines = [f"### {rid} — {title}", "- **Descrizione:** testo."]
    if interface:
        lines.append(f"- **Interfaccia:** {interface}")
    lines.append(f"- **Stato:** {state}")
    return "\n".join(lines) + "\n"


def _trace_files(root, paths, blocks):
    from reqfactory import make_requirements
    _put(root, "c.yaml", make_openapi(paths))
    _put(root, "r.md", make_requirements(reqs=blocks, nfrs=()))


def _trace(root, run_script):
    return run_script(TRACE, "--root", str(root), "--contract", "c.yaml", "--requirements", "r.md")


def test_trace_ok(project_root, run_script):
    _trace_files(project_root, {
        "/ordini/export": {"get": {"x-requirements": ["REQ-0012"], "responses": {}}},
        "/ordini": {"post": {"description": "Crea un ordine (REQ-0010)", "responses": {}}}},
        [_req_block("REQ-0010", interface="API"), _req_block("REQ-0012", interface="API")])
    code, out = _trace(project_root, run_script)
    assert code == 0 and out["status"] == "pass" and out["details"] == []
    assert sorted(out["endpoints"], key=lambda e: e["path"]) == [
        {"method": "POST", "path": "/ordini", "requirements": ["REQ-0010"]},
        {"method": "GET", "path": "/ordini/export", "requirements": ["REQ-0012"]}]


def test_trace_missing(project_root, run_script):
    _trace_files(project_root, {
        "/a": {"get": {"responses": {}}}, "/b": {"get": {"x-requirements": ["REQ-0010"]}}},
        [_req_block("REQ-0010", interface="API"), _req_block("REQ-0013", interface="api, UI"),
         _req_block("REQ-0014", interface="UI"), _req_block("REQ-0016"),
         _req_block("REQ-0015", interface="API", state="rimosso")])
    code, out = _trace(project_root, run_script)
    assert code == 1 and out["status"] == "fail"
    assert [(d["code"], d["where"]) for d in out["details"]] == [
        ("ENDPOINT_WITHOUT_REQ", "GET /a"), ("REQ_WITHOUT_ENDPOINT", "REQ-0013")]


def test_trace_undefined_id(project_root, run_script):
    _trace_files(project_root, {"/a": {"get": {"x-requirements": ["REQ-0099"]}}},
                 [_req_block("REQ-0010", interface="nessuna")])
    code, out = _trace(project_root, run_script)
    assert code == 0 and out["status"] == "pass"
    assert [(d["code"], d["severity"], d["where"]) for d in out["details"]] == [
        ("UNDEFINED_ID", "warning", "GET /a")]
    assert out["endpoints"][0]["requirements"] == ["REQ-0099"]


def test_trace_malformed_x_requirements_never_crashes(project_root, run_script):
    _trace_files(project_root, {
        "/a": {"get": {"x-requirements": "REQ-0010"}},
        "/b": {"get": {"x-requirements": ["REQ-0010", 5, None, {"a": 1}]}},
        "/c": {"get": {"x-requirements": {"k": "REQ-0010"}, "summary": ["x"],
                       "description": 7}}},
        [_req_block("REQ-0010", interface="API")])
    code, out = _trace(project_root, run_script)
    assert code == 1
    by = [(d["code"], d["severity"], d["where"]) for d in out["details"]]
    assert ("CONTRACT_INVALID", "warning", "GET /a") in by
    assert ("CONTRACT_INVALID", "warning", "GET /b") in by
    assert ("CONTRACT_INVALID", "warning", "GET /c") in by
    assert ("ENDPOINT_WITHOUT_REQ", "error", "GET /a") in by
    assert ("ENDPOINT_WITHOUT_REQ", "error", "GET /c") in by
    assert out["endpoints"][1]["requirements"] == ["REQ-0010"]


def test_trace_output_is_bounded(project_root, run_script):
    paths = {f"/p{i}": {"get": {"responses": {}}} for i in range(1200)}
    paths["/many"] = {"get": {"x-requirements": [f"REQ-{n:04d}" for n in range(1, 400)]}}
    _trace_files(project_root, paths, [_req_block("REQ-0001", interface="API")])
    code, out = _trace(project_root, run_script)
    # 1200 errori, 99 UNDEFINED_ID, 1 CONTRACT_INVALID (oltre 100 ID distinti), 1 riepilogo
    assert code == 1 and len(out["details"]) == 1000 + 99 + 1 + 1
    assert "totale 1300, di cui 1200 errori" in out["details"][-1]["message"]
    assert len(out["endpoints"]) == 1000 and out["endpoints_total"] == 1201
    assert "1201)" in out["details"][-1]["message"]
    assert "1200 problemi" in out["summary"]


def test_trace_missing_contract(project_root, run_script):
    _put(project_root, "r.md", "# R\n")
    code, out = run_script(TRACE, "--root", str(project_root), "--contract", "nope.yaml",
                           "--requirements", "r.md")
    assert code != 0 and out["details"][0]["code"].startswith("CONTRACT_")


def test_trace_many_ids_per_operation_are_capped(project_root, run_script):
    _trace_files(project_root, {"/many": {"get": {
        "x-requirements": [f"REQ-{n:04d}" for n in range(1, 400)]}}},
        [_req_block("REQ-0001", interface="API")])
    code, out = _trace(project_root, run_script)
    (many,) = out["endpoints"]
    assert len(many["requirements"]) == 20 and many["requirements_truncated"] is True


def _run_trace_inprocess(project_root):
    """Tempo e dimensione dell'uscita dell'intero comando; il picco di memoria e quello della
    sola `trace` (la lettura del YAML e il tetto di nodi sono del caricamento, non di `trace`)."""
    import tracemalloc
    from avt import requirements
    spec = importlib.util.spec_from_file_location("api_trace_script", PLUGIN_ROOT / TRACE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    args = type("A", (), {"root": str(project_root), "contract": "c.yaml",
                          "requirements": "r.md"})()
    started = time.monotonic()
    result = mod.handler(args)
    size = len(json.dumps(result.to_dict()))
    elapsed = time.monotonic() - started
    doc = openapi.load(project_root, "c.yaml")
    reqs = requirements.load(project_root, "r.md")
    tracemalloc.start()
    openapi.trace_full(doc, reqs)
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert elapsed < 30 and peak < 50_000_000 and size < 1_000_000
    return result


def test_trace_many_operations_sharing_aliased_ids(project_root):
    from reqfactory import make_requirements
    ids = " ".join(f"REQ-{n:04d}" for n in range(1000, 4000))
    body = ["openapi: 3.0.3", "info: {title: t, version: '1'}", "paths:",
            f"  /p0: {{get: {{description: &d '{ids}', responses: {{}}}}}}"]
    body += [f"  /p{i}: {{get: {{description: *d, responses: {{}}}}}}" for i in range(1, 15000)]
    (project_root / "c.yaml").write_text("\n".join(body) + "\n", encoding="utf-8")
    _put(project_root, "r.md", make_requirements(
        reqs=[_req_block("REQ-0001", interface="API")], nfrs=()))
    result = _run_trace_inprocess(project_root)
    assert result.extra["endpoints_total"] == 15000 and len(result.extra["endpoints"]) == 1000
    # solo i primi 100 ID di ogni operazione sono considerati, ciascuno segnalato una volta
    codes = [d.code for d in result.details]
    assert codes.count("UNDEFINED_ID") == 100 and "REQ_WITHOUT_ENDPOINT" in codes
    first = [d for d in result.details if d.code == "UNDEFINED_ID"][0]
    assert "15000 operazioni" in first.message and first.where == "GET /p0"


def test_trace_operations_times_ids_is_bounded():
    import tracemalloc
    from avt import requirements
    from reqfactory import make_requirements
    ids = [f"REQ-{n:04d}" for n in range(1000, 4000)]
    doc = make_openapi({f"/p{i}": {"get": {"x-requirements": ids}} for i in range(300)})
    reqs = requirements.parse_text(make_requirements(
        reqs=[_req_block("REQ-0001", interface="API")], nfrs=()), "r.md")
    tracemalloc.start()
    started = time.monotonic()
    endpoints, details, totals = openapi.trace_full(doc, reqs)
    size = len(json.dumps([endpoints, [d.__dict__ for d in details]]))
    elapsed = time.monotonic() - started
    _cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert elapsed < 30 and peak < 50_000_000 and size < 1_000_000
    undefined = [d for d in details if d.code == "UNDEFINED_ID"]
    assert len(undefined) == 100 and "300 operazioni" in undefined[0].message
    assert len(endpoints) == 300 and totals["operations"] == 300
    assert totals["errors"] == 1  # REQ-0001 non citato


# ---- revisione finale: testo del documento tagliato (alias YAML che amplificano l'uscita) ----

def _size(items):
    return len(json.dumps([d.__dict__ if isinstance(d, openapi.Detail) else d for d in items],
                          ensure_ascii=False))


def _bomb(levels=9):
    node = ["x" * 100] * 10
    for _ in range(levels):
        node = [node] * 10
    return node


def test_param_in_is_type_checked_and_clipped():
    old = make_openapi({"/a": {"get": copy.deepcopy(GOOD_OP)}})
    new = make_openapi({"/a": {"get": copy.deepcopy(GOOD_OP)}})
    new["paths"]["/a"]["get"]["parameters"] = [
        {"name": "q", "in": _bomb(), "required": True},
        {"name": "r", "in": "q" * 300_000, "required": True}]
    (changes, total), elapsed, peak = _measure(lambda: openapi.breaking_internal(old, new))
    assert total == 2 and _size(changes) < 1 * MB and peak < 50 * MB and elapsed < 5


def test_lint_texts_are_clipped():
    big = "#/" + "r" * 250_000
    ext = "http://" + "e" * 250_000
    media = "m" * 250_000
    content = {media: {"schema": {"type": "string"}}}
    paths = {}
    for i in range(1000):
        paths[f"/p{i}"] = {"get": {"operationId": "s" * 250_000, "summary": "x",
                                   "responses": {"200": {"description": "ok", "content": content,
                                                         "x": {"$ref": big}, "y": {"$ref": ext}}}}}
    doc = make_openapi(paths)
    doc["openapi"] = _bomb()
    found, elapsed, peak = _measure(lambda: openapi.lint_internal(doc))
    codes = {d.code for d in found}
    assert {"LINT_ERROR", "LINT_WARNING", "EXAMPLE_MISSING"} <= codes
    assert all(len(d.message) < 1500 and len(d.where or "") < 1500 for d in found)
    assert _size(found) < 5 * MB and peak < 50 * MB and elapsed < 5


def test_deep_ref_where_is_bounded():
    node = {"$ref": "#/nope"}
    for _ in range(20_000):
        node = {"k": node}
    doc = make_openapi({}, deep=node)
    found, elapsed, peak = _measure(lambda: openapi.lint_internal(doc))
    assert [d.code for d in found] == ["LINT_ERROR"]
    assert len(found[0].where) <= 1300 and found[0].where.startswith("…")
    assert elapsed < 5 and peak < 50 * MB


def test_oasdiff_and_spectral_texts_are_clipped():
    long = "t" * 300_000
    changes = openapi.oasdiff_changes(json.dumps(
        [{"level": "ERR", "id": long, "operation": long, "path": long, "text": long}]))
    assert len(json.dumps(changes)) < 5000
    found = openapi.spectral_details(json.dumps(
        [{"severity": 0, "code": long, "message": long, "path": [long] * 1000}]))
    assert len(found[0].message) < 1500 and len(found[0].where) < 1300


def test_trace_repeated_id_does_not_hide_later_ones(project_root, run_script):
    _trace_files(project_root, {"/a": {"get": {
        "x-requirements": ["REQ-0001"] * 300 + ["REQ-0002"]}}},
        [_req_block("REQ-0001", interface="API"), _req_block("REQ-0002", interface="API")])
    code, out = _trace(project_root, run_script)
    assert code == 0 and out["details"] == []
    assert out["endpoints"][0]["requirements"] == ["REQ-0001", "REQ-0002"]


def test_trace_per_operation_cap_warns(project_root, run_script):
    many = [f"REQ-{n:04d}" for n in range(1, 150)]
    _trace_files(project_root, {"/m": {"get": {"x-requirements": many}},
                                "/n": {"get": {"x-requirements": many}}},
                 [_req_block("REQ-0001", interface="API")])
    code, out = _trace(project_root, run_script)
    warn = [d for d in out["details"] if d["code"] == "CONTRACT_INVALID"]
    assert code == 0 and len(warn) == 1 and warn[0]["where"] == "GET /m"
    assert "2 operazioni" in warn[0]["message"]


def test_trace_interface_is_a_token(project_root, run_script):
    _trace_files(project_root, {"/a": {"get": {"x-requirements": ["REQ-0010"]}}},
                 [_req_block("REQ-0010", interface="API"),
                  _req_block("REQ-0011", interface="Rapida, UI"),
                  _req_block("REQ-0012", interface="UI; api")])
    code, out = _trace(project_root, run_script)
    assert code == 1
    assert [(d["code"], d["where"]) for d in out["details"]] == [
        ("REQ_WITHOUT_ENDPOINT", "REQ-0012")]


@pytest.mark.parametrize("line", ['note: "\\UFFFFFFFF"', "n: " + ":".join(["1"] * 300) + ".5"])
def test_load_overflowing_value_is_invalid(project_root, line):
    """Un valore fuori scala (`OverflowError`) e un contratto non valido, non un traceback."""
    _put(project_root, "enorme.yaml", f"openapi: 3.0.3\n{line}\n")
    with pytest.raises(AvtError) as exc:
        openapi.load(project_root, "enorme.yaml")
    assert exc.value.code == "CONTRACT_INVALID"


def test_trace_removed_requirement_warns(project_root, run_script):
    _trace_files(project_root, {"/a": {"get": {"x-requirements": ["REQ-0010", "REQ-0015"]}}},
                 [_req_block("REQ-0010", interface="API"),
                  _req_block("REQ-0015", interface="API", state="rimosso")])
    code, out = _trace(project_root, run_script)
    assert code == 0 and out["status"] == "pass"
    assert [(d["code"], d["severity"], d["where"]) for d in out["details"]] == [
        ("UNDEFINED_ID", "warning", "GET /a")]
    assert out["details"][0]["message"].startswith("REQ-0015 e rimosso")


# ---- media type, enum e tipi in lista in api-breaking ----

def _doc_with(schema, request, media="application/json", components=None):
    content = {m: {"schema": schema} for m in ([media] if isinstance(media, str) else media)}
    op = {"responses": {"200": {"description": "ok"}}}
    if request:
        op["requestBody"] = {"content": content}
    else:
        op["responses"]["200"]["content"] = content
    return make_openapi({"/a": {"post": op}}, components=components)


@pytest.mark.parametrize("request_side,rule,word", [
    (True, "REQUEST_MEDIA_REMOVED", "richiesta"), (False, "RESPONSE_MEDIA_REMOVED", "200")])
def test_removed_media_type(request_side, rule, word):
    both = ["application/json", "text/csv"]
    old = _doc_with({"type": "string"}, request_side, both)
    changes = _bi(old, _doc_with({"type": "string"}, request_side))
    assert _rules(changes) == [(rule, "POST", "/a")]
    assert "text/csv" in changes[0]["detail"] and word in changes[0]["detail"]
    assert _bi(_doc_with({"type": "string"}, request_side), old) == []
    # lo stesso tipo scritto in un altro modo, o un intervallo che lo comprende, non e tolto
    for same in ("Application/JSON", "application/json; charset=utf-8", "application/*", "*/*"):
        assert _bi(_doc_with({"type": "string"}, request_side),
                   _doc_with({"type": "string"}, request_side, same)) == [], same
    changed = _bi(_doc_with({"type": "string"}, request_side),
                  _doc_with({"type": "integer"}, request_side, "application/json; charset=utf-8"))
    assert [c["rule"] for c in changed] == ["TYPE_CHANGED"]


def test_removed_request_body_drops_its_media_types():
    old, new = _doc_with({"type": "string"}, True), _doc_with({"type": "string"}, True)
    del new["paths"]["/a"]["post"]["requestBody"]
    assert _rules(_bi(old, new)) == [("REQUEST_MEDIA_REMOVED", "POST", "/a")]


def test_external_ref_is_not_a_removed_media_type():
    old, new = _doc_with({"type": "string"}, True), _doc_with({"type": "string"}, True)
    new["paths"]["/a"]["post"]["requestBody"] = {"$ref": "altro.yaml#/corpo"}
    assert _bi(old, new) == []
    old, new = _doc_with({"type": "string"}, False), _doc_with({"type": "string"}, False)
    new["paths"]["/a"]["post"]["responses"]["200"] = {"$ref": "altro.yaml#/risposta"}
    assert _bi(old, new) == []


def test_removed_enum_value_in_the_request():
    def schema(*values):
        return {"type": "object", "properties": {"stato": {"type": "string", "enum": list(values)}}}
    old, new = schema("aperto", "chiuso", "sospeso"), schema("aperto", "nuovo")
    changes = _bi(_doc_with(old, True), _doc_with(new, True))
    assert _rules(changes) == [("REQUEST_ENUM_VALUE_REMOVED", "POST", "/a")]
    detail = changes[0]["detail"]
    assert "stato" in detail and "chiuso" in detail and "sospeso" in detail and "nuovo" not in detail
    assert _bi(_doc_with(new, True), _doc_with(schema("aperto", "nuovo", "x"), True)) == []
    assert _bi(_doc_with(old, False), _doc_with(new, False)) == []  # risposta: meno valori e compatibile
    assert _bi(_doc_with(old, True), _doc_with(
        {"type": "object", "properties": {"stato": {"type": "string"}}}, True)) == []
    # valori non scalari o di tipo diverso non fanno fallire il confronto
    odd = _bi(_doc_with({"enum": [1, True, None, {"a": 1}, [1]]}, True),
              _doc_with({"enum": [1.0, None]}, True))
    assert [c["rule"] for c in odd] == ["REQUEST_ENUM_VALUE_REMOVED"] and "True" in odd[0]["detail"]


def test_removed_enum_value_in_a_shared_schema_and_in_allof():
    def doc(values, wrap):
        ref = {"$ref": "#/components/schemas/Stato"}
        return _doc_with({"allOf": [ref]} if wrap else ref, True,
                         components={"schemas": {"Stato": {"type": "string", "enum": values}}})
    changes = _bi(doc(["a", "b"], False), doc(["a"], False))
    assert _rules(changes) == [
        ("REQUEST_ENUM_VALUE_REMOVED", "", "#/components/schemas/Stato"),
        ("SCHEMA_CHANGED", "POST", "/a")]
    changes = _bi(doc(["a", "b"], True), doc(["a"], True))
    assert _rules(changes) == [("REQUEST_ENUM_VALUE_REMOVED", "POST", "/a")]


def test_removed_enum_value_in_a_parameter():
    def doc(schema):
        return make_openapi({"/a": {"get": {
            "parameters": [{"name": "stato", "in": "query", "schema": schema}],
            "responses": {"200": {"description": "ok"}}}}})
    changes = _bi(doc({"type": "string", "enum": ["a", "b"]}), doc({"type": "string", "enum": ["a"]}))
    assert _rules(changes) == [("REQUEST_ENUM_VALUE_REMOVED", "GET", "/a")]
    assert "stato" in changes[0]["detail"] and "b" in changes[0]["detail"]
    lists = [doc({"type": "array", "items": {"type": "string", "enum": v}}) for v in (["a", "b"], ["a"])]
    assert _rules(_bi(*lists)) == [("REQUEST_ENUM_VALUE_REMOVED", "GET", "/a")]


@pytest.mark.parametrize("old,new,in_request,in_response", [
    (["string", "null"], ["string"], True, False),
    ("string", ["string", "null"], False, True),
    (["string", "null"], ["null", "string"], False, False),
    ("string", ["string"], False, False),
    (["string"], ["integer"], True, True),
    ("string", "integer", True, True),
    (["string", {"a": 1}, 5], ["string"], False, False),
])
def test_types_written_as_a_list(old, new, in_request, in_response):
    for request_side, breaks in ((True, in_request), (False, in_response)):
        changes = _bi(_doc_with({"type": old}, request_side), _doc_with({"type": new}, request_side))
        assert [c["rule"] for c in changes] == (["TYPE_CHANGED"] if breaks else [])
    params = [make_openapi({"/a": {"get": {"parameters": [
        {"name": "q", "in": "query", "schema": {"type": t}}], "responses": {}}}}) for t in (old, new)]
    assert [c["rule"] for c in _bi(*params)] == (["TYPE_CHANGED"] if in_request else [])


def test_type_list_detail_and_nullable_upgrade():
    changes = _bi(_doc_with({"type": ["string", "null"]}, True), _doc_with({"type": "string"}, True))
    assert "string|null -> string" in changes[0]["detail"]
    # `nullable: true` (3.0) e `[string, "null"]` (3.1) dicono la stessa cosa
    old, new = {"type": "string", "nullable": True}, {"type": ["string", "null"]}
    for request_side in (True, False):
        assert _bi(_doc_with(old, request_side), _doc_with(new, request_side)) == []


def test_type_list_still_compares_the_common_part():
    old = {"type": ["object", "null"], "properties": {"a": {"type": "string"}}}
    changes = _bi(_doc_with(old, False), _doc_with({"type": "object", "properties": {}}, False))
    assert [c["rule"] for c in changes] == ["RESPONSE_PROPERTY_REMOVED"]


def test_large_enums_and_many_media_types_are_bounded():
    def doc(drop):
        values = [f"v{i}" for i in range(20000 - drop)]
        content = {f"application/x{i}": {"schema": {"$ref": "#/components/schemas/E"}}
                   for i in range(200 - drop)}
        return make_openapi(
            {f"/o{i}": {"post": {
                "parameters": [{"name": "e", "in": "query",
                                "schema": {"$ref": "#/components/schemas/E"}}],
                "requestBody": {"$ref": "#/components/requestBodies/B"},
                "responses": {"200": {"description": "ok"}}}} for i in range(300)},
            components={"schemas": {"E": {"type": "string", "enum": values}},
                        "requestBodies": {"B": {"content": content}}})
    start = time.perf_counter()
    changes, total = openapi.breaking_internal(doc(0), doc(100))
    assert time.perf_counter() - start < 30
    assert total == 300 * 100 + 1 + 300 and len(changes) == openapi.MAX_CHANGES
    assert _bytes(changes) < 1024 * 1024


def test_media_ranges_and_empty_media_entries():
    schema = {"type": "string"}
    # una risposta che precisa un intervallo e compatibile, una richiesta no
    assert _bi(_doc_with(schema, False, "*/*"), _doc_with(schema, False)) == []
    assert _bi(_doc_with(schema, False, "application/*"), _doc_with(schema, False)) == []
    assert _rules(_bi(_doc_with(schema, False, "text/*"), _doc_with(schema, False))) == [
        ("RESPONSE_MEDIA_REMOVED", "POST", "/a")]
    assert _rules(_bi(_doc_with(schema, True, "*/*"), _doc_with(schema, True))) == [
        ("REQUEST_MEDIA_REMOVED", "POST", "/a")]
    # un media type senza contenuto (`application/json:`) c'e ancora
    empty = _doc_with(schema, False)
    empty["paths"]["/a"]["post"]["responses"]["200"]["content"]["application/json"] = None
    assert _bi(_doc_with(schema, False), empty) == []
    assert len(_bi(empty, make_openapi({"/a": {"post": {"responses": {"200": {}}}}}))) == 1
