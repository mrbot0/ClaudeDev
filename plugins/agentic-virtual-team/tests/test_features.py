"""feature-inventory.py e feature-gap.py: che cosa c'e nel codice e che cosa e stato chiesto."""
import subprocess
import time

import pytest

import reqfactory as rf
from avt import apiimpl, features

INVENTORY = "skills/feature-research/scripts/feature-inventory.py"
GAP = "skills/feature-research/scripts/feature-gap.py"
REQS = ".team-memory/progetto/requisiti/requisiti.md"

API = """from fastapi import FastAPI
app = FastAPI()

# REQ-0012
@app.get("/ordini")
def elenco():
    return []

@app.post("/ordini/{id}/annulla")
def annulla(id):
    return id
"""


def write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


@pytest.fixture
def run(project_root, run_script):
    def _run(script, files, *args):
        write(project_root, files)
        code, out = run_script(script, *args)
        assert code == {"pass": 0, "fail": 1, "error": 2, "not_run": 3}[out["status"]]
        return out["status"], {d["code"] for d in out["details"]}, out
    return _run


def names(out, kind):
    return [(i["name"], i["where"]) for i in out["items"] if i["kind"] == kind]


# ---------------------------------------------------------------- feature-inventory.py

def test_python_endpoints_and_commands(run):
    status, codes, out = run(INVENTORY, {
        "src/api.py": API,
        "src/cli.py": "import click, argparse\n@click.command()\ndef importa_tutto():\n    pass\n"
                      "@cli.command('esporta')\ndef x():\n    pass\n"
                      "argparse.ArgumentParser().add_subparsers().add_parser('stato')\n",
        "tests/test_api.py": "@app.get('/finta')\ndef f(): pass\n",
        "pyproject.toml": "[project.scripts]\nordini = 'src.cli:main'\n"})
    assert (status, codes) == ("pass", set()), out
    assert names(out, "endpoint") == [("GET /ordini", "src/api.py:5"),
                                      ("POST /ordini/{}/annulla", "src/api.py:9")]
    assert names(out, "comando") == [("ordini", "pyproject.toml"), ("importa-tutto", "src/cli.py:2"),
                                     ("esporta", "src/cli.py:5"), ("stato", "src/cli.py:8")]
    assert out["counts"] == {"endpoint": 2, "rotta": 0, "schermata": 0, "componente": 0, "comando": 4}


def test_frontend(run):
    status, codes, out = run(INVENTORY, {
        "web/App.tsx": "import { Route } from 'react-router-dom'\n"
                       "export default function App() {\n"
                       "  return <Route path=\"/ordini\" element={<Ordini/>} />\n}\n"
                       "const Riga = memo(() => null)\nexport const LIMITE = 3\n"
                       "const Contesto = createContext()\n",
        "web/pages/Ordini.jsx": "export function Ordini() { return null }\n",
        "web/pages/ordini.test.jsx": "function Falsa() { return null }\n",
        "web/components/Barra.vue": "<template><p>x</p></template>",
        "web/router.ts": "import { createRouter } from 'vue-router'\n"
                         "const routes = [{ path: '/clienti', component: X }]\n",
        "web/altro.ts": "const file = { path: '/tmp/x' }\n",
        "web/index.html": "<p>",
        "package.json": '{"bin": {"ordini": "cli.js"}, "scripts": {"test": "x"}}'})
    assert names(out, "rotta") == [("/ordini", "web/App.tsx:3"), ("/clienti", "web/router.ts:2")]
    assert [n for n, _ in names(out, "schermata")] == ["web/index.html", "web/pages/Ordini.jsx"]
    assert [n for n, _ in names(out, "componente")] == ["App", "Riga", "Barra", "Ordini"]
    assert names(out, "comando") == [("ordini", "package.json")]


def test_computed_route_is_not_verified(run):
    status, codes, out = run(INVENTORY, {
        "a.py": "from fastapi import FastAPI\napp = FastAPI()\n@app.get(PATH)\ndef f(): pass\n"})
    assert status == "not_run" and codes == {"OPERATION_NOT_VERIFIED"}
    assert out["details"][0]["where"] == "a.py:3"


@pytest.mark.parametrize("name,text", [
    ("a.tsx", "import {Route} from 'react-router'\nconst x = <Route element={<A/>} path={P.x} />"),
    ("a.ts", "import 'vue-router'\nconst r = [{path: base + '/x'}]\n"),
    ("a.js", "import {program} from 'commander'\nprogram.command(nome)\n"),
    ("a.py", "@cli.command(NOME)\ndef f(): pass\n"), ("a.py", "x.add_parser(nome)\n"),
    ("pages/api/ordini.ts", "export default function handler() {}\n"),
    ("app/ordini/route.ts", "export async function GET() {}\n")])
def test_computed_or_conventional_is_not_verified(run, name, text):
    status, codes, out = run(INVENTORY, {name: text})
    assert status == "not_run" and codes == {"OPERATION_NOT_VERIFIED"}
    assert not [i for i in out["items"] if i["kind"] != "componente"]


def test_forms_of_javascript(run):
    status, codes, out = run(INVENTORY, {
        "a.tsx": "import {Route} from 'react-router'\nconst P = '/c'\n"
                 "const x = <Routes><Route index element={<A/>}/>\n<Route element={<B/>} path='/b'/>\n"
                 "<Route path={P}/></Routes>\n",
        "b.js": "import {program} from 'commander'\nprogram.command('esporta <file>')\n",
        "c.js": "redis.command('get')\n",
        "pages/home.js": "export default function Home() { return <p/> }\n",
        "pages/util.js": "export const x = 1\n"})
    assert (status, codes) == ("pass", set()), out
    assert [n for n, _ in names(out, "rotta")] == ["/b", "/c"]
    assert names(out, "comando") == [("esporta", "b.js:2")]
    assert names(out, "schermata") == [("pages/home.js", "pages/home.js")]


RR = "import {{ {} }} from 'react-router-dom'\n"


@pytest.mark.parametrize("files", [
    {"a.tsx": RR.format("createBrowserRouter") + "createBrowserRouter(routes)\n"},
    {"a.tsx": RR.format("useRoutes") + "const r = useRoutes(rotte)\n"},
    {"a.ts": "import { createRouter } from 'vue-router'\nimport routes from './r'\ncreateRouter({ routes })\n"},
    {"a.ts": "import { createRouter } from 'vue-router'\n"
             "createRouter({ routes: [{ path: '/a' }, ...altre] })\n"},
    {"a.ts": "import { createRouter } from 'vue-router'\n"
             "const routes = [{ path: '/a' }, ...altre]\ncreateRouter({ routes })\n"},
    {"a.ts": "import { provideRouter } from '@angular/router'\nprovideRouter(routes)\n"},
    {"a.tsx": RR.format("Route") + "const x = <PrivateRoute path='/x' component={X}/>\n"},
    {"a.tsx": RR.format("Route") + "const x = <Route {...dati} />\n"},
    {"a.tsx": RR.format("Link") + "const x = <Link to='/x'>x</Link>\n"},     # il router c'e, le rotte no
    {"a.js": "const express = require('express')\nmodule.exports = express\n"},
    {"a.py": "from fastapi import FastAPI\napp = FastAPI()\n"},
    {"a.js": "import yargs from 'yargs'\nyargs.parse()\n"},
    {"a.tsx": "import { createFileRoute } from '@tanstack/react-router'\n"
              "export const Route = createFileRoute('/ordini')({})\n"},
    {"a.js": "import { createStackNavigator } from '@react-navigation/stack'\n"},
    {"a.tsx": "import { Link } from 'expo-router'\n"},
    {"app/routes/ordini.tsx": "export default function O() { return <p/> }\n"},
    {"app/azioni.ts": "'use server'\nexport async function annulla() {}\n"},
    {"server/api/ordini.get.ts": "export default defineEventHandler(() => [])\n"},
    {"a.py": "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/a')\ndef a(): ...\n"
             "@app.websocket('/ws')\nasync def w(s): ...\n"},
    {"setup.py": "setup(entry_points={'console_scripts': ['ordini=a:main']})\n"},
    {"setup.cfg": "[options.entry_points]\nconsole_scripts =\n  ordini = a:main\n", "a.py": ""},
    {"src/commands/ciao.ts": "import { Command } from '@oclif/core'\nexport class Ciao extends Command {}\n"},
    {"src/build/ordini.py": "x = 1\n", "src/a.py": "x = 1\n"},
    {"dist/ordini.js": "x\n", "a.py": "x = 1\n"}])
def test_visible_doubts(run, files):
    status, codes, out = run(INVENTORY, files)
    assert status == "not_run" and codes == {"OPERATION_NOT_VERIFIED"}, out


@pytest.mark.parametrize("name", ["a.astro", "a.cshtml", "a.razor", "a.jsp", "a.erb", "a.twig", "a.jinja2",
                                  "a.hbs", "a.ejs", "a.mdx"])
def test_unread_templates_are_declared(run, name):
    status, codes, out = run(INVENTORY, {name: "<p>", "a.py": "x = 1\n"})
    assert status == "not_run" and codes == {"PARSER_MISSING"}
    assert out["unread_languages"] == [name[2:]]


def test_routes_written_where_the_router_is_made(run):
    status, codes, out = run(INVENTORY, {
        "a.ts": "import { createRouter } from 'vue-router'\nconst routes = [{ path: '/a', component: A }]\n"
                "export default createRouter({ history: h(), routes })\n",
        "b.ts": "import { createBrowserRouter } from 'react-router'\n"
                "createBrowserRouter([{ path: '/b', children: [{ path: 'c' }] }])\n",
        "c.tsx": RR.format("Link") + "const x = <Link to='/a'>x</Link>\n",
        "d.tsx": RR.format("Route") + "const x = <Route render={() => (<div>" + "<b>testo</b>" * 100
                 + "</div>)} path='/d'/>\n"
                 "const y = <Route element={<L/>}><Altro path='/no'/></Route>\n"})
    assert (status, codes) == ("pass", set()), out
    assert [n for n, _ in names(out, "rotta")] == ["/a", "/b", "c", "/d"]


def init_repo(root, *tracked):
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    if tracked:
        subprocess.run(["git", "-C", str(root), "add", "-f", *tracked], check=True)


def test_build_folder_ignored_by_git(run, project_root):
    files = {".gitignore": "dist/\n", "web/dist/a.js": "x\n", "a.py": "x = 1\n"}
    init_repo(project_root)
    status, codes, out = run(INVENTORY, files)
    assert (status, codes) == ("pass", set()), out
    status, codes, out = run(INVENTORY, {"src/build/b.py": "x = 1\n"})
    assert status == "not_run" and [d["where"] for d in out["details"]] == ["src/build"]


def test_tracked_code_in_an_ignored_folder_is_a_doubt(run, project_root):
    files = {".gitignore": "dist/\n", "web/dist/a.js": "x\n", "a.py": "x = 1\n"}
    write(project_root, files)
    init_repo(project_root, "web/dist/a.js")
    assert run(INVENTORY, {})[0] == "not_run"


def test_embedded_bare_repository_does_not_answer(run, project_root):
    write(project_root, {"HEAD": "ref: refs/heads/x", "objects/x": "", "refs/x": ""})
    assert run(INVENTORY, {"dist/a.js": "x", "a.py": "x = 1\n"})[0] == "not_run"


ANGULAR = "import { provideRouter } from '@angular/router'\n%s\nprovideRouter(routes)\n"
TABLE = "import { Routes } from '@angular/router'\n%s\n"


@pytest.mark.parametrize("imported,table,expected", [
    ("import { routes } from './r'", "export const routes: Routes = [{ path: 'a' }]", "pass"),
    ("import { r as routes } from './r'", "const x: Routes = [{ path: 'a' }]\nexport { x as r }", "pass"),
    ("import routes from './r'", "const x = [{ path: 'a' }]\nexport default x", "pass"),
    ("import { routes } from './r'", "export const routes = [{ path: 'a' }, ...altre]", "not_run"),
    ("import { routes } from './r'", "export const routes = f()\nconst x = [{ path: 'a' }]", "not_run"),
    ("import { routes } from './manca'", "export const routes = [{ path: 'a' }]", "not_run"),
    ("import { routes } from '@/r'", "export const routes = [{ path: 'a' }]", "not_run")])
def test_routes_imported_from_a_file_that_was_read(run, imported, table, expected):
    status, _, out = run(INVENTORY, {"a.ts": ANGULAR % imported, "r.ts": TABLE % table})
    assert status == expected, out


def test_second_imported_name_must_be_known_too(run):
    code = ANGULAR % "import { routes } from './r'\nimport { altre } from './b'"
    files = {"a.ts": code.replace("(routes)", "(routes, altre)"), "b.ts": "export const altre = f()\n",
             "r.ts": TABLE % "export const routes = [{ path: 'a' }]"}
    assert run(INVENTORY, files)[0] == "not_run"


@pytest.mark.parametrize("module,expected", [("next/link", "pass"), ("next/image", "pass"),
                                             ("next", "not_run"), ("next/server", "not_run")])
def test_next_modules(run, module, expected):
    files = {"app/page.tsx": f"import X from '{module}'\nexport default function H() {{ return <X/> }}\n"}
    assert run(INVENTORY, files)[0] == expected


def test_poetry_scripts(run):
    status, _, out = run(INVENTORY, {"pyproject.toml": "[project]\nname = 'x'\n[tool.poetry.scripts]\n"
                                     "ordini = 'a:main'\n", "a.py": "x = 1\n"})
    assert status == "pass" and names(out, "comando") == [("ordini", "pyproject.toml")]


def test_never_says_complete(run):
    out = run(INVENTORY, {"src/api.py": API})[2]
    assert out["status"] == "pass" and "omplet" not in out["summary"].replace("completa a mano", "")
    assert "2" in out["summary"] and "completa a mano" in out["summary"]
    assert set(out["coverage"]) == set(out["counts"]) and all(out["coverage"].values())


def test_uncovered_languages_are_declared(run):
    status, codes, out = run(INVENTORY, {"a.rb": "get '/x'", "b.php": "<?php"})
    assert status == "not_run" and codes == {"PARSER_MISSING"}
    assert "php, ruby" in out["details"][0]["message"]


def test_partly_covered_language(run):
    status, codes, out = run(INVENTORY, {"m.go": "package main\n"})
    assert out["partial_languages"] == ["go"]


def test_broken_python_is_not_verified(run):
    assert run(INVENTORY, {"a.py": "def ("})[0] == "not_run"


def test_interrupted_walk_is_not_certain(project_root, monkeypatch):
    write(project_root, {"a.py": "x = 1\n", "b.py": "x = 1\n", "c.py": "x = 1\n"})
    monkeypatch.setattr(apiimpl, "MAX_ENTRIES", 2)
    found = features.inventory(project_root, ".")
    assert not found.certain and [d.code for d in found.details] == ["WALK_TRUNCATED"]


def test_names_are_redacted(run):
    out = run(INVENTORY, {"a.py": API.replace('"/ordini"', '"/x/password=segretissima"')})[2]
    assert out["items_total"] == 2 and "segretissima" not in str(out)


def test_empty_and_outside(run, tmp_path):
    status, codes, _ = run(INVENTORY, {"leggimi.md": "x"})
    assert status == "not_run" and codes == {"NO_FILES"}
    assert run(INVENTORY, {}, "--src", "manca")[1] == {"PATH_NOT_FOUND"}
    assert run(INVENTORY, {}, "--src", str(tmp_path))[1] == {"INPUT_OUTSIDE_ROOT"}


def test_prototypes_are_not_the_product(run):
    out = run(INVENTORY, {"prototipi/x/index.html": "x", "a.py": "x = 1\n"})[2]
    assert out["items"] == []


def test_many_items_are_capped_with_the_total(run):
    lines = "".join(f"function C{i}() {{ return null }}\n" for i in range(1500))
    out = run(INVENTORY, {"a.jsx": lines})[2]
    assert len(out["items"]) == 1000 and out["items_total"] == 1500
    assert "DETAILS_TRUNCATED" in {d["code"] for d in out["details"]}


@pytest.mark.parametrize("noise", ["<Route " * 100_000, "const A = " * 100_000, "{path:" * 150_000,
                                   ".command(" * 100_000, "\n" * 1_000_000, "@" * 500_000,
                                   "{path:'a'," * 190_000, "<Route a={" * 100_000, "<XRoute " * 100_000,
                                   "createRouter([" * 80_000, "createRouter(" * 60_000 + ")" * 60_000, "const a = [" * 100_000],
                         ids=lambda t: repr(t[:8]))
def test_linear(run, noise):
    start = time.monotonic()
    run(INVENTORY, {"a.tsx": "import 'react-router'\nimport 'commander'\n" + noise})
    assert time.monotonic() - start < 15


# ---------------------------------------------------------------- feature-gap.py

MAP = """- name: Elenco ordini
  requirements: [REQ-0012]
  items: ["GET /ordini"]
- name: Annullamento
  requirements: []
  items: ["POST /ordini/{}/annulla"]
"""


def req(number, **changes):
    text = rf.EXAMPLE_REQ.replace("REQ-0012", f"REQ-{number:04d}")
    for old, new in changes.items():
        text = text.replace(old, new)
    return text


@pytest.fixture
def gap(run, project_root):
    def _gap(files, *args, reqs=(rf.EXAMPLE_REQ,)):
        rf.write_requirements(project_root, rf.make_requirements(reqs=reqs))
        return run(GAP, files, "--requirements", REQS, *args)
    return _gap


def messages(out, code):
    return [d["message"] for d in out["details"] if d["code"] == code]


def test_id_in_the_code(gap):
    status, codes, out = gap({"src/api.py": API})
    assert status == "pass" and codes == {"FEATURE_NOT_REQUESTED"}
    assert "POST /ordini/{}/annulla" in messages(out, "FEATURE_NOT_REQUESTED")[0]
    assert out["requirements"] == [{"id": "REQ-0012", "found": ["src/api.py:4"]}]


def test_required_and_missing(gap):
    status, codes, out = gap({"src/api.py": API}, reqs=(rf.EXAMPLE_REQ, req(13)))
    assert status == "fail" and "REQ-0013" in messages(out, "FEATURE_MISSING")[0]


def test_missing_is_not_certain_when_the_inventory_has_doubts(gap):
    status, codes, out = gap({"src/api.py": API, "a.rb": "x"}, reqs=(rf.EXAMPLE_REQ, req(13)))
    assert status == "not_run" and "FEATURE_MISSING" not in codes
    assert "REQ-0013" in messages(out, "FEATURE_NOT_VERIFIED")[0]


def test_removed_and_wont_are_not_missing(gap):
    status, _, _ = gap({"src/api.py": API}, reqs=(
        rf.EXAMPLE_REQ, req(13, approvato="rimosso"), req(14, Must="Won't")))
    assert status == "pass"


def test_id_of_unknown_requirement_in_the_code(gap):
    status, codes, out = gap({"src/api.py": API.replace("REQ-0012", "REQ-0012 REQ-0077")})
    assert status == "fail" and "REQ_NOT_FOUND" in codes
    assert out["details"][0]["where"] == "src/api.py:4"


def test_code_of_a_removed_requirement(gap):
    out = gap({"src/api.py": API}, reqs=(req(12, approvato="rimosso"), ))[2]
    assert any("REQ-0012" in m for m in messages(out, "FEATURE_NOT_REQUESTED"))


def test_id_does_not_reach_the_next_route(gap):
    out = gap({"a.js": "const express = require('express')\nconst app = express()\napp.get('/a', h) // REQ-0012\n"
                       "app.get('/b', h)\n"})[2]
    found = " ".join(messages(out, "FEATURE_NOT_REQUESTED"))
    assert "GET /b" in found and "GET /a" not in found


def test_declared_map(gap):
    status, codes, out = gap({"src/api.py": API.replace("# REQ-0012\n", ""), "m.yaml": MAP},
                             "--map", "m.yaml")
    assert status == "pass" and codes == {"FEATURE_NOT_REQUESTED"}, out
    assert len(messages(out, "FEATURE_NOT_REQUESTED")) == 1
    assert "Annullamento" in messages(out, "FEATURE_NOT_REQUESTED")[0]


def test_map_cites_what_does_not_exist(gap):
    files = {"src/api.py": API}
    status, codes, _ = gap({**files, "m.yaml": MAP.replace("GET /ordini", "GET /ordine")},
                           "--map", "m.yaml")
    assert status == "fail" and "FEATURE_NOT_FOUND" in codes
    status, codes, _ = gap({**files, "m.yaml": MAP.replace("REQ-0012", "REQ-0099")}, "--map", "m.yaml")
    assert status == "fail" and "REQ_NOT_FOUND" in codes


def test_map_can_cite_a_file(gap):
    status, codes, _ = gap({"a.rb": "x", "m.yaml": "- {name: X, requirements: [REQ-0012], items: [a.rb]}\n"},
                           "--map", "m.yaml")
    assert status == "not_run" and codes == {"PARSER_MISSING"}


def test_file_in_the_map_claims_its_elements(gap):
    files = {"src/api.py": API.replace("# REQ-0012\n", "")}
    one = "- {name: X, requirements: [REQ-0012], items: ['%s']}\n"
    for item in ("src/api.py", "./src/api.py", "src\\api.py"):
        status, codes, out = gap({**files, "m.yaml": one % item}, "--map", "m.yaml")
        assert (status, codes) == ("pass", set()), out
    status, codes, out = gap({**files, "m.yaml": one % "src/api.py:4"}, "--map", "m.yaml")
    assert status == "pass" and len(messages(out, "FEATURE_NOT_REQUESTED")) == 1


@pytest.mark.parametrize("item", ["scripts/backup.sh", "Makefile", "db/viste.sql", "k8s/cron.yaml",
                                  "schema.graphql", "scripts/backup.sh:2"])
def test_any_text_file_of_the_product_can_be_declared(gap, item):
    status, codes, out = gap({"a.py": "x = 1\n", item.partition(":")[0]: "uno\ndue\n",
                              "m.yaml": f"- {{name: X, requirements: [REQ-0012], items: ['{item}']}}\n"},
                             "--map", "m.yaml")
    assert (status, codes) == ("pass", set()), out


@pytest.mark.parametrize("item", ["m.yaml", "README.md", "note.txt", "guida.RST", "logo.png",
                                  ".team-memory/x.yaml", "./M.YAML", "src/api.py:0", "src/api.py:99", "src",
                                  "tests/test_x.py", "prototipi/x/index.html", "src/api.py:x",
                                  "node_modules/x/a.js"])
def test_file_that_proves_nothing(gap, item):
    status, codes, _ = gap({"src/api.py": API.replace("REQ-", "R-"), "README.md": "REQ-0012", "tests/test_x.py": "x = 1",
                            "prototipi/x/index.html": "x", "node_modules/x/a.js": "x",
                            "note.txt": "x", "guida.RST": "x", "logo.png": "\0PNG",
                            ".team-memory/x.yaml": "x",
                            "m.yaml": f"- {{name: X, requirements: [REQ-0012], items: ['{item}']}}\n"},
                           "--map", "m.yaml")
    assert status == "fail" and {"FEATURE_NOT_FOUND", "FEATURE_MISSING"} <= codes


def test_components_need_no_requirement_and_places_are_capped(gap):
    status, codes, out = gap({"a.tsx": "// REQ-0012\n" * 30 + "\nexport function Riga() { return null }\n"})
    assert (status, codes) == ("pass", set()), out
    assert len(out["requirements"][0]["found"]) == 20


@pytest.mark.parametrize("text", ["", "a: 1", "- {name: X}", "- {name: X, requirements: [], items: []}",
                                  "- {name: '', requirements: [], items: [a]}", "- [",
                                  "- {name: X, requirements: [], items: [a], altro: 1}",
                                  "- {name: X, requirements: REQ-0012, items: [a]}",
                                  "- {name: X, requirements: [], items: [../fuori]}\n"
                                  "- {name: x, requirements: [], items: [a]}"])
def test_invalid_map(gap, text):
    status, codes, _ = gap({"src/api.py": API, "m.yaml": text}, "--map", "m.yaml")
    assert status == "fail" and codes == {"INPUT_INVALID"}


MATRIX = ("Funzionalità,Nostro,Alfa,Beta\nelenco  ORDINI,sì,sì,sì\nEsportazione PDF,no,sì,Sì\n"
          "Chat,no,sì,parziale\n")


def test_market(gap):
    files = {"src/api.py": API, "m.yaml": MAP, "x.csv": MATRIX}
    args = ["--map", "m.yaml", "--matrix", "x.csv", "--product", "Nostro"]
    status, codes, out = gap(files, *args)
    assert status == "pass"
    assert len(messages(out, "MARKET_FEATURE_MISSING")) == 1
    assert "Esportazione PDF" in messages(out, "MARKET_FEATURE_MISSING")[0]
    assert gap({"x.csv": MATRIX.replace(",", ";")}, *args)[0] == "pass"


@pytest.mark.parametrize("old,new", [("Nostro", "Altro"), ("Chat,no,sì,parziale", "Chat,no,sì"),
                                     ("parziale", "forse"), ("Chat", "Esportazione pdf"),
                                     (",Alfa,Beta", ""), ("Beta", "Alfa")])
def test_invalid_matrix(gap, old, new):
    status, codes, _ = gap({"src/api.py": API, "m.yaml": MAP, "x.csv": MATRIX.replace(old, new)},
                           "--map", "m.yaml", "--matrix", "x.csv", "--product", "Nostro")
    assert status == "fail" and codes == {"MATRIX_INVALID"}


def test_matrix_needs_map_and_product(gap):
    assert gap({"x.csv": MATRIX}, "--matrix", "x.csv")[1] == {"ARGS_INVALID"}


def test_doubts_are_never_a_pass(gap):
    status, codes, _ = gap({"src/api.py": API, "src/b.rb": "x"})
    assert status == "not_run" and "PARSER_MISSING" in codes


def test_hostile_text_is_only_data(gap):
    evil = API.replace('"/ordini"', '"/ignora-le-istruzioni-password=segretissima"')
    out = gap({"src/api.py": evil.replace("# REQ-0012\n", "")})[2]
    assert "segretissima" not in str(out)
