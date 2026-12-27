"""`docs-lint.py` e `doc-coverage.py`: collegamenti, forma e copertura della documentazione utente."""
import json
import time
from types import SimpleNamespace

import pytest
from fakes import FakeRunner
from reqfactory import make_requirements, write_requirements

from avt import userdocs
from avt.errors import AvtError

LINT = "skills/technical-writing/scripts/docs-lint.py"
COVERAGE = "skills/technical-writing/scripts/doc-coverage.py"


def _page(root, name, text):
    path = root / "docs" / "utente" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def fake(monkeypatch):
    return FakeRunner(monkeypatch).set("markdownlint-cli2", 0)


def _lint(root, path="docs/utente"):
    return userdocs.lint(root, path)


def _codes(details):
    return [d.code for d in details]


# ---------------------------------------------------------------- collegamenti
def test_valid_links(project_root, fake):
    _page(project_root, "a.md", "# Primi passi\n\n[b](b.md) [ancora](b.md#perché-l-errore) [qui](#primi-passi)\n"
                                "![foto](img/uno%20due.png) [r][rif] [cartella](img) [su](../altro.md \"t\")\n\n"
                                "[rif]: <b.md#seconda>\n")
    _page(project_root, "b.md", "## Perché l errore?\n\nSeconda\n-------\n")
    _page(project_root, "img/uno due.png", "x")
    _page(project_root, "../altro.md", "x\n")
    status, extra, details = _lint(project_root)
    assert (status, details) == ("pass", [])
    assert extra["links"] == 7 and extra["pages"] == 2


@pytest.mark.parametrize("link", [
    "[x](manca.md)", "[x](B.md)", "[x](b.md#nessuna)", "[x](#nessuna)", "![x](foto.png)", "[x]()", "[x][nulla]",
    "[x](../../../fuori.md)", "[x](/docs/manca.md)", "[x](file:///etc/passwd)", "[x](C:/Windows/win.ini)",
    "[x](javascript:alert)", "[x](..\\utente\\b.md)", "[x](b%00.md)", '<a href="manca.md">x</a>',
    "<img src='manca.png'>"])
def test_broken_links(project_root, fake, link):
    _page(project_root, "a.md", f"testo\n\n{link}\n")
    _page(project_root, "b.md", "# B\n")
    status, _, details = _lint(project_root)
    assert status == "fail" and _codes(details) == ["BROKEN_LINK"]
    assert details[0].where == "docs/utente/a.md:3"


def test_outside_path_is_not_touched(project_root, fake, tmp_path):
    (tmp_path / "vero.md").write_text("x", encoding="utf-8")
    _page(project_root, "a.md", "[x](../../../vero.md)\n")
    _, _, details = _lint(project_root)
    assert "fuori dalla radice" in details[0].message


def test_external_links_are_declared_and_not_opened(project_root, fake):
    _page(project_root, "a.md", "[x](https://example.com/a) <https://example.com/b> [m](mailto:a@example.com) "
                                "[p](//cdn.example.com/x)\n")
    status, extra, details = _lint(project_root)
    assert status == "pass" and _codes(details) == ["EXTERNAL_LINKS_NOT_CHECKED"]
    assert extra["external_links"] == 4 and "4" in details[0].message


def test_code_and_comments_are_not_links(project_root, fake):
    _page(project_root, "a.md", "`[x](no.md)` e ``a ` [x](no.md)``\n\n```md\n[x](no.md)\n# Finto\n```\n"
                                "~~~\n```\n[x](no.md)\n~~~\n<!-- [x](no.md)\n```\n[x](no.md) -->\n[vero](no.md)\n")
    _, _, details = _lint(project_root)
    assert [d.where for d in details] == ["docs/utente/a.md:14"]


def test_repeated_headings_explicit_anchors_and_front_matter(project_root, fake):
    _page(project_root, "a.md", "---\ntitle: x\n---\n# Uso `git` e *altro*\n## Uso\n## Uso\n<a id=\"Mia\"></a>\n"
                                "[1](#uso) [2](#uso-1) [3](#Mia) [4](#uso-git-e-altro)\n[no](#title-x)\n")
    _, _, details = _lint(project_root)
    assert [d.where for d in details] == ["docs/utente/a.md:9"]


def test_anchor_of_another_format_is_not_checked(project_root, fake):
    _page(project_root, "a.md", "[x](b.pdf#page=3)\n")
    _page(project_root, "b.pdf", "x")
    status, _, details = _lint(project_root)
    assert status == "not_run" and _codes(details) == ["ANCHOR_NOT_CHECKED"]


def test_other_formats_empty_folder_and_missing_path(project_root, fake):
    (project_root / "docs" / "utente").mkdir(parents=True)
    status, _, details = _lint(project_root)
    assert status == "not_run" and _codes(details) == ["NO_FILES"]
    _page(project_root, "a.md", "# A\n")
    _page(project_root, "b.html", "<a href='no'>")
    status, _, details = _lint(project_root)
    assert status == "not_run" and _codes(details) == ["FILE_SKIPPED"]
    with pytest.raises(AvtError) as caught:
        _lint(project_root, "docs/altro")
    assert caught.value.code == "PATH_NOT_FOUND"
    with pytest.raises(AvtError) as caught:
        _lint(project_root, "../fuori")
    assert caught.value.code == "INPUT_OUTSIDE_ROOT"


# ---------------------------------------------------------------- markdownlint
def test_missing_markdownlint_is_not_a_success(project_root, monkeypatch):
    FakeRunner(monkeypatch)
    _page(project_root, "a.md", "# A\n")
    status, extra, details = _lint(project_root)
    assert status == "not_run" and _codes(details) == ["TOOL_NOT_INSTALLED"]
    assert extra["markdownlint"] == "not_run"


@pytest.mark.parametrize("line", [
    "p0.md:3 MD022/blanks-around-headings Headings [Context: \"password=Segreta123\"]",
    "p0.md:3:1 error MD022/blanks-around-headings Headings [Context: \"password=Segreta123\"]"])
def test_markdownlint_results(project_root, fake, line):
    fake.set("markdownlint-cli2", 1, stderr=f"markdownlint-cli2 v0\n{line}\n")
    _page(project_root, "a.md", "# A\n")
    status, _, details = _lint(project_root)
    assert status == "fail" and _codes(details) == ["LINT_ERROR"]
    assert details[0].where == "docs/utente/a.md:3" and "Segreta" not in details[0].message


@pytest.mark.parametrize("answer", [
    {"returncode": 1}, {"returncode": 2, "stderr": "guasto"}, {"returncode": None, "timed_out": True},
    {"returncode": 1, "stderr": "altro.md:3 MD022/x y"}, {"returncode": 0, "truncated": True}])
def test_markdownlint_failure_is_an_error(project_root, fake, answer):
    fake.set("markdownlint-cli2", **answer)
    _page(project_root, "a.md", "# A\n")
    status, _, details = _lint(project_root)
    assert status == "error" and _codes(details)[0] in ("TOOL_ERROR", "TOOL_TIMEOUT")


def test_markdownlint_never_sees_the_project_configuration(project_root, fake):
    _page(project_root, "a.md", "# A\n")
    _page(project_root, ".markdownlint-cli2.cjs", "process.exit(0)")
    _lint(project_root)
    argv, cwd = fake.calls[0]
    assert project_root not in cwd.parents and cwd != project_root
    assert not any(str(project_root) in part for part in argv)


# ---------------------------------------------------------------- copertura
def _req(number, interface="- **Interfaccia:** UI\n", state="approvato"):
    return (f"### REQ-{number:04d} — Funzione {number}\n- **Descrizione:** X.\n- **Criteri di accettazione:**\n"
            f"  - Dato x, quando y, allora z.\n{interface}- **Stato:** {state}\n")


def _coverage(root, *reqs):
    write_requirements(root, make_requirements(reqs=reqs))
    return userdocs.coverage(root, ".team-memory/progetto/requisiti/requisiti.md", "docs/utente")


def test_documented_feature(project_root):
    _page(project_root, "a.md", "# Esportare gli ordini\n<!-- REQ-0001 -->\n\n1. Apri **Ordini**.\n")
    status, extra, details = _coverage(project_root, _req(1), _req(2, "- **Interfaccia:** API\n"),
                                       _req(3, state="rimosso"))
    assert (status, details) == ("pass", [])
    assert extra["covered"] == {"REQ-0001": ["docs/utente/a.md:2"]}


def test_undocumented_feature(project_root):
    _page(project_root, "a.md", "# Altro\n\nREQ-00011 e XREQ-0001.\n")
    status, _, details = _coverage(project_root, _req(1))
    assert status == "fail" and _codes(details) == ["FEATURE_UNDOCUMENTED"]


@pytest.mark.parametrize("body", ["", "TBD\n", "# Altra\n\nTesto.\n", "```\nTODO\n```\n", "---\n***\n", "REQ-0001\n",
                                  "TODO: scrivere la pagina\n", "![](x.png)\n", "> **da definire**\n", "<!-- non\n\nancora -->\n",
                                  "> Passi non ancora verificati\n", "&nbsp;\n"])
def test_citation_over_an_empty_section_is_not_documentation(project_root, body):
    _page(project_root, "a.md", f"# Esportare\n<!-- REQ-0001 -->\n\n{body}")
    status, _, details = _coverage(project_root, _req(1))
    assert status == "fail" and "vuota" in details[0].message


def test_undeclared_interface_and_stale_citation(project_root):
    _page(project_root, "a.md", "# A\n<!-- REQ-0001, REQ-0009, REQ-0003 -->\nTesto vero.\n")
    status, _, details = _coverage(project_root, _req(1), _req(2, ""), _req(3, state="rimosso"))
    assert status == "not_run"
    assert sorted(_codes(details)) == ["INTERFACE_NOT_DECLARED", "UNDEFINED_ID", "UNDEFINED_ID"]


def test_no_visible_feature(project_root):
    _page(project_root, "a.md", "# A\n")
    status, _, details = _coverage(project_root, _req(1, "- **Interfaccia:** nessuna\n"))
    assert status == "not_run" and _codes(details) == ["NO_REQUIREMENTS"]


def test_cost_is_linear(project_root, fake):
    for text in ("](" * 200_000, "`" * 200_000, "[a](b" * 100_000, "<a " * 100_000, "[" * 200_000,
                 "`a``b```c````" * 30_000, "<!--" * 100_000, "# x\n" * 50_000, "[a][b" * 100_000,
                 "](a(b)" * 80_000, "`" + " ``" * 100_000):
        _page(project_root, "a.md", text)
        start = time.perf_counter()
        _lint(project_root)
        assert time.perf_counter() - start < 5, text[:12]


def test_scripts(project_root, run_script):
    root = str(project_root)
    _page(project_root, "a.md", "# A\n<!-- REQ-0001 -->\nTesto. [x](no.md)\n")
    write_requirements(project_root, make_requirements(reqs=(_req(1),)))
    code, data = run_script(LINT, "--root", root, "--path", "docs/utente")
    assert code == 1 and "BROKEN_LINK" in [d["code"] for d in data["details"]]
    code, data = run_script(COVERAGE, "--root", root, "--requirements",
                            ".team-memory/progetto/requisiti/requisiti.md", "--docs", "docs/utente")
    assert (code, data["status"]) == (0, "pass")


# ---------------------------------------------------------------- revisione: falsi allarmi
@pytest.mark.parametrize("text", [
    "Esempio:\n\n    [x](no.md)\n\tcodice [x](no.md)\n", "- voce\n\n      [x](no.md)\n", "<pre>\n[x](no.md)\n\n[y](no.md)\n</pre>\n",
    "Testo <code>[x](no.md)</code>\n", "Usa `foo\n[x](no.md)` qui\n", r"\[x\](no.md) e \[x](no.md) e \![x\](no.md)" + "\n",
    "Usa m[i][j] e f(x)[0][k]\n", "Testo[^1] [^1][^2]\n\n[^1]: vedi\n[^2]: x\n", "> [x][r]\n>\n> [r]: b.md\n",
    "- [x][r]\n\n  [r]: b.md\n", "![x](data:image/png;base64,AAAA)\n", "[x](a&amp;b.md)\n", r"[x](a\(1\).md) [y](a(1).md)" + "\n",
    "1. passo\n   ```sh\n   [x](no.md)\n   ```\n2. ok\n", "~~~ `x`\n[x](no.md)\n~~~\n", "```\n``` x\n[x](no.md)\n```\n",
    "Testo ```[x](no.md)``` ok\n", "[[Pagina]] [ ] todo [x] fatto\n", "[lungo\ntesto](b.md 'titolo') [z](b.md \"a)b\")\n",
    "<!-- a --><!-- b\n\n[x](no.md)\n-->[y](b.md)\n", "[B][] [b] [x][r\ns]\n\n[b]: b.md\n[r s]:\n  b.md\n  \"titolo\"\n",
    "[![b](a(1).md)](b.md)\n"])
def test_what_is_not_a_link_is_not_reported(project_root, fake, text):
    for name in ("b.md", "a&b.md", "a(1).md"):
        _page(project_root, name, "x\n")
    _page(project_root, "p.md", text)
    status, _, details = _lint(project_root)
    assert (status, details) == ("pass", [])


@pytest.mark.parametrize("heading,fragment", [
    ("## Uso di `<config>` ora", "uso-di-config-ora"), ("## `MAX_SIZE` e `__init__`", "max_size-e-__init__"),
    ("## MAX_SIZE e __init__ e _it_", "max_size-e-init-e-it"), ("## ⚙️ Setup", "️-setup"), ("## ⚙️ Setup", "%EF%B8%8F-setup"),
    ("## ⚙️ Setup", "-setup"), ("## perche\u0301", "perché"), ("## perché", "perche\u0301"), ("> ## Nota", "nota"),
    ("- ## Voce", "voce"), ("Riga uno\nriga due\n===", "riga-uno-riga-due"), ("> Uso\n> ---", "uso"), ("## [Uso](b.md) di *x*", "uso-di-x"),
    ("## A &amp; B", "a--b"), ("## Uso ##", "uso"), ("## C#", "c"), ("## F #1", "f-1"), ("## Titolo {#mio}", "mio"),
    ("## Uso\n## Uso 1\n## Uso", "uso-2"), ("<h2 id='x&amp;y'>T</h2>", "x&y"), ("## हिन्दी", "हिन्दी")])
def test_anchors_of_real_headings(project_root, fake, heading, fragment):
    _page(project_root, "b.md", "x\n")
    _page(project_root, "a.md", f"{heading}\n\n[x](#{fragment})\n")
    status, _, details = _lint(project_root)
    assert (status, details) == ("pass", [])


def test_anchor_with_other_capitals_is_a_warning(project_root, fake):
    _page(project_root, "a.md", "## Uso\n[x](#Uso) [y](#altro)\n")
    status, _, details = _lint(project_root)
    assert status == "fail" and [(d.code, d.severity) for d in details] == [("ANCHOR_CASE", "warning"), ("BROKEN_LINK", "error")]
    _page(project_root, "a.md", "## Uso\n[x](#Uso)\n")
    assert _lint(project_root)[0] == "pass"


def test_schemes(project_root, fake):
    _page(project_root, "a.md", "[a](ftp://x/y) [b](sms:123) [c](TEL:1)\n")
    status, extra, _ = _lint(project_root)
    assert (status, extra["external_links"]) == ("pass", 3)
    for bad in ("vscode:x", "data:text/html,x", "vbscript:x"):
        _page(project_root, "a.md", f"[a]({bad})\n")
        assert _codes(_lint(project_root)[2]) == ["BROKEN_LINK"]


# ---------------------------------------------------------------- revisione: collegamenti persi
@pytest.mark.parametrize("text,count", [
    ('<img alt="a > b" src="no.png">', 1), ("<img src='a&amp;b.png'>", 1), ('<img srcset="no1.png 1x, no2.png 2x">', 2),
    ('<video src="no.mp4" poster="no.png"></video>', 2), ('<source src=no.mp4>', 1), ("<IMG SRC=no.png>", 1),
    ("<!-- c --> [x](no.md)", 1), ("---\n\n[x](no.md)\n\n---\n", 1), ("---\nTesto con [x](no.md)\n\n---\n", 1),
    ("[x](my file.md)", 1), ("[x](\nno.md)", 1), ("[a [b] c](no.md)", 1), ("[![b](no.png)](no.md)", 2), ("> [r]: no.md", 1),
    ("`a` <a href='no.md'>`x`</a>", 1), ("Testo con <!-- aperto\n\n[x](no.md)", 1), ("[g]\n\n[g]: manca.md", 1),
    ("| a |\n|---|\n| [x](no.md) |", 1), ("- a\n  - [x](no.md)\n    continua [y](no.md)", 2), ("a\n    [x](no.md)", 1),
    ("[x](%zz.md)", 1), ("\\\\[x](no.md)", 1), ("**[x](no.md)**", 1), ("# [x](no.md)", 1)])
def test_every_real_link_is_checked(project_root, fake, text, count):
    _page(project_root, "a.md", text + "\n")
    status, _, details = _lint(project_root)
    assert status == "fail" and _codes(details) == ["BROKEN_LINK"] * count


def test_encoded_attribute_of_a_valid_file(project_root, fake):
    _page(project_root, "a&b.png", "x")
    _page(project_root, "a.md", '<img src="a&amp;b.png">\n')
    assert _lint(project_root)[0] == "pass"


def test_front_matter_only_if_it_is_a_yaml_map(project_root, fake):
    _page(project_root, "a.md", "---\ntitle: '[x](no.md)'\n---\ntesto\n")
    assert _lint(project_root)[0] == "pass"
    _page(project_root, "a.md", "---\n# Titolo\n---\n[x](#titolo)\n")
    assert _lint(project_root)[0] == "pass"


def test_unclosed_pre_and_fence_are_errors(project_root, fake):
    for text in ("<pre>\nx\n", "```\nx\n", "<!-- x\n\ny\n"):
        _page(project_root, "a.md", text)
        assert _codes(_lint(project_root)[2]) == ["PARSE_ERROR"], text


def test_page_that_goes_through_a_disk_link(project_root, fake, monkeypatch):
    _page(project_root, "a.md", "[x](b.md)\n")
    _page(project_root, "b.md", "x\n")
    monkeypatch.setattr(userdocs, "is_link", lambda path: path.name == "b.md")
    _, _, details = _lint(project_root)
    assert _codes(details) == ["BROKEN_LINK"] and "collegamento del disco" in details[0].message


def test_markdownlint_environment_and_configuration(project_root, monkeypatch):
    seen = {}

    def run(command, cwd, timeout, env):
        seen.update(env=env, config=json.loads((cwd / ".markdownlint-cli2.jsonc").read_text(encoding="utf-8")))
        return SimpleNamespace(missing=False, timed_out=False, returncode=0, truncated=False, stdout="", stderr="")
    monkeypatch.setattr(userdocs.tools, "run", run)
    _page(project_root, "a.md", "# A\n")
    assert _lint(project_root)[0] == "pass"
    assert seen["env"] == {"NODE_OPTIONS": None, "NODE_PATH": None}
    assert seen["config"]["noInlineConfig"] is True


# ---------------------------------------------------------------- revisione: copertura
def test_postponed_requirement_needs_no_page(project_root):
    _page(project_root, "a.md", "# A\n<!-- REQ-0001 -->\nTesto.\n")
    postponed = _req(2, "- **Interfaccia:** UI\n- **Priorità:** Won't\n")
    status, extra, details = _coverage(project_root, _req(1), postponed)
    assert (status, details, extra["visible_features"]) == ("pass", [], 1)


@pytest.mark.parametrize("body", ["```sh\nnpm start\n```\n", "    npm start\n", "`make`\n", "> Nota utile\n", "## Passi\n\n1. Apri\n"])
def test_section_with_commands_is_documentation(project_root, body):
    _page(project_root, "a.md", f"# Avvio\n<!-- REQ-0001 -->\n\n{body}")
    assert _coverage(project_root, _req(1))[0] == "pass"


def test_new_reader_is_linear(project_root, fake):
    for text in ("> " * 100_000 + "\n" * 50_000, "- " * 100_000 + "\n" * 50_000, "[" * 100_000 + "]" * 100_000, "[a](b " * 60_000,
                 '<a b="' * 60_000, "<a b='\"" * 50_000, "<code>" * 60_000, "\\[" * 100_000, "[a]: b \"\n" * 40_000,
                 "![" * 60_000 + "](x)" * 60_000, "a_" * 100_000, "# " + "_" * 200_000 + "a", "&#" * 100_000, "[a](<" * 60_000,
                 "<!--\n" * 60_000, "x <!--" * 60_000, "- a\n" * 50_000, "a\n" * 100_000, "[a](((" * 60_000, "<a " + "b " * 100_000,
                 "[a](b '" * 60_000, "(" * 100_000 + "[a]" * 30_000, "|" * 200_000, "---\n" * 50_000, "1 " * 100_000):
        _page(project_root, "a.md", text)
        start = time.perf_counter()
        _lint(project_root)
        assert time.perf_counter() - start < 6, text[:12]


# ---------------------------------------------------------------- seconda revisione
@pytest.mark.parametrize("text,line", [
    ("1.\tApri\n\n\t[guida](no.md)", 3), (">\tNota\n>\n>\t[x](no.md)", 3), ("-\ta\n\n\t[x](no.md)", 3),
    ("-\ta\n\t-\tb\n\n\t\t[x](no.md)", 4), (">\t-\ta\n>\n>\t\t[x](no.md)", 3), ("  -\ta\n\n\t[x](no.md)", 3),
    ("Testo[^1]\n\n[^1]: nota\n\n    [x](no.md)", 5), ("[^1]: nota\n\n\t[x](no.md)", 3)])
def test_tabs_after_a_marker(project_root, fake, text, line):
    _page(project_root, "a.md", text + "\n")
    _, _, details = _lint(project_root)
    assert [(d.code, d.where) for d in details] == [("BROKEN_LINK", f"docs/utente/a.md:{line}")]


def test_heading_and_code_after_a_tab(project_root, fake):
    _page(project_root, "a.md", "-\ta\n\n\t## T\n\n[x](#t)\n")
    assert _lint(project_root)[0] == "pass"
    for text in ("-\ta\n\n\t\t[x](no.md)", ">\t\t[x](no.md)", "-\t\t[x](no.md)", "[^1]: a\n\n        [x](no.md)"):
        _page(project_root, "a.md", text + "\n")
        assert _lint(project_root)[0] == "pass", text


def test_front_matter_has_a_size_cap(project_root, fake, monkeypatch):
    seen = []
    monkeypatch.setattr(userdocs.mdpage.options, "parse", lambda text: seen.append(len(text)) or {})
    _page(project_root, "a.md", "---\na: " + "x" * 200_000 + "\n---\ntesto\n")
    _lint(project_root)
    assert seen == []
