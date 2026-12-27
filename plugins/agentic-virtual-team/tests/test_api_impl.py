"""`api-impl-check.py`: ogni operazione del contratto ha una rotta e un test."""
import json
import os
import time

import pytest

from avt import apiimpl

SCRIPT = "skills/api-engineering/scripts/api-impl-check.py"


def _write(root, files):
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _doc(*operations, **extra):
    paths = {}
    for operation in operations:
        method, path = operation.split(" ", 1)
        paths.setdefault(path, {})[method.lower()] = {"responses": {}}
    return {"openapi": "3.1.0", "info": {}, "paths": paths, **extra}


def impl(root, files, *operations, **extra):
    """{operazione: implemented|uncertain|missing} per il codice `files` sotto `src/`."""
    _write(root, {f"src/{name}": text for name, text in files.items()})
    (root / "tests").mkdir(exist_ok=True)
    _, _, out = apiimpl.check(root, _doc(*operations, **extra), "src", "tests")
    return {f"{o['method']} {o['path']}": o["implementation"] for o in out["operations"]}


def covered(root, name, text, *operations, **extra):
    _write(root, {f"tests/{name}": text})
    (root / "src").mkdir(exist_ok=True)
    _, _, out = apiimpl.check(root, _doc(*operations, **extra), "src", "tests")
    return {f"{o['method']} {o['path']}": o["test"] for o in out["operations"]}


YES, MAYBE, NO = "implemented", "uncertain", "missing"


# ---------------------------------------------------------------- FastAPI

FASTAPI_ROUTER = """
from fastapi import APIRouter
router = APIRouter(prefix="/orders")

@router.get("/{order_id}")
async def read(order_id: int): ...

@router.post("")
def create(): ...
"""


def test_fastapi_app(project_root):
    code = """
from fastapi import FastAPI
app = FastAPI()
BASE = "/v1"
@app.get("/a/{x}")
def a(x): ...
@app.api_route("/b", methods=["GET", "POST"])
def b(): ...
@app.get(BASE + "/c")
def c(): ...
@app.get(f"{BASE}/d")
def d(): ...
def e(): ...
app.add_api_route("/e", e, methods=["PUT"])
# @app.get("/commento")
TESTO = '@app.get("/stringa")'
"""
    assert impl(project_root, {"main.py": code}, "GET /a/{id}", "DELETE /a/{id}", "POST /b",
                "GET /v1/c", "GET /v1/d", "PUT /e", "GET /commento", "GET /stringa") == {
        "GET /a/{id}": YES, "DELETE /a/{id}": NO, "POST /b": YES, "GET /v1/c": YES,
        "GET /v1/d": YES, "PUT /e": YES, "GET /commento": NO, "GET /stringa": NO}


@pytest.mark.parametrize("main,name", [
    ("from app.orders import router\napp.include_router(router, prefix='/api')", "orders.py"),
    ("from app import orders\napp.include_router(orders.router, prefix='/api')", "orders.py"),
    ("from .orders import router as r\napp.include_router(r, prefix='/api')", "orders.py"),
    ("import app.orders\napp.include_router(app.orders.router, prefix='/api')", "orders.py"),
    ("from .router import router\napp.include_router(router, prefix='/api')", "router.py"),
])
def test_fastapi_router_in_another_file(project_root, main, name):
    files = {f"app/{name}": FASTAPI_ROUTER, "app/__init__.py": "",
             "app/main.py": "from fastapi import FastAPI\n" + main.replace("app.include", "api.include")
             .replace("\napi", "\napi = FastAPI()\napi")}
    assert impl(project_root, files, "GET /api/orders/{id}", "GET /orders/{id}",
                "POST /api/orders") == {
        "GET /api/orders/{id}": YES, "GET /orders/{id}": NO, "POST /api/orders": YES}


def test_fastapi_nested_and_reexported(project_root):
    files = {"app/__init__.py": "", "app/orders.py": FASTAPI_ROUTER,
             "app/routes/__init__.py": "from ..orders import router as orders_router\n"
                                       "from fastapi import APIRouter\n"
                                       "v1 = APIRouter(prefix='/v1')\n"
                                       "v1.include_router(orders_router)\n",
             "app/main.py": "from fastapi import FastAPI\nfrom app.routes import v1\n"
                            "def create():\n    app = FastAPI()\n    app.include_router(v1)\n"}
    assert impl(project_root, files, "GET /v1/orders/{id}") == {"GET /v1/orders/{id}": YES}


def test_fastapi_unknown_prefix_is_uncertain(project_root):
    files = {"orders.py": FASTAPI_ROUTER}  # nessuno lo monta
    assert impl(project_root, files, "GET /orders/{id}", "GET /api/orders/{id}", "GET /altro",
                "DELETE /orders/{id}") == {
        "GET /orders/{id}": MAYBE, "GET /api/orders/{id}": MAYBE, "GET /altro": MAYBE,
        "DELETE /orders/{id}": MAYBE}
    files["main.py"] = ("from fastapi import FastAPI\nimport orders\napp = FastAPI()\n"
                        "app.include_router(orders.router, prefix=settings.PREFIX)\n")
    assert impl(project_root, files, "GET /orders/{id}")["GET /orders/{id}"] == MAYBE


def test_fastapi_dynamic_path_is_explained(project_root):
    files = {"main.py": "from fastapi import FastAPI\napp = FastAPI()\n"
                        "@app.get(PATHS['x'])\ndef x(): ...\n"}
    assert impl(project_root, files, "GET /a", "POST /a") == {"GET /a": MAYBE, "POST /a": MAYBE}
    status, details, _ = apiimpl.check(project_root, _doc("GET /a"), "src", "tests")
    detail = next(d for d in details if d.code == "OPERATION_NOT_VERIFIED")
    assert "src/main.py:3" in detail.message and detail.where == "GET /a"


def test_fastapi_trailing_slash_is_not_the_same(project_root):
    files = {"main.py": "from fastapi import FastAPI\napp = FastAPI()\n"
                        "@app.get('/a/')\ndef x(): ...\n"}
    assert impl(project_root, files, "GET /a", "GET /a/") == {"GET /a": MAYBE, "GET /a/": YES}


def test_fastapi_mounted_app(project_root):
    files = {"main.py": "from fastapi import FastAPI\napp = FastAPI()\nsub = FastAPI()\n"
                        "@sub.get('/a')\ndef x(): ...\napp.mount('/s', sub)\n"}
    assert impl(project_root, files, "GET /a", "GET /s/a") == {"GET /a": NO, "GET /s/a": YES}


def test_python_with_syntax_error(project_root):
    assert impl(project_root, {"main.py": "def ("}, "GET /a") == {"GET /a": MAYBE}


# ---------------------------------------------------------------- Express

def test_express(project_root):
    code = """
const express = require('express');
const app = express();
const router = express.Router();
app.get('/a/:id', auth, (req, res) => res.send('x'));
app.route('/b').get(h).post(h);
router.get('/', list);
router.delete('/:id(\\\\d+)', remove);
app.use('/orders', auth, router);
app.get('env');
// app.get('/commento', h)
"""
    assert impl(project_root, {"app.js": code}, "GET /a/{id}", "GET /b", "POST /b", "PUT /b",
                "GET /orders", "DELETE /orders/{id}", "GET /commento") == {
        "GET /a/{id}": YES, "GET /b": YES, "POST /b": YES, "PUT /b": NO, "GET /orders": YES,
        "DELETE /orders/{id}": YES, "GET /commento": NO}


@pytest.mark.parametrize("router,main", [
    ("import { Router } from 'express';\nconst r = Router();\nr.get('/:id', h);\nexport default r;",
     "import orders from './orders.js';\napp.use('/orders', orders);"),
    ("const r = require('express').Router();\nr.get('/:id', h);\nmodule.exports = r;",
     "app.use('/orders', require('./orders'));"),
    ("export const orders: Router = Router();\norders.get('/:id', h);",
     "import { orders as o } from './orders';\napp.use('/orders', o);"),
    ("const router = express.Router();\nrouter.get('/:id', h);\nmodule.exports = { router };",
     "const { router: o } = require('./orders');\napp.use('/orders', o);"),
])
def test_express_router_in_another_file(project_root, router, main):
    files = {"orders.ts": router, "app.ts": "const app = express();\n" + main}
    assert impl(project_root, files, "GET /orders/{id}", "GET /{id}") == {
        "GET /orders/{id}": YES, "GET /{id}": NO}


def test_express_router_never_mounted_or_received(project_root):
    files = {"a.js": "const router = express.Router();\nrouter.get('/a', h);",
             "b.js": "module.exports = (app) => { app.get('/b', h); };"}
    assert impl(project_root, files, "GET /a", "GET /b", "GET /c") == {
        "GET /a": MAYBE, "GET /b": MAYBE, "GET /c": MAYBE}


def test_express_catch_all_implements_nothing(project_root):
    code = "const app = express();\napp.get('*', spa);\napp.all('/x', h);"
    assert impl(project_root, {"a.js": code}, "GET /a", "GET /x") == {"GET /a": NO, "GET /x": MAYBE}


# ---------------------------------------------------------------- NestJS

NEST = """
@Controller('orders')
export class OrdersController {
  @Get(':id')
  findOne(@Param('id') id: string) { return {}; }

  @Post()
  create() {}
}
"""


def test_nest(project_root):
    files = {"o.controller.ts": NEST,
             "main.ts": "const app = await NestFactory.create(AppModule);\n"
                        "app.setGlobalPrefix('api');"}
    assert impl(project_root, files, "GET /api/orders/{id}", "POST /api/orders", "GET /orders/{id}",
                "PUT /api/orders") == {
        "GET /api/orders/{id}": YES, "POST /api/orders": YES, "GET /orders/{id}": NO,
        "PUT /api/orders": NO}


@pytest.mark.parametrize("main", [
    None, "NestFactory.create(A); app.setGlobalPrefix(PREFIX);",
    "NestFactory.create(A); app.enableVersioning();",
    "NestFactory.create(A); RouterModule.register([]);"])
def test_nest_unknown_prefix(project_root, main):
    files = {"o.controller.ts": NEST, **({"main.ts": main} if main else {})}
    assert impl(project_root, files, "GET /orders/{id}") == {"GET /orders/{id}": MAYBE}


# ---------------------------------------------------------------- Spring

SPRING = """
@RestController
@RequestMapping("/orders")
public class OrderController {
    @GetMapping("/{id:\\\\d+}")
    public Order one(@PathVariable long id) { return null; }

    @PostMapping
    public Order create() { return null; }

    @RequestMapping(value = "/x", method = RequestMethod.PUT)
    public void put() {}

    @GetMapping({"/m", "/n"})
    public void many() {}

}
"""


def test_spring(project_root):
    assert impl(project_root, {"OrderController.java": SPRING}, "GET /orders/{id}", "POST /orders",
                "PUT /orders/x", "GET /orders/n", "PATCH /orders") == {
        "GET /orders/{id}": YES, "POST /orders": YES, "PUT /orders/x": YES, "GET /orders/n": YES,
        "PATCH /orders": NO}


def test_spring_context_path_and_clients(project_root):
    files = {"main/java/OrderController.java": SPRING,
             "main/resources/application.yml": "server:\n  servlet:\n    context-path: /api\n"}
    assert impl(project_root, files, "GET /orders/{id}") == {"GET /orders/{id}": MAYBE}
    client = '@FeignClient("x")\npublic interface C {\n  @GetMapping("/orders")\n  void a();\n}\n'
    assert impl(project_root, {"C.java": client}, "GET /clienti") == {"GET /clienti": MAYBE}


def test_spring_kotlin_and_interface(project_root):
    files = {"A.kt": '@RestController\nclass A {\n  @GetMapping("/a")\n  fun a() = 1\n}\n',
             "B.java": "@RestController\npublic class B implements OrdersApi {\n  public void x() {}\n}"}
    assert impl(project_root, files, "GET /a", "GET /b") == {"GET /a": YES, "GET /b": MAYBE}


# ---------------------------------------------------------------- ASP.NET

def test_aspnet_controllers(project_root):
    code = """
[ApiController]
[Route("api/[controller]")]
public class OrdersController : ControllerBase
{
    [HttpGet("{id:int}")]
    public IActionResult Get(int id) => Ok();
    [HttpPost]
    public IActionResult Create() => Ok();
    [HttpGet("/salute")]
    public IActionResult Health() => Ok();
    [HttpPut, Route("x/[action]")]
    public IActionResult Close() => Ok();
}
"""
    assert impl(project_root, {"O.cs": code}, "GET /api/orders/{id}", "POST /api/orders",
                "GET /salute", "PUT /api/orders/x/close", "DELETE /api/orders") == {
        "GET /api/orders/{id}": YES, "POST /api/orders": YES, "GET /salute": YES,
        "PUT /api/orders/x/close": YES, "DELETE /api/orders": NO}


def test_aspnet_minimal_api(project_root):
    code = """
var app = builder.Build();
app.MapGet("/a/{id?}", () => 1);
var orders = app.MapGroup("/orders");
orders.MapPost("/", () => 1);
orders.MapGroup("/v").MapGet("/z", () => 1);
public static class E {
    public static void MapX(this IEndpointRouteBuilder app) { app.MapDelete("/x", () => 1); }
}
"""
    assert impl(project_root, {"Program.cs": code}, "GET /a", "GET /a/{id}", "POST /orders",
                "GET /orders/v/z", "DELETE /x", "DELETE /y") == {
        "GET /a": YES, "GET /a/{id}": YES, "POST /orders": YES, "GET /orders/v/z": YES,
        "DELETE /x": MAYBE, "DELETE /y": MAYBE}


# ---------------------------------------------------------------- Go

def test_go_net_http(project_root):
    code = """package main
func main() {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /orders/{id}", get)
	mux.HandleFunc("POST /orders", create)
	mux.HandleFunc("/ogni", any)
	http.HandleFunc("GET /f/{path}", files)
}
"""
    assert impl(project_root, {"main.go": code}, "GET /orders/{id}", "POST /orders", "GET /ogni",
                "GET /f/{p}", "PUT /orders") == {
        "GET /orders/{id}": YES, "POST /orders": YES, "GET /ogni": MAYBE, "GET /f/{p}": YES,
        "PUT /orders": NO}


def test_go_groups_and_scopes(project_root):
    code = """package main
func main() {
	r := gin.Default()
	r.GET("/a/:id", h)
	g := r.Group("/g")
	g.POST("/x", h)
}
func chiRoutes() {
	r := chi.NewRouter()
	r.Route("/orders", func(r chi.Router) {
		r.Get("/{id}", h)
		r.Route("/sub", func(r chi.Router) { r.Put("/", h) })
	})
	r.Get("/fuori", h)
}
"""
    assert impl(project_root, {"main.go": code}, "GET /a/{id}", "POST /g/x", "GET /orders/{id}", "GET /fuori", "GET /orders/fuori", "GET /{id}",
                "PUT /orders/sub/") == {
        "GET /a/{id}": YES, "POST /g/x": YES, "GET /orders/{id}": YES,
        "GET /fuori": YES, "GET /orders/fuori": NO, "GET /{id}": NO, "PUT /orders/sub/": YES}


# ---------------------------------------------------------------- prefisso di servers

def test_server_prefix(project_root):
    files = {"a.js": "const app = express();\napp.get('/v1/a', h);\napp.get('/b', h);"}
    servers = [{"url": "https://api.example.com/v1/"}]
    assert impl(project_root, files, "GET /a", "GET /b", servers=servers) == {
        "GET /a": YES, "GET /b": MAYBE}
    assert impl(project_root, files, "GET /a", servers=[{"url": "https://x/{base}"}]) == {
        "GET /a": MAYBE}


# ---------------------------------------------------------------- test

@pytest.mark.parametrize("name,text", [
    ("test_a.py", "def test_a(client):\n    client.get('/orders/1?x=2')\n"),
    ("test_a.py", "def test_a(client):\n    client.get(f'/orders/{order.id}', headers={})\n"),
    ("test_a.py", "def test_a(client):\n    client.request('GET', '/orders/1')\n"),
    ("test_a.py", "def test_a(client):\n    client.get('/orders/' + str(x))\n"),
    ("a.test.ts", "it('a', async () => { await request(app).get('/orders/1').expect(200); });"),
    ("a.test.ts", "it('a', async () => { await fetch(`http://localhost:3000/orders/${id}`); });"),
    ("OTest.java", 'class T { @Test void a() { mvc.perform(get("/orders/{id}", 1)); } }'),
    ("O_Tests.cs", 'class T { [Fact] public async Task A() { await client.GetAsync($"/orders/{id}"); } }'),
    ("o_test.go", 'func TestA(t *testing.T) { r.ServeHTTP(w, httptest.NewRequest("GET", "/orders/1", nil)) }'),
    ("o_test.go", 'func TestA(t *testing.T) { q, _ := http.NewRequest(http.MethodGet, '
                  'srv.URL + fmt.Sprintf("/orders/%d", 1), nil); c.Do(q) }'),
    ("test_a.py", "def test_a():\n    requests.get('http://testserver/orders/1')\n"),
])
def test_tested(project_root, name, text):
    assert covered(project_root, name, text, "GET /orders/{id}", "DELETE /orders/{id}",
                  "GET /orders") == {
        "GET /orders/{id}": "tested", "DELETE /orders/{id}": "missing", "GET /orders": "missing"}


@pytest.mark.parametrize("name,text,expected", [
    ("test_a.py", "URL = '/orders/1'\ndef test_a(client):\n    client.get(URL)\n", "tested"),
    ("helper.py", "def carica(client):\n    client.get('/orders/1')\n", "uncertain"),
    ("test_a.py", "def test_a(client):\n    # client.get('/orders/1')\n    pass\n", "missing"),
    ("test_a.py", "@app.get('/orders/{id}')\ndef x(): ...\ndef test_a(): ...\n", "uncertain"),
    ("a.test.ts", "it('a', () => { fetch('/orders/1', { method: 'POST' }); });", "missing"),
    ("a.test.ts", "it('a', () => { fetch('/orders/1', opzioni); });", "uncertain"),
])
def test_not_clearly_tested(project_root, name, text, expected):
    assert covered(project_root, name, text, "GET /orders/{id}") == {"GET /orders/{id}": expected}


def test_most_specific_operation_wins(project_root):
    out = covered(project_root, "test_a.py", "def test_a(client):\n    client.get('/orders/export')\n",
                 "GET /orders/{id}", "GET /orders/export")
    assert out == {"GET /orders/{id}": "missing", "GET /orders/export": "tested"}


def test_test_code_is_not_an_implementation(project_root):
    _write(project_root, {"src/a.js": "const app = express(); app.get('/b', h);",
                          "src/a.test.js": "const app = express(); app.get('/a', h);\n"
                                           "it('a', () => request(app).get('/a'));"})
    _, _, out = apiimpl.check(project_root, _doc("GET /a"), "src", "src")
    assert out["operations"][0]["implementation"] == "missing"
    assert out["operations"][0]["test"] == "tested"


# ---------------------------------------------------------------- esito, tetti, script

FULL = {"c.json": json.dumps(_doc("GET /a", "POST /a")),
        "src/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"
                       "@app.get('/a')\ndef a(): ...\n@app.post('/a')\ndef b(): ...\n",
        "tests/test_a.py": "def test_a(client):\n    client.get('/a')\n    client.post('/a')\n"}
ARGS = ("--contract", "c.json", "--src", "src", "--tests", "tests")


def test_script_pass_and_fail(project_root, run_script):
    _write(project_root, FULL)
    code, out = run_script(SCRIPT, *ARGS)
    assert code == 0 and out["details"] == []
    _write(project_root, {"src/main.py": "from fastapi import FastAPI\napp = FastAPI()\n"
                                         "@app.get('/b')\ndef b(): ...\n",
                          "tests/test_a.py": "def test_a(client):\n    client.get('/a')\n"})
    code, out = run_script(SCRIPT, *ARGS)
    assert code == 1 and [(d["code"], d["where"]) for d in out["details"]] == [
        ("OPERATION_NOT_IMPLEMENTED", "GET /a"), ("OPERATION_NOT_IMPLEMENTED", "POST /a"),
        ("OPERATION_NOT_TESTED", "POST /a")]


def test_only_uncertain_is_not_run(project_root, run_script):
    _write(project_root, {**FULL, "src/main.py": FULL["src/main.py"].replace("FastAPI()", "crea()")})
    code, out = run_script(SCRIPT, *ARGS)
    assert code == 3 and {d["code"] for d in out["details"]} == {"OPERATION_NOT_VERIFIED"}


@pytest.mark.parametrize("change,expected", [
    ({"c.json": ""}, "CONTRACT_INVALID"), ({"c.json": json.dumps(_doc())}, "NO_OPERATIONS"),
    ({"src/main.py": None}, "NO_FILES")])
def test_empty_inputs(project_root, run_script, change, expected):
    _write(project_root, {k: v for k, v in {**FULL, **change}.items() if v is not None})
    (project_root / "src").mkdir(exist_ok=True)
    code, out = run_script(SCRIPT, *ARGS)
    assert code != 0 and out["details"][0]["code"] == expected


@pytest.mark.parametrize("src,expected", [("..", "INPUT_OUTSIDE_ROOT"), ("no", "PATH_NOT_FOUND")])
def test_bad_paths(project_root, run_script, src, expected):
    _write(project_root, FULL)
    code, out = run_script(SCRIPT, "--contract", "c.json", "--src", src, "--tests", "tests")
    assert code == 1 and out["details"][0]["code"] == expected


def test_huge_file_is_declared_and_uncertain(project_root):
    _write(project_root, {"src/a.py": "#" * 3_000_000, "tests/test_a.py": ""})
    status, details, out = apiimpl.check(project_root, _doc("GET /a"), "src", "tests")
    assert out["operations"][0]["implementation"] == "uncertain"
    assert "FILE_SKIPPED" in [d.code for d in details]


def test_links_are_not_followed(project_root, tmp_path):
    _write(project_root, FULL)
    (tmp_path / "x.py").write_text("", encoding="utf-8")
    try:
        os.symlink(tmp_path / "x.py", project_root / "src/x.py")
    except OSError:
        pytest.skip("collegamenti non disponibili")
    status, details, _ = apiimpl.check(project_root, _doc("GET /a"), "src", "tests")
    assert status == "pass" and [d.code for d in details] == ["FILE_SKIPPED"]


@pytest.mark.parametrize("name,text", [
    ("a.js", "const app = express();\n" + "app.get('/a', h);\n" * 60_000),
    ("a.js", "app.get(" * 200_000), ("a.go", 'r.Route("/a", func(r chi.Router) {\n' * 20_000),
    ("a.java", "@GetMapping(" * 100_000), ("a.cs", '[HttpGet("a")]' * 80_000),
    ("a.py", "from fastapi import *\n" + "".join(
        f"r{i} = APIRouter()\nr{i}.include_router(r{i + 1})\nr{i}.include_router(r{i + 1})\n"
        for i in range(3000)))],
    ids=["rotte", "aperte", "annidate", "java", "cs", "montaggi"])
def test_cost_is_linear(project_root, name, text):
    _write(project_root, {f"src/{name}": text, "tests/test_a.py": ""})
    start = time.monotonic()
    apiimpl.check(project_root, _doc("GET /b"), "src", "tests")
    assert time.monotonic() - start < 20


# ---------------------------------------------------------------- niente falsi "implementata"

@pytest.mark.parametrize("name,text,expected", [
    # due router con lo stesso nome in funzioni diverse
    ("a.js", "function a() { const r = express.Router(); r.get('/a', h); }\n"
             "const app = express();\napp.use('/x', r);", MAYBE),
    # client HTTP con lo stesso aspetto
    ("a.js", "const client = axios.create();\nclient.get('/a', { headers });", MAYBE),
    ("a.py", "client = httpx.Client()\nclient.get('/a')\n", NO),
    ("a.go", 'package a\nfunc f() { http.Get("/a") }', NO),
    ("a.cs", 'class A { async Task F() { await http.GetAsync("/a"); } }', NO),
    # commenti e stringhe
    ("a.go", 'package a\n// r.GET("/a", h)\n', NO),
    ("a.java", '@RestController\nclass A {\n  // @GetMapping("/a")\n  void x() {}\n}', NO),
    ("a.cs", '[ApiController]\npublic class A : ControllerBase {\n  /* [HttpGet("/a")] */\n}', NO),
    ("a.go", "package a\nfunc main() { r := chi.NewRouter(); r.Get(\"/A\", h) }", MAYBE),
    ("a.go", "package a\nfunc main() { r := chi.NewRouter(); r.Get(\"/a/\", h) }", MAYBE),
    # prefisso calcolato
    ("a.go", 'package a\nfunc main() { r := gin.New(); g := r.Group(base); g.GET("/a", h) }', MAYBE),
    ("a.cs", 'var app = builder.Build();\nvar g = app.MapGroup(p);\ng.MapGet("/a", h);', MAYBE),
    ("a.java", '@RestController\n@RequestMapping(Paths.BASE)\nclass A {\n  @GetMapping("/a")\n'
               "  void x() {}\n}", MAYBE),
    ("a.java", '@RestController\n@RequestMapping("${api.base}")\nclass A {\n  @GetMapping("/a")\n'
               "  void x() {}\n}", MAYBE),
    ("a.py", "from fastapi import APIRouter, FastAPI\napp = FastAPI()\n"
             "r = APIRouter(prefix=P)\n@r.get('/a')\ndef x(): ...\napp.include_router(r)\n", MAYBE),
    ("a.py", "from fastapi import APIRouter, FastAPI\napp = FastAPI(root_path='/v1')\n"
             "@app.get('/a')\ndef x(): ...\n", YES),
    ("a.ts", "@Controller(BASE)\nclass A {\n  @Get('a')\n  x() {}\n}\nNestFactory.create(M);", MAYBE),
    # codice senza rotte
    ("a.ts", "map.get('/a');", NO),
    ("a.ts", "export class A { @Input() a = '/a'; }", NO),
])
def test_doubtful_code(project_root, name, text, expected):
    # una rotta riconosciuta altrove: senza, tutto sarebbe incerto
    files = {name: text, "altra.js": "const app = express();\napp.get('/altra', h);"}
    assert impl(project_root, files, "GET /a") == {"GET /a": expected}


@pytest.mark.parametrize("name,text", [
    ("a.test.ts", "it('a', () => { nock('http://x').get('/a').reply(200); });"),
    ("a.test.ts", "it('a', () => { server.use(http.get('/a', () => HttpResponse.json({}))); });"),
    ("a.test.ts", "it('a', () => { const app = express(); app.get('/a', h); });"),
    ("a.test.ts", "it('a', async () => { await page.route('/a', x); });"),
    ("ATest.java", 'class T { @Test void a() { stubFor(get(urlEqualTo("/a"))); } }'),
    ("ATest.java", 'class T { @Test void a() { when(client.get("/a")).thenReturn(1); } }'),
    ("test_a.py", "def test_a(requests_mock):\n    requests_mock.get('/a')\n"),
    ("test_a.py", "def test_a():\n    responses.add(responses.GET, 'http://x/a')\n"),
])
def test_doubles_are_not_requests(project_root, name, text):
    assert covered(project_root, name, text, "GET /a") != {"GET /a": "tested"}


@pytest.mark.parametrize("name,text,expected", [
    ("test_a.py", "def test_a(client):\n    client.request(method='GET', url='/a')\n", "tested"),
    ("test_a.py", "def test_a(client):\n    client.get(url='/a')\n", "tested"),
    ("test_a.py", "def test_a(client):\n    client.get('/v1/a')\n", "tested"),
    ("test_a.py", "def test_a(d):\n    d.get('a')\n", "uncertain"),
    ("test_a.py", "def test_a(client, x):\n    client.get(f'/{x}')\n", "uncertain"),
    ("test_a.py", "import pytest\n@pytest.mark.parametrize('u', ['/a'])\ndef test_a(client, u):\n"
                  "    client.get(u)\n", "uncertain"),
    ("test_a.py", "def test_a(:\n", "uncertain"),
    ("a.test.ts", "it('a', () => app.inject({ method: 'GET', url: '/a' }));", "tested"),
    ("a.test.ts", "it('a', () => axios({ method: 'post', url: '/a' }));", "missing"),
    ("a.test.ts", "it('a', () => fetch('/a', { headers }));", "tested"),
    ("a.test.ts", "it('a', () => fetch('/a', { method }));", "uncertain"),
    ("a.test.ts", "it('a', () => fetch('/a', { ...opts }));", "uncertain"),
    ("a.test.ts", "it('a', () => { const u = '/' + nome; });", "uncertain"),
    ("ATest.java", 'class T { @Test void a() { client.get().uri("/a").exchange(); } }', "tested"),
    ("ATest.java", 'class T { @Test void a() { rest.getForEntity("/a", String.class); } }', "tested"),
    ("ATest.java", 'class T { @Test void a() { rest.exchange("/a", HttpMethod.GET, null); } }',
     "tested"),
    ("ATest.java", 'class T { @Test void a() { given().when().get("/a"); } }', "tested"),
    ("ATests.cs", 'class T { [Fact] public async Task A() { await http.SendAsync(new HttpRequestMessage('
                  'HttpMethod.Get, "/a")); } }', "tested"),
])
def test_requests(project_root, name, text, expected):
    servers = [{"url": "/v1"}]
    assert covered(project_root, name, text, "GET /a", servers=servers) == {"GET /a": expected}


# ---------------------------------------------------------------- niente falsi "assente"

GO_MAIN = "package main\nfunc main() {\n  mux := http.NewServeMux()\n  %s\n}\n"


@pytest.mark.parametrize("name,text,operation", [
    ("urls.py", "from django.urls import path\nurlpatterns = [path('orders', v)]\n", "GET /orders"),
    ("a.py", "from starlette.routing import Route\nroutes = [Route('/orders', h)]\n", "GET /orders"),
    ("A.java", '@Path("/orders")\npublic class A { @GET public String a() { return ""; } }',
     "GET /orders"),
    ("A.java", 'class A { RouterFunction<R> r() { return route().GET("/orders", h).build(); } }',
     "GET /orders"),
    ("a.js", "const f = require('fastify')();\nf.route({ method: 'GET', url: '/orders' });",
     "GET /orders"),
    ("a.rb", "get '/orders' do\nend\n", "GET /orders"),
    ("A.java", "@RestController\nclass A implements OrdersApi {\n  @GetMapping(\"/b\")\n"
               "  void b() {}\n}", "GET /orders"),
    ("O.cs", '[Route("api/v{version:apiVersion}/orders")]\npublic class O : ControllerBase {\n'
             "  [HttpGet] public object A() => 1;\n}", "GET /api/v1/orders"),
    ("O.cs", '[Route("orders")]\npublic class O : ControllerBase {\n'
             '  [AcceptVerbs("GET")] public object A() => 1;\n}', "GET /orders"),
    ("a.go", GO_MAIN % 'mux.HandleFunc("/orders/", h)', "GET /orders/{id}"),
    ("a.go", GO_MAIN % 'mux.HandleFunc("GET /orders/{resto...}", h)', "GET /orders/{id}"),
    ("a.go", GO_MAIN % 'r := chi.NewRouter(); r.Get("/orders/*", h)', "GET /orders/{id}"),
    ("a.go", GO_MAIN % 'r := mux.NewRouter(); r.Methods("GET").Path("/orders").HandlerFunc(h)',
     "GET /orders"),
    ("a.js", "const app = express();\napp.use('/orders', createProxyMiddleware({}));",
     "GET /orders/{id}"),
    ("a.js", "const app = express();\napp.all('/orders/*', h);", "GET /orders/{id}"),
    ("a.js", "const app = express();\napp.get('/files/:nome.:ext', h);", "GET /files/{nome}"),
])
def test_unread_forms_are_uncertain(project_root, name, text, operation):
    files = {name: text, "altra.js": "const app = express();\napp.get('/altra', h);"}
    assert impl(project_root, files, operation) == {operation: MAYBE}


def test_no_route_recognized_is_explained(project_root):
    assert impl(project_root, {"a.py": "x = 1\n"}, "GET /a") == {"GET /a": MAYBE}
    _, details, _ = apiimpl.check(project_root, _doc("GET /a"), "src", "tests")
    assert any("nessuna rotta riconosciuta" in d.message for d in details)


def test_flask(project_root):
    files = {"app/__init__.py": "", "app/orders.py": """
from flask import Blueprint
bp = Blueprint("orders", __name__, url_prefix="/orders")
@bp.route("/<int:order_id>", methods=["GET", "PUT"])
def one(order_id): ...
@bp.get("/")
def many(): ...
""", "app/main.py": """
from flask import Flask
from app.orders import bp
app = Flask(__name__)
@app.route("/salute")
def health(): ...
app.register_blueprint(bp)
"""}
    assert impl(project_root, files, "GET /orders/{id}", "PUT /orders/{id}", "GET /orders/",
                "GET /salute", "POST /salute", "GET /{id}") == {
        "GET /orders/{id}": YES, "PUT /orders/{id}": YES, "GET /orders/": YES, "GET /salute": YES,
        "POST /salute": NO, "GET /{id}": NO}
    files["app/main.py"] = files["app/main.py"].replace("blueprint(bp)",
                                                        "blueprint(bp, url_prefix='/v2')")
    assert impl(project_root, files, "GET /v2/{id}", "GET /orders/{id}") == {
        "GET /v2/{id}": YES, "GET /orders/{id}": NO}


def test_go_strip_prefix_makes_the_file_uncertain(project_root):
    code = """package main
func main() {
	api := http.NewServeMux()
	api.HandleFunc("GET /orders", h)
	mux := http.NewServeMux()
	mux.Handle("/v1/", http.StripPrefix("/v1", api))
}
"""
    assert impl(project_root, {"main.go": code}, "GET /v1/orders", "GET /orders") == {
        "GET /v1/orders": MAYBE, "GET /orders": MAYBE}


@pytest.mark.parametrize("name,text", [
    ("O.cs", "public record Order(int Id, string Nome);\n[ApiController]\n"
             '[Route("orders")]\npublic class O : ControllerBase {\n'
             '  [HttpGet("{id}")] public object A(int id) => 1;\n}'),
    ("O.kt", 'data class Order(val id: Int)\n@RestController\n@RequestMapping("/orders")\n'
             'class O {\n  @GetMapping("/{id}")\n  fun a() = 1\n}'),
])
def test_class_without_a_body(project_root, name, text):
    assert impl(project_root, {name: text}, "GET /orders/{id}", "GET /{id}") == {
        "GET /orders/{id}": YES, "GET /{id}": NO}


# ---------------------------------------------------------------- solo i test vivi

@pytest.mark.parametrize("name,text", [
    ("test_a.py", "import pytest\n@pytest.mark.skip\ndef test_a(client):\n    client.get('/a')\n"),
    ("test_a.py", "import pytest\npytestmark = pytest.mark.skip\ndef test_a(client):\n"
                  "    client.get('/a')\n"),
    ("test_a.py", "def carica(client):\n    client.get('/a')\ndef test_a(): ...\n"),
    ("test_a.py", "def test_a(client):\n    def mai():\n        client.get('/a')\n"),
    ("test_a.py", "def test_a(cache):\n    cache.get('/a')\n"),
    ("test_a.py", "def test_a(redis_client):\n    redis_client.get('/a')\n"),
    ("test_a.py", "def test_a():\n    requests.get('https://api.example.com/a')\n"),
    ("test_a.py", "def test_a(client):\n    client.get(f'{BASE}/a')\n"),
    ("a.test.ts", "it.skip('a', () => { request(app).get('/a'); });"),
    ("a.test.ts", "describe.skip('g', () => { it('a', () => { request(app).get('/a'); }); });"),
    ("a.test.ts", "function mai() { request(app).get('/a'); }\nit('a', () => {});"),
    ("a.test.ts", "it('a', () => { cache.get('/a'); });"),
    ("a.test.ts", "it('a', () => { fetch('https://api.example.com/a'); });"),
    ("ATest.java", 'class T { @Disabled @Test void a() { mvc.perform(get("/a")); } }'),
    ("ATest.java", 'class T { void aiuto() { mvc.perform(get("/a")); } @Test void a() {} }'),
    ("ATests.cs", 'class T { [Fact(Skip = "x")] public void A() { client.GetAsync("/a"); } }'),
    ("a_test.go", 'func TestA(t *testing.T) { t.Skip(); '
                  'r.ServeHTTP(w, httptest.NewRequest("GET", "/a", nil)) }'),
])
def test_requests_outside_a_live_test_are_uncertain(project_root, name, text):
    assert covered(project_root, name, text, "GET /a") == {"GET /a": "uncertain"}


@pytest.mark.parametrize("call", ["api.post('/a', { nome: 'x' })", "client.post('/a', body)",
                                  "axios.post('/a', { x: 1 }, { headers })"])
def test_js_request_with_a_body_is_not_a_declaration(project_root, call):
    text = f"it('a', async () => {{ await {call}; }});"
    assert covered(project_root, "a.test.ts", text, "POST /a") == {"POST /a": "tested"}


@pytest.mark.parametrize("name,text,expected", [
    ("test_a.py", "def test_a():\n    client = httpx.Client(base_url='https://api.example.com')\n"
                  "    client.get('/a')\n", "uncertain"),
    ("test_a.py", "def test_a():\n    client = httpx.Client(base_url=BASE)\n"
                  "    client.get('/a')\n", "uncertain"),
    ("test_a.py", "async def test_a():\n    async with AsyncClient(base_url='http://test') as c:\n"
                  "        await c.get('/a')\n", "tested"),
    ("a.test.ts", "it('a', () => request('https://api.example.com').get('/a'));", "uncertain"),
    ("a.test.ts", "it('a', () => request('http://localhost:3000').get('/a'));", "tested"),
    ("a.test.ts", "const api = axios.create({ baseURL: 'https://api.example.com' });\n"
                  "it('a', () => api.get('/a'));", "uncertain"),
    ("ATests.cs", 'class T { [Fact] public void A() { client.BaseAddress = '
                  'new Uri("https://api.example.com"); client.GetAsync("/a"); } }', "uncertain"),
])
def test_base_address_of_the_client(project_root, name, text, expected):
    assert covered(project_root, name, text, "GET /a") == {"GET /a": expected}


def test_ids_already_in_the_tests_do_not_count(project_root):
    text = "# REQ-0000\ndef test_a(): ...\ndef mai(client):\n    client.get('/a')\n"
    assert covered(project_root, "test_a.py", text, "GET /a") == {"GET /a": "uncertain"}
