"""Rilievi della revisione finale del gruppo 2A: proprieta che attraversano piu moduli."""

import json

import pytest

from avt import acceptance, authz, checks_target, contracttest, e2e, junit, messages, sast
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
