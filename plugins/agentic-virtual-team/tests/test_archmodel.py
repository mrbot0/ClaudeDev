import pytest
from reqfactory import EXAMPLE_NFR, EXAMPLE_REQ, make_requirements, write_requirements

from avt import archmodel, requirements

SCRIPT = "skills/architecture-design/scripts/arch-model-validate.py"
TRACE = "skills/architecture-design/scripts/trace-matrix.py"

MERMAID = '''C4Container
    title Ordini (v1) "bozza
    %% commento
    Person(admin, "Amministratore")
    System_Boundary(s, "Ordini")
    {
        Container(api, "API", "FastAPI", "Ordini ed export REQ-0012", $tags="pii,hot_path")
        ContainerDb(db, "DB", "PostgreSQL")
    }
    System_Ext(mail, "Posta")
    Rel(admin, api, "usa")
    Rel(api, db, "legge")
    UpdateElementStyle(api, $bgColor="red")
'''

DSL = '''workspace {
    model {
        u = person "Utente"
        s = softwareSystem "Ordini" {
            api = container "API" "Export REQ-0012" "FastAPI" {
                tags "pii"
            }
        }
        u -> api "usa"
    }
    views {
        systemContext s {
            include *
        }
    }
}
'''


def codes(model):
    return [d.code for d in archmodel.check(model)]


def test_mermaid_c4():
    m = archmodel.parse_text(MERMAID, "mermaid", "m.mmd")
    assert set(m.elements) == {"admin", "s", "api", "db", "mail"}
    assert m.elements["s"].kind == "system"
    api = m.elements["api"]
    assert api.parent == "s" and api.kind == "container"
    assert api.tags == ["pii", "hot_path"] and api.requirements == ["REQ-0012"]
    assert m.elements["mail"].external is True and m.elements["admin"].external is False
    assert m.elements["db"].parent == "s" and m.elements["mail"].parent is None
    assert len(m.relations) == 2
    assert archmodel.check(m) == []


def test_structurizr():
    m = archmodel.parse_text(DSL, "structurizr", "m.dsl")
    assert set(m.elements) == {"u", "s", "api"}
    api = m.elements["api"]
    assert api.kind == "container" and api.parent == "s" and api.tags == ["pii"]
    assert api.requirements == ["REQ-0012"] and len(m.relations) == 1
    assert archmodel.check(m) == []


def test_structurizr_one_line_and_semicolons():
    m = archmodel.parse_text('workspace { model { u = person "U" ; s = softwareSystem "S" { '
                             'a = container "A" { tags "x" } } u -> a } }', "structurizr", "m.dsl")
    assert set(m.elements) == {"u", "s", "a"} and m.elements["a"].parent == "s"
    assert m.elements["a"].tags == ["x"] and len(m.relations) == 1 and archmodel.check(m) == []


def test_problems():
    undefined = archmodel.parse_text('C4Context\nPerson(admin, "A")\nRel(admin, ghost, "x")\n',
                                     "mermaid", "m.mmd")
    d = archmodel.check(undefined)
    assert [x.code for x in d] == ["ELEMENT_UNDEFINED"] and d[0].where == "m.mmd:3"
    dup = archmodel.parse_text('C4Container\nContainer(api, "A")\nContainer(api, "B")\n',
                               "mermaid", "m.mmd")
    d = archmodel.check(dup)
    assert [x.code for x in d] == ["ELEMENT_DUPLICATE"] and d[0].where == "m.mmd:3"
    assert dup.elements["api"].label == "A"
    unclosed = archmodel.parse_text('C4Container\nContainer(api, "A"\n', "mermaid", "m.mmd")
    d = archmodel.check(unclosed)
    assert d[0].code == "PARSE_ERROR" and d[0].where == "m.mmd:2"
    assert set(codes(archmodel.parse_text('C4Container\nContainer(api, "A)\n', "mermaid", "m"))) == {"PARSE_ERROR"}
    assert codes(archmodel.parse_text('Container(api, "A")\n', "mermaid", "m")) == ["PARSE_ERROR"]
    assert codes(archmodel.parse_text("", "mermaid", "m")) == ["PARSE_ERROR"]
    assert codes(archmodel.parse_text('C4Context\nFoo(a, "b")\n', "mermaid", "m")) == ["PARSE_ERROR"]
    extra = archmodel.parse_text('workspace {\n model {\n }\n }\n}\n', "structurizr", "m.dsl")
    d = archmodel.check(extra)
    assert [x.code for x in d] == ["PARSE_ERROR"] and d[0].where == "m.dsl:5"
    open_ = archmodel.parse_text('workspace {\n model {\n', "structurizr", "m.dsl")
    assert sorted(x.where for x in archmodel.check(open_)) == ["m.dsl:1", "m.dsl:2"]


def test_comments_and_styles_ignored():
    text = ('C4Context\n%% Rel(zz, yy, "x")\nPerson(a, "A")\nUpdateRelStyle(a, a, $textColor="red")\n'
            'UpdateLayoutConfig($c4ShapeInRow="3")\n')
    assert archmodel.check(archmodel.parse_text(text, "mermaid", "m")) == []
    dsl = ('// c\n# c\n/* Rel x -> y\n multi */\nworkspace {\n model {\n a = person "A"\n }\n'
           ' views { styles { element "Person" { shape person } } }\n}\n')
    m = archmodel.parse_text(dsl, "structurizr", "m.dsl")
    assert set(m.elements) == {"a"} and archmodel.check(m) == []
    assert codes(archmodel.parse_text("workspace {\n /* aperto\n}\n", "structurizr", "m")) != []


def test_deep_nesting():
    n = 2000
    opened = "".join(f'System_Boundary(s{i}, "S{i}") {{\n' for i in range(n))
    text = "C4Context\n" + opened + 'Person(p, "P")\n' + "}\n" * n
    m = archmodel.parse_text(text, "mermaid", "m.mmd")
    assert archmodel.check(m) == [] and m.elements["p"].parent == f"s{n - 1}"
    m = archmodel.parse_text("C4Context\n" + opened, "mermaid", "m.mmd")
    assert {d.code for d in archmodel.check(m)} == {"PARSE_ERROR"}
    dsl = "".join(f's{i} = softwareSystem "S" {{\n' for i in range(n)) + "}\n" * n
    assert archmodel.check(archmodel.parse_text(dsl, "structurizr", "m.dsl")) == []


def test_load_errors(tmp_path):
    with pytest.raises(archmodel.AvtError) as exc:
        archmodel.load(tmp_path, "assente.mmd")
    assert exc.value.code == "MODEL_NOT_FOUND"
    (tmp_path / "big.mmd").write_bytes(b"x" * (archmodel.MAX_INPUT_BYTES + 1))
    with pytest.raises(archmodel.AvtError) as exc:
        archmodel.load(tmp_path, "big.mmd")
    assert exc.value.code == "INPUT_TOO_LARGE"
    (tmp_path / "bad.mmd").write_bytes(b"\xff\xfe\x00\x80")
    with pytest.raises(archmodel.AvtError) as exc:
        archmodel.load(tmp_path, "bad.mmd")
    assert exc.value.code == "MODEL_UNREADABLE"


def test_cli_validate(run_script, project_root):
    (project_root / "modello.mmd").write_text(MERMAID, encoding="utf-8")
    code, out = run_script(SCRIPT, "--root", str(project_root), "modello.mmd")
    assert code == 0 and out["status"] == "pass"
    assert out["format"] == "mermaid" and out["elements"] == 5 and out["relations"] == 2
    (project_root / "modello.txt").write_text("x", encoding="utf-8")
    code, out = run_script(SCRIPT, "--root", str(project_root), "modello.txt")
    assert code == 1 and out["details"][0]["code"] == "PARSE_ERROR"
    code, out = run_script(SCRIPT, "--root", str(project_root), "assente.mmd")
    assert code == 1 and out["details"][0]["code"] == "MODEL_NOT_FOUND"
    (project_root / "g.mmd").write_text('C4Context\nRel(a, b, "x")\n', encoding="utf-8")
    code, out = run_script(SCRIPT, "--root", str(project_root), "g.mmd")
    assert code == 1 and {d["code"] for d in out["details"]} == {"ELEMENT_UNDEFINED"}


def test_dsl_relationship_block_does_not_touch_elements():
    text = ('workspace {\n model {\n  u = person "U"\n  s = softwareSystem "S" {\n   tags "a"\n'
            '   g = container "G"\n  }\n  u -> s "x" {\n   tags "t"\n   description "REQ-0001"\n  }\n'
            '  group "gr" {\n   tags "zz"\n  }\n }\n}\n')
    m = archmodel.parse_text(text, "structurizr", "m.dsl")
    assert archmodel.check(m) == [] and len(m.relations) == 1
    assert m.elements["s"].tags == ["a"] and m.elements["s"].requirements == []
    assert m.elements["u"].tags == []


def test_dsl_duplicate_block_does_not_mutate_first():
    text = 'workspace { model { a = person "A" { tags "x" }\n a = person "B" { tags "y" } } }'
    m = archmodel.parse_text(text, "structurizr", "m.dsl")
    assert m.elements["a"].tags == ["x"] and codes(m) == ["ELEMENT_DUPLICATE"]


def test_dsl_inline_styles_with_colour():
    text = ('workspace { model { a = person "A" }\n views{styles{ element "P" { background #08427b } }}'
            ' }\n  # commento\n')
    m = archmodel.parse_text(text, "structurizr", "m.dsl")
    assert archmodel.check(m) == [] and set(m.elements) == {"a"}


def test_generic_boundary():
    ok = 'C4Context\nEnterprise_Boundary(e, "E") {\n Person(p, "P")\n}\nRel(p, e, "x")\n'
    m = archmodel.parse_text(ok, "mermaid", "m.mmd")
    assert archmodel.check(m) == [] and m.elements["p"].parent is None
    dup = 'C4Context\nBoundary(e, "E") {\n}\nBoundary(e, "F") {\n}\nPerson(e, "P")\n'
    d = archmodel.check(archmodel.parse_text(dup, "mermaid", "m.mmd"))
    assert [x.code for x in d] == ["ELEMENT_DUPLICATE"] * 2


def test_crlf_and_bom():
    text = "\ufeff" + MERMAID.replace("\n", "\r\n")
    m = archmodel.parse_text(text, "mermaid", "m.mmd")
    assert archmodel.check(m) == [] and len(m.elements) == 5
    d = DSL.replace("\n", "\r\n")
    assert archmodel.check(archmodel.parse_text("\ufeff" + d, "structurizr", "m.dsl")) == []


def test_problem_cap():
    text = "C4Context\n" + "Foo(a)\n" * 500
    m = archmodel.parse_text(text, "mermaid", "m.mmd")
    assert len(m.problems) == 101 and "400" in m.problems[-1].message


REQ13 = EXAMPLE_REQ.replace("REQ-0012", "REQ-0013").replace("Esportazione", "Importazione")
REQ14 = EXAMPLE_REQ.replace("REQ-0012", "REQ-0014").replace("approvato  ", "rimosso  ").replace(
    "Esportazione", "Archiviazione")
TRACE_DOC = requirements.parse_text(make_requirements((EXAMPLE_REQ, REQ13, REQ14), (EXAMPLE_NFR,)), "r.md")
TRACE_OK_DOC = requirements.parse_text(make_requirements((EXAMPLE_REQ,), (EXAMPLE_NFR,)), "r.md")


def trace(doc, text, fmt="mermaid"):
    matrix, details = archmodel.trace(doc, archmodel.parse_text(text, fmt, "m.mmd"))
    return matrix, [(d.code, d.where) for d in details]


def test_trace_ok():
    text = ('C4Container\nContainer(api, "API", "Py", "Ordini REQ-0012")\n'
            'ContainerDb(db, "DB", "PG", "Tempi", $tags="NFR-0004")\n')
    matrix, details = trace(TRACE_OK_DOC, text)
    assert matrix == {"NFR-0004": ["db"], "REQ-0012": ["api"]} and details == []


def test_trace_uncovered_and_orphan():
    text = ('C4Container\nPerson(u, "U")\nSystem_Ext(x, "X")\n'
            'Container(api, "API", "Py", "REQ-0012 NFR-0004")\nContainer(cache, "Cache", "Redis")\n')
    matrix, details = trace(TRACE_DOC, text)
    assert matrix == {"NFR-0004": ["api"], "REQ-0012": ["api"]}
    assert details == [("REQ_UNCOVERED", "REQ-0013"), ("COMPONENT_ORPHAN", "cache")]


def test_trace_parent_not_orphan():
    text = ('C4Component\nContainer_Boundary(api, "API") {\n Boundary(g, "G") {\n'
            '  Component(export, "Export", "Py", "REQ-0012")\n }\n}\n')
    matrix, details = trace(TRACE_OK_DOC, text)
    assert matrix == {"REQ-0012": ["export"]}
    assert details == [("REQ_UNCOVERED", "NFR-0004")]
    empty = 'C4Component\nContainer_Boundary(api, "API") {\n Component(export, "Export", "Py")\n}\n'
    orphans = [w for c, w in trace(TRACE_OK_DOC, empty)[1] if c == "COMPONENT_ORPHAN"]
    assert orphans == ["export", "api"] or sorted(orphans) == ["api", "export"]


def test_trace_context_only():
    text = ('C4Context\nPerson(u, "U")\nSystem(s, "Ordini", "REQ-0012 NFR-0004")\n'
            'System_Ext(e, "E")\nRel(u, s, "usa")\n')
    matrix, details = trace(TRACE_OK_DOC, text)
    assert matrix == {"NFR-0004": ["s"], "REQ-0012": ["s"]} and details == []
    model = archmodel.parse_text(text, "mermaid", "m")
    assert [c.alias for c in archmodel.components(model)] == ["s"]


def test_trace_model_with_parse_errors():
    matrix, details = trace(TRACE_OK_DOC, 'C4Container\nContainer(api, "A"\n')
    assert matrix == {} and [c for c, _ in details] == ["PARSE_ERROR"]


def test_trace_duplicates_reported_matrix_kept():
    text = ('C4Container\nContainer(api, "A", "x", "REQ-0012 NFR-0004")\nContainer(api, "B")\n'
            'Rel(api, ghost, "x")\n')
    matrix, details = trace(TRACE_OK_DOC, text)
    assert matrix == {"NFR-0004": ["api"], "REQ-0012": ["api"]}
    assert sorted(c for c, _ in details) == ["ELEMENT_DUPLICATE", "ELEMENT_UNDEFINED"]


def test_cli_trace(run_script, project_root):
    write_requirements(project_root, make_requirements((EXAMPLE_REQ, REQ13), (EXAMPLE_NFR,)), "r.md")
    req = ".team-memory/progetto/requisiti/r.md"
    (project_root / "m.mmd").write_text(
        'C4Container\nContainer(api, "API", "Py", "REQ-0012")\nContainer(c, "C")\n', encoding="utf-8")
    base = [TRACE, "--root", str(project_root), "--requirements"]
    code, out = run_script(*base, req, "--model", "m.mmd")
    assert code == 1 and out["matrix"] == {"REQ-0012": ["api"]}
    assert out["uncovered"] == ["REQ-0013", "NFR-0004"] and out["orphans"] == ["c"]
    code, out = run_script(*base, "assente.md", "--model", "m.mmd")
    assert code == 1 and out["details"][0]["code"] == "REQUIREMENTS_NOT_FOUND"
    code, out = run_script(*base, req, "--model", "assente.mmd")
    assert code == 1 and out["details"][0]["code"] == "MODEL_NOT_FOUND"
    (project_root / "bad.mmd").write_text("C4Context\nFoo(", encoding="utf-8")
    code, out = run_script(*base, req, "--model", "bad.mmd")
    assert code == 1 and out["matrix"] == {} and out["details"][0]["code"] == "PARSE_ERROR"
    (project_root / "ok.mmd").write_text(
        'C4Container\nContainer(a, "A", "x", "REQ-0012 REQ-0013 NFR-0004")\n', encoding="utf-8")
    code, out = run_script(*base, req, "--model", "ok.mmd")
    assert code == 0 and out["status"] == "pass" and out["uncovered"] == [] and out["orphans"] == []


# ---- revisione finale ----

def _timed(fn):
    import time
    start = time.perf_counter()
    result = fn()
    return result, time.perf_counter() - start


def test_trace_many_components_is_linear():
    text = "C4Container\n" + "".join(f'Container(c{i}, "C", "x", "REQ-0012 NFR-0004")\n'
                                     for i in range(80_000))
    model = archmodel.parse_text(text, "mermaid", "m.mmd")
    (matrix, details), elapsed = _timed(lambda: archmodel.trace(TRACE_OK_DOC, model))
    assert elapsed < 5 and details == []
    assert len(matrix["REQ-0012"]) == 80_000 and matrix["REQ-0012"] == sorted(matrix["REQ-0012"])


@pytest.mark.parametrize("depth, leaves", [(40, 40_000), (20_000, 1)])
def test_trace_deep_nesting_is_linear(depth, leaves):
    # ogni confine cita un requisito: prima si risaliva la catena da ognuno (tempo quadratico)
    opening = "".join(f'Container_Boundary(b{i}, "B REQ-0012") {{\n' for i in range(depth))
    body = "".join(f'Component(k{i}, "K", "x", "REQ-0012 NFR-0004")\n' for i in range(leaves))
    model = archmodel.parse_text("C4Component\n" + opening + body + "}\n" * depth, "mermaid", "m")
    assert model.problems == []
    (matrix, details), elapsed = _timed(lambda: archmodel.trace(TRACE_OK_DOC, model))
    assert elapsed < 5 and details == []


def test_dsl_element_name_is_scanned():
    text = 'workspace {\n model {\n  api = container "API REQ-0012"\n }\n}\n'
    model = archmodel.parse_text(text, "structurizr", "m.dsl")
    assert model.elements["api"].requirements == ["REQ-0012"]


def test_trace_undefined_or_removed_ids_warn():
    removed = EXAMPLE_REQ.replace("REQ-0012", "REQ-0020").replace("approvato", "rimosso")
    doc = requirements.parse_text(make_requirements((EXAMPLE_REQ, removed), (EXAMPLE_NFR,)), "r")
    text = ('C4Container\nContainer(api, "API", "Py", "REQ-0012 NFR-0004")\n'
            'Container(x, "X", "Py", "REQ-0099")\nContainer(y, "Y", "Py", "REQ-0020 REQ-0099")\n')
    matrix, details = trace(doc, text)
    assert matrix == {"NFR-0004": ["api"], "REQ-0012": ["api"]}
    assert details == [("UNDEFINED_ID", "x"), ("UNDEFINED_ID", "y")]


def test_cli_trace_warning_only_passes(run_script, project_root):
    write_requirements(project_root, make_requirements((EXAMPLE_REQ,), (EXAMPLE_NFR,)), "r.md")
    (project_root / "m.mmd").write_text(
        'C4Container\nContainer(a, "A", "x", "REQ-0012 NFR-0004")\nContainer(b, "B", "x", "REQ-0999")\n',
        encoding="utf-8")
    code, out = run_script(TRACE, "--root", str(project_root), "--requirements",
                           ".team-memory/progetto/requisiti/r.md", "--model", "m.mmd")
    assert code == 0 and [d["code"] for d in out["details"]] == ["UNDEFINED_ID"]


def test_cli_validate_details_are_capped(run_script, project_root):
    (project_root / "m.mmd").write_text(
        "C4Container\n" + "".join(f'Rel(a{i}, b{i}, "x")\n' for i in range(2500)), encoding="utf-8")
    code, out = run_script(SCRIPT, "--root", str(project_root), "m.mmd")
    assert code == 1 and len(out["details"]) == 1001 and out["summary"].startswith("5000 ")
    assert out["details"][-1]["code"] == "DETAILS_TRUNCATED" and "su 5000" in out["details"][-1]["message"]


def test_structurizr_many_tags_and_requirements_linear():
    import time
    tags = ",".join(f"t{i}" for i in range(100_000))
    # gli ID sono a 4 cifre: 10000 REQ + 10000 NFR sono tutti gli ID distinti possibili
    ids = [f"{p}-{i:04d}" for p in ("REQ", "NFR") for i in range(10_000)]
    reqs = " ".join(ids * 3)
    dsl = ('workspace {\n model {\n  s = softwareSystem "S" {\n   tags "' + tags + '"\n'
           '   description "' + reqs + '"\n  }\n }\n}\n')
    start = time.monotonic()
    m = archmodel.parse_text(dsl, "structurizr", "m.dsl")
    assert time.monotonic() - start < 30
    el = m.elements["s"]
    assert el.tags == [f"t{i}" for i in range(100_000)]
    assert el.requirements == ids
