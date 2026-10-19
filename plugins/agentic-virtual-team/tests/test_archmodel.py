import pytest

from avt import archmodel

SCRIPT = "skills/architecture-design/scripts/arch-model-validate.py"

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
