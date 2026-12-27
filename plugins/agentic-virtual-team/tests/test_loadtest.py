"""`load-test.py`: k6 solo in staging, esito confrontato con gli NFR. k6 finto."""
import json

import pytest

from avt import loadtest, tools
from avt.errors import AvtError

NFR = """# Requisiti

## Requisiti non funzionali

### NFR-0004 — Tempo di risposta
- **Categoria:** prestazioni
- **Misura:** 95° percentile ≤ 300 ms con 50 utenti contemporanei
- **Come si verifica:** k6
- **Stato:** approvato

### NFR-0007 — Tempo sotto carico
- **Misura:** p95 di 300 ms con 100 richieste al secondo
- **Stato:** approvato

### NFR-0008 — Tempo con utenti
- **Misura:** p95 di 300 ms con utenti contemporanei: 50
- **Stato:** approvato

### NFR-0005 — Errori
- **Misura:** meno dell'1 % di richieste fallite
- **Stato:** approvato

### NFR-0006 — Vecchio
- **Misura:** 95° percentile ≤ 300 ms
- **Stato:** rimosso
"""
P95 = {"requirement": "NFR-0004", "measure": "latency_p95", "limit": "300 ms"}
ERRORS = {"requirement": "NFR-0005", "measure": "error_rate", "limit": "1 %"}
SCRIPT = "import http from 'k6/http';\nexport default () => { http.get(__ENV.AVT_TARGET_URL); }\n"
STAGING, PROD = "https://staging.example.test", "https://app.example.com"


def metrics(p95=250.0, failed=0.0, count=5000, vus=50, **extra):
    return {"metrics": {"http_req_duration": {"avg": 100.0, "p(50)": 90.0, "p(95)": p95, "p(99)": 400.0},
                        "http_req_failed": {"value": failed}, "http_reqs": {"count": count, "rate": 80.0},
                        "vus": {"value": 1, "min": 1, "max": vus}, **extra}}


class K6:
    def __init__(self, monkeypatch, summary=None, **answer):
        self.summary, self.answer, self.calls = summary, answer, []
        monkeypatch.setattr(tools, "run", self)

    def __call__(self, argv, cwd, timeout_s, env=None):
        self.calls.append((argv, env))
        if self.summary is not None:
            with open(argv[argv.index("--summary-export") + 1], "w", encoding="utf-8") as handle:
                handle.write(self.summary if isinstance(self.summary, str) else json.dumps(self.summary))
        spec = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False, "truncated": False,
                "missing": False, **self.answer}
        return tools.ToolRun("k6", argv, duration_ms=1, **spec)


def configure(root, **changes):
    data = {"environments": {"dev": "http://localhost:8000", "staging": STAGING, "production": PROD},
            "dast_allowlist": [STAGING, "http://localhost:8000"], **changes}
    folder = root / ".team-memory/config"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "project.yaml").write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def project(project_root):
    configure(project_root)
    folder = project_root / ".team-memory/progetto/requisiti"
    folder.mkdir(parents=True)
    (folder / "requisiti.md").write_text(NFR, encoding="utf-8")
    (project_root / "carico.js").write_text(SCRIPT, encoding="utf-8")
    return project_root


def run(root, *thresholds, env="staging"):
    (root / "soglie.yaml").write_text(json.dumps({"thresholds": list(thresholds or (P95, ERRORS))}),
                                      encoding="utf-8")
    return loadtest.check(root, "carico.js", env, "soglie.yaml")


def codes(result):
    return [d.code for d in result[1]]


def test_requirements_met(project, monkeypatch):
    monkeypatch.setenv("K6_OUT", "cloud")
    k6 = K6(monkeypatch, metrics())
    status, details, extra = run(project)
    assert (status, details) == ("pass", []) and extra["results"][0]["measured"] == 250.0
    argv, env = k6.calls[0]
    assert env["AVT_TARGET_URL"] == STAGING and env["K6_OUT"] is None
    assert argv[argv.index("--max-redirects") + 1] == "0"
    assert argv[argv.index("--block-hostnames") + 1] == "app.example.com"


@pytest.mark.parametrize("summary,where", [(metrics(p95=300.1), "NFR-0004"),
                                           (metrics(failed=0.011), "NFR-0005")])
def test_requirement_not_met(project, monkeypatch, summary, where):
    K6(monkeypatch, summary)
    status, details, _ = run(project)
    assert status == "fail" and [(d.code, d.where) for d in details] == [("NFR_NOT_MET", where)]


@pytest.mark.parametrize("environments,env", [
    ({}, "production"),
    ({"staging": PROD}, "staging"), ({"staging": "http://APP.example.com."}, "staging"),
    ({"staging": PROD + ":8443"}, "staging"),  # stessa macchina, altra porta
    ({"staging": "http://[::ffff:10.0.0.1]", "production": "http://10.0.0.1"}, "staging")])
def test_never_production(project, monkeypatch, environments, env):
    k6 = K6(monkeypatch, metrics())
    envs = {"staging": STAGING, "production": PROD, **environments}
    configure(project, environments=envs, dast_allowlist=list(envs.values()))
    with pytest.raises(AvtError) as caught:
        run(project, env=env)
    assert caught.value.code == "PRODUCTION_TARGET" and k6.calls == []


@pytest.mark.parametrize("changes,env,code", [
    ({}, "dev", "TARGET_NOT_ALLOWED"), ({}, "boh", "ARGS_INVALID"),
    ({"environments": 5}, "dev", "ARGS_INVALID"),
    ({}, "https://staging.example.test", "ARGS_INVALID"),
    ({"dast_allowlist": []}, "staging", "TARGET_NOT_ALLOWED"),
    ({"environments": {"staging": STAGING}}, "staging", "TARGET_NOT_ALLOWED"),
    ({"environments": {"staging": STAGING, "production": "boh"}}, "staging", "TARGET_NOT_ALLOWED")])
def test_target_not_allowed(project, monkeypatch, changes, env, code):
    k6 = K6(monkeypatch, metrics())
    configure(project, **changes)
    with pytest.raises(AvtError) as caught:
        run(project, env=env)
    assert caught.value.code == code and k6.calls == []


@pytest.mark.parametrize("script,code", [
    (SCRIPT + "http.get('https://app.example.com/ordini')", "PRODUCTION_TARGET"),
    (SCRIPT + "http.get('https://altro.example.org')", "TARGET_NOT_ALLOWED"),
    ("http.get('https://staging.example.test')", "TARGET_NOT_ALLOWED")])
def test_script_with_its_own_address(project, monkeypatch, script, code):
    k6 = K6(monkeypatch, metrics())
    (project / "carico.js").write_text(script, encoding="utf-8")
    with pytest.raises(AvtError) as caught:
        run(project)
    assert caught.value.code == code and k6.calls == []


@pytest.mark.parametrize("summary", [None, metrics(count=0), metrics(count=99), {"metrics": {}}, "{}"])
def test_no_measurements(project, monkeypatch, summary):
    K6(monkeypatch, summary)
    result = run(project)
    assert result[0] == "not_run" and codes(result) == ["NOT_ENOUGH_DATA"]


@pytest.mark.parametrize("summary,thresholds", [
    (metrics(vus=10), (P95, ERRORS)),  # il requisito chiede 50 utenti
    (metrics(failed=0.5), (P95,)),  # errori veloci: la latenza non dice nulla
    (metrics(p95="250"), (P95, ERRORS)), (metrics(p95=None), (P95, ERRORS)),
    (metrics(p95=float("inf")), (P95, ERRORS)), (metrics(p95=float("nan")), (P95, ERRORS)),
    (metrics(), ({**P95, "requirement": "NFR-0007"}, ERRORS)),  # 80 richieste al secondo
    (metrics(), ({**P95, "requirement": "NFR-0008"}, ERRORS)),  # carico scritto in un modo non letto
    (metrics(), ({**P95, "limit": "500 ms"}, ERRORS)),  # soglia allargata rispetto al requisito
    (metrics(), ({**P95, "measure": "latency_p99"}, ERRORS))])
def test_not_comparable(project, monkeypatch, summary, thresholds):
    K6(monkeypatch, summary)
    result = run(project, *thresholds)
    assert result[0] == "not_run" and "NFR_NOT_COMPARABLE" in codes(result)


@pytest.mark.parametrize("answer,status,code", [
    ({"missing": True, "returncode": None}, "not_run", "TOOL_NOT_INSTALLED"),
    ({"timed_out": True, "returncode": None}, "error", "TOOL_TIMEOUT"),
    ({"returncode": 107, "stderr": "script exception"}, "error", "TOOL_ERROR"),
    ({"returncode": 99}, "fail", "NFR_NOT_MET")])
def test_k6_exit(project, monkeypatch, answer, status, code):
    K6(monkeypatch, metrics(), **answer)
    result = run(project)
    assert result[0] == status and codes(result) == [code]


@pytest.mark.parametrize("change", [
    {"measure": "cpu"}, {"limit": 300}, {"limit": "300"}, {"limit": "300 %"}, {"requirement": "REQ-1"},
    {"altro": 1}])
def test_invalid_thresholds(project, monkeypatch, change):
    k6 = K6(monkeypatch, metrics())
    with pytest.raises(AvtError) as caught:
        run(project, {**P95, **change})
    assert caught.value.code == "INPUT_INVALID" and k6.calls == []


def test_unknown_or_removed_requirement(project, monkeypatch):
    k6 = K6(monkeypatch, metrics())
    for wrong in ("NFR-0099", "NFR-0006"):
        result = run(project, {**P95, "requirement": wrong})
        assert result[0] == "fail" and codes(result) == ["REQ_NOT_FOUND"]
    assert k6.calls == []


def test_cli_refuses_production(project, run_script):
    (project / "soglie.yaml").write_text(json.dumps({"thresholds": [P95]}), encoding="utf-8")
    code, data = run_script("skills/observability-sre/scripts/load-test.py", "--script", "carico.js",
                            "--env", "production", "--thresholds", "soglie.yaml")
    assert code == 1 and data["details"][0]["code"] == "PRODUCTION_TARGET"


@pytest.mark.parametrize("production,blocked", [
    ("http://10.0.0.1", "10.0.0.1/32"), ("http://[2001:db8::1]", "2001:db8::1/128")])
def test_production_address_is_blocked_by_ip(project, monkeypatch, production, blocked):
    k6 = K6(monkeypatch, metrics())
    configure(project, environments={"staging": STAGING, "production": production})
    assert run(project)[0] == "pass"
    argv = k6.calls[0][0]
    assert argv[argv.index("--blacklist-ip") + 1] == blocked


# ---------------------------------------------------------------- lettura della Misura

def measure(root, monkeypatch, text, summary=None, **threshold):
    """Esito, codici e avvii di k6 con `text` come Misura di NFR-0004."""
    path = root / ".team-memory/progetto/requisiti/requisiti.md"
    path.write_text(NFR.replace("95° percentile ≤ 300 ms con 50 utenti contemporanei", text), encoding="utf-8")
    k6 = K6(monkeypatch, summary or metrics())
    result = run(root, {**P95, **threshold}, ERRORS)
    return result[0], codes(result), len(k6.calls)


def test_the_three_wrong_comparisons(project, monkeypatch):
    refused = ("not_run", ["NFR_NOT_COMPARABLE"], 0)
    # p95 confrontato con la soglia del p99
    assert measure(project, monkeypatch, "95° percentile ≤ 300 ms, 99° percentile ≤ 800 ms",
                   metrics(p95=700), limit="800 ms") == refused
    # media al posto del p95
    assert measure(project, monkeypatch, "95° percentile ≤ 300 ms", metrics(p95=2000),
                   measure="latency_avg") == refused
    # la quota di richieste riuscite letta come quota di errori
    assert measure(project, monkeypatch, "almeno il 99 % delle richieste riuscite", metrics(failed=0.5),
                   measure="error_rate", limit="99 %") == refused


@pytest.mark.parametrize("text,threshold", [
    ("p95 ≤ 300 ms", {}), ("p95 degli eventi ≤ 300 ms", {}), ("p95 al massimo 300 ms", {}), ("95º percentile entro i 300 ms.", {}),
    ("con 50 utenti contemporanei, p95 non oltre 300 ms", {}), ("p95 <= 0,3 s", {"limit": "0.3 s"}),
    ("tempo di risposta in media ≤ 300 ms", {"measure": "latency_avg"}),
    ("99° percentile < 800 ms con 50 utenti", {"measure": "latency_p99", "limit": "800 ms"}),
    ("richieste fallite sotto l'1 %", {"measure": "error_rate", "limit": "1 %"}),
    ("il 95% delle richieste risponde entro 300 ms", {}), ("almeno il 95 % delle risposte in meno di 300 ms", {}),
    ("95% delle risposte sotto 1 s con 50 utenti contemporanei", {"limit": "1 s"}),
    ("95° percentile entro 2 secondi", {"limit": "2 s"}), ("p95 ≤ 300 millisecondi", {}),
    ("95° percentile delle risposte API ≤ 300 ms (50 utenti attivi).", {}),
    ("p95 non superiore a 300 ms con 50 utenti simultanei", {}), ("p95 massimo 300 ms, con un carico di 50 utenti", {}),
    ("con 50 utenti contemporanei il 95° percentile è ≤ 300 ms", {}),
    ("tempo medio di risposta non superiore a 200 ms", {"measure": "latency_avg", "limit": "200 ms"}),
    ("tempo di risposta medio massimo 200 ms", {"measure": "latency_avg", "limit": "200 ms"}),
    ("errori sotto lo 0,1%", {"measure": "error_rate", "limit": "0,1 %"}),
    ("tasso di errore inferiore all'1% con 50 utenti", {"measure": "error_rate", "limit": "1 %"}),
    ("meno dell'1 % di errori", {"measure": "error_rate", "limit": "1 %"}),
    ("almeno 80 richieste al secondo", {"measure": "throughput", "limit": "80 richieste/s"}),
    ("almeno 80 req/s", {"measure": "throughput", "limit": "80 richieste/s"}),
    ("almeno 80 richieste/s", {"measure": "throughput", "limit": "80 richieste/s"})])
def test_accepted_forms(project, monkeypatch, text, threshold):
    assert measure(project, monkeypatch, text, **threshold) == ("pass", [], 1)


@pytest.mark.parametrize("text", [
    "p95 ≤ 300 ms con 10 000 utenti", "p95 ≤ 300 ms con 10.000 utenti", "p95 ≤ 300 ms con 10\u00a0000 utenti",
    "p95 ≤ 300 ms con 500 rps", "p95 ≤ 300 ms con 6000 richieste al minuto", "p95 ≤ 300 ms con 80 richieste/s",
    "p95 ≤ 300 ms con 50 sessioni", "p95 ≤ 300 ms con 50 connessioni", "p95 ≤ 300 ms con 50 VU",
    "p95 ≤ 300 ms con 50 utenti al minuto", "p95 ≤ 300 ms con 5k utenti", "p95 ≤ 300 ms con mille utenti",
    "p95 ≤ 300 ms, 5 utenti amministratori e 500 utenti contemporanei",
    "p95 ≤ 300 ms con 5 utenti, poi 500 utenti", "p95 ≤ 300 ms con ½ milione di utenti", "p95 ≤ 300 ms con ½ carico",
    "p95 ≤ 300 ms e 500 ms al massimo", "p95 ≤ 300 ms, ≤ 500 ms per la ricerca", "p95 e p99 ≤ 300 ms",
    "p95 300 ms", "p95 = 300 ms", "p95 ≥ 300 ms", "p95 almeno 300 ms", "p95 non meno di 300 ms",
    "p95 non entro 300 ms", "p95 ≤ 300", "p95 ≤ 300 s", "p95 ≤ 0,3 s", "p95 ≤ 1.300 ms", "p95 ≤ 300 ms/pagina",
    "≤ 300 ms", "in media ≤ 300 ms", "p95 in media ≤ 300 ms", "p90 ≤ 300 ms", "p95.5 ≤ 300 ms",
    "novantacinquesimo percentile ≤ 300 ms", "p95 ≤ 300 ms nel 2027", "p95 rapido",
    # dopo il limite solo il carico
    "p95 ≤ 300 ms con cinquanta clienti contemporanei", "p95 ≤ 300 ms con venti richieste contemporanee",
    "p95 ≤ 300 ms con traffico doppio del normale", "p95 ≤ 300 ms e nessun errore", "p95 ≤ 300 ms nel mese",
    "p95 ≤ 300 ms per mezz'ora di carico", "p95 ≤ 300 ms, picco compreso", "p95 ≤ 300 ms con 50 utenti nel mese",
    "p95 ≤ 300 ms per la ricerca con 50 utenti", "p95 ≤ 300 ms con 50 utenti e nessun errore",
    # prima del limite nessuna quantità non letta
    "con cinquanta clienti p95 ≤ 300 ms",
    "con una trentina di operatori, p95 ≤ 300 ms", "con una cinquantina di operatori, p95 ≤ 300 ms",
    "con ventuno operatori, p95 ≤ 300 ms", "con ventotto operatori, p95 ≤ 300 ms",
    "con migliaia di ordini p95 ≤ 300 ms", "con quarantuno operatori, p95 ≤ 300 ms", "p95 mensile ≤ 300 ms",
    "p95 settimanale ≤ 300 ms", "p95 annuale ≤ 300 ms", "p95 giornaliero ≤ 300 ms", "con ½ banda p95 ≤ 300 ms",
    "con 5 utenti, p95 ≤ 300 ms con 50 utenti", "quasi 95% delle richieste entro 300 ms",
    "tempo del 95% delle richieste entro 300 ms", "sotto traffico doppio p95 ≤ 300 ms", "nel mese p95 ≤ 300 ms",
    "con venti richieste contemporanee p95 ≤ 300 ms", "per mezz'ora, p95 ≤ 300 ms", "nessun errore e p95 ≤ 300 ms",
    "con 50 utenti il giorno p95 ≤ 300 ms", "con 50 utenti amministratori p95 ≤ 300 ms",
    "meno del 95% delle richieste entro 300 ms", "il 95% delle richieste fallite entro 300 ms",
    "il 95% delle richieste oltre 300 ms", "il 95% delle richieste almeno 300 ms", "il 95% degli ordini entro 300 ms"])
def test_measure_not_understood(project, monkeypatch, text):
    assert measure(project, monkeypatch, text) == ("not_run", ["NFR_NOT_COMPARABLE"], 0)


@pytest.mark.parametrize("text,measure_name,limit", [
    ("tempo medio di risposta ≤ 1.300 ms", "latency_avg", "1.300 ms"), ("mediana ≤ 300 ms", "latency_avg", "300 ms"), ("≤ 300 ms", "latency_avg", "300 ms"),
    ("p50 in media ≤ 300 ms", "latency_avg", "300 ms"),
    ("≤ 1 % di richieste riuscite", "error_rate", "1 %"), ("≤ 1 %", "error_rate", "1 %"),
    ("≤ 1 % di richieste non fallite", "error_rate", "1 %"), ("almeno l'1 % di errori", "error_rate", "1 %"),
    ("tempo ≤ 300 ms per file di dimensione media", "latency_avg", "300 ms"),
    ("per file di dimensione media ≤ 300 ms", "latency_avg", "300 ms"),
    ("tempo medio con file di dimensione media ≤ 300 ms", "latency_avg", "300 ms"),
    ("errori ≤ 1 % nel mese", "error_rate", "1 %"), ("timeout ≤ 1 % degli errori", "error_rate", "1 %"), ("meno dell'1 % di richieste lente", "error_rate", "1 %"),
    ("al massimo 80 richieste/s", "throughput", "80 richieste/s")])
def test_measure_of_another_kind(project, monkeypatch, text, measure_name, limit):
    assert measure(project, monkeypatch, text, measure=measure_name, limit=limit) == (
        "not_run", ["NFR_NOT_COMPARABLE"], 0)


def test_message_says_what_was_not_understood(project, monkeypatch):
    K6(monkeypatch, metrics())
    details = run(project, {**P95, "requirement": "NFR-0007"}, ERRORS)[1]
    assert "300" in details[0].message and "95° percentile ≤ 300 ms con 50 utenti" in details[0].message


def test_text_not_interpreted_is_always_shown(project, monkeypatch):
    path = project / ".team-memory/progetto/requisiti/requisiti.md"
    text = "95° percentile delle risposte API di ricerca ≤ 300 ms con 50 utenti contemporanei"
    path.write_text(NFR.replace("95° percentile ≤ 300 ms con 50 utenti contemporanei", text), encoding="utf-8")
    for summary, status in ((metrics(), "pass"), (metrics(count=1), "not_run")):
        K6(monkeypatch, summary)
        result = run(project)
        assert result[0] == status and result[2]["results"][0]["text"] == text
        assert result[2]["results"][0]["not_interpreted"] == "delle risposte api di ricerca"
        assert result[2]["results"][1]["not_interpreted"] == ""


def test_message_quotes_the_tail(project, monkeypatch):
    K6(monkeypatch, metrics())
    path = project / ".team-memory/progetto/requisiti/requisiti.md"
    path.write_text(NFR.replace("con 50 utenti contemporanei", "e nessun errore"), encoding="utf-8")
    assert "«e nessun errore»" in run(project)[1][0].message


def test_strict_limit(project, monkeypatch):
    assert measure(project, monkeypatch, "p95 < 300 ms", metrics(p95=300.0))[1] == ["NFR_NOT_MET"]
    assert measure(project, monkeypatch, "p95 ≤ 300 ms", metrics(p95=300.0))[1] == []


# ---------------------------------------------------------------- lo script non cambia destinazione

@pytest.mark.parametrize("line", [
    "http.get(__ENV.AVT_TARGET_URL, {redirects: 10})", "const p = {'redirects': 10}",
    "export const options = {hosts: {'staging.example.test': '203.0.113.9'}}", "options['hosts'] = x",
    "export const options = {maxRedirects: 10}", "export const options = {h\\u006fsts: x}",
    "const a = 'K6_HOSTS'", "options = {'h\\x6fsts': x}", "options = {h\\u{6f}sts: x}"])
def test_script_that_changes_destination(project, monkeypatch, line):
    k6 = K6(monkeypatch, metrics())
    (project / "carico.js").write_text(SCRIPT + line, encoding="utf-8")
    with pytest.raises(AvtError) as caught:
        run(project)
    assert caught.value.code == "TARGET_NOT_ALLOWED" and k6.calls == []


def test_user_configuration_of_k6_is_not_used(project, monkeypatch):
    seen = []

    class Runner(K6):
        def __call__(self, argv, cwd, timeout_s, env=None):
            with open(argv[argv.index("--config") + 1], encoding="utf-8") as handle:
                seen.append(handle.read())
            return super().__call__(argv, cwd, timeout_s, env)

    Runner(monkeypatch, metrics())
    assert run(project)[0] == "pass" and json.loads(seen[0]) == {}


def test_repeated_key_in_thresholds(project, monkeypatch):
    k6 = K6(monkeypatch, metrics())
    (project / "soglie.yaml").write_text(
        'thresholds:\n  - {requirement: NFR-0004, measure: latency_p95, limit: "900 ms", limit: "300 ms"}\n',
        encoding="utf-8")
    with pytest.raises(AvtError) as caught:
        loadtest.check(project, "carico.js", "staging", "soglie.yaml")
    assert caught.value.code == "INPUT_INVALID" and k6.calls == []


def test_escaped_production_host(project, monkeypatch):
    k6 = K6(monkeypatch, metrics())
    (project / "carico.js").write_text(SCRIPT + "http.get('https://\\x61pp.example.com')", encoding="utf-8")
    with pytest.raises(AvtError) as caught:
        run(project)
    assert caught.value.code == "PRODUCTION_TARGET" and k6.calls == []


def test_proxy_is_not_used(project, monkeypatch):
    """Dietro un proxy k6 non controlla più il nome vietato."""
    names = ("HTTP_PROXY", "https_proxy", "ALL_PROXY")
    for name in names:
        monkeypatch.setenv(name, "http://proxy.example.net:3128")
    k6 = K6(monkeypatch, metrics())
    assert run(project)[0] == "pass"
    removed = {name.upper() for name, value in k6.calls[0][1].items() if value is None}
    assert {name.upper() for name in names} <= removed


@pytest.mark.parametrize("staging,blocked", [
    (STAGING, ["app.example.com", "*.app.example.com"]),
    ("https://staging.app.example.com", ["app.example.com"])])  # il jolly bloccherebbe lo staging
def test_subdomains_of_production(project, monkeypatch, staging, blocked):
    configure(project, environments={"staging": staging, "production": PROD}, dast_allowlist=[staging])
    k6 = K6(monkeypatch, metrics())
    assert run(project)[0] == "pass"
    argv = k6.calls[0][0]
    assert [b for a, b in zip(argv, argv[1:]) if a == "--block-hostnames"] == blocked


@pytest.mark.parametrize("text,failed,expected", [
    ("errori ≤ 1 %", 0.01, []), ("errori < 1 %", 0.01, ["NFR_NOT_MET"]), ("errori ≤ 3 %", 0.03, []),
    ("errori < 3 %", 0.03, ["NFR_NOT_MET"]), ("errori ≤ 1 %", 0.0100001, ["NFR_NOT_MET"])])
def test_exactly_at_the_limit(project, monkeypatch, text, failed, expected):
    path = project / ".team-memory/progetto/requisiti/requisiti.md"
    path.write_text(NFR.replace("meno dell'1 % di richieste fallite", text), encoding="utf-8")
    K6(monkeypatch, metrics(failed=failed))
    assert codes(run(project, {**ERRORS, "limit": text[-3:]})) == expected


# ---------------------------------------------------------------- condizioni fuori dalla riga della Misura

@pytest.mark.parametrize("extra", [
    "\n  - con 5000 utenti contemporanei", "\n  1. nessun errore", "\n- con 5000 utenti contemporanei",
    "\ncon 5000 utenti contemporanei", "\n\ncon 5000 utenti", "\n- **Misura:** 95° percentile ≤ 300 ms",
    "\n- **Condizioni:** a\n- **Condizioni:** b", "\n#### Condizioni", "\n| utenti | 5000 |",
    "\n```\n5000 utenti\n```", "\n- **Condizioni** 5000 utenti"])
def test_condition_outside_the_line(project, monkeypatch, extra):
    assert measure(project, monkeypatch, "95° percentile ≤ 300 ms" + extra) == (
        "not_run", ["NFR_NOT_COMPARABLE"], 0)


def test_other_fields_are_shown(project, monkeypatch):
    path = project / ".team-memory/progetto/requisiti/requisiti.md"
    path.write_text(NFR.replace("con 50 utenti contemporanei\n", "con 50 utenti\n- **Condizioni:** rete lenta\n"
                                "  - catalogo pieno\n") + "\n---\n", encoding="utf-8")
    K6(monkeypatch, metrics())
    status, details, extra = run(project)
    assert (status, details) == ("pass", [])
    assert extra["results"][0]["not_interpreted"] == "Condizioni: rete lenta; catalogo pieno"


# ---------------------------------------------------------------- nomi ambigui: nel dubbio è produzione

WWW = "https://www.example.org"


def ambiguous(root, address, name="www", **changes):
    configure(root, environments={"staging": STAGING, "production": PROD, name: address},
              dast_allowlist=[STAGING, WWW], **changes)


@pytest.mark.parametrize("name", ["www", "demo", "1"])
def test_ambiguous_environment_is_production(project, monkeypatch, name):
    k6 = K6(monkeypatch, metrics())
    ambiguous(project, STAGING + ":8443", name)
    with pytest.raises(AvtError) as caught:
        run(project)
    assert caught.value.code == "PRODUCTION_TARGET" and k6.calls == []
    ambiguous(project, WWW, name)
    with pytest.raises(AvtError) as caught:
        run(project, env=name)
    assert caught.value.code == "PRODUCTION_TARGET"
    (project / "carico.js").write_text(SCRIPT + f"http.get('{WWW}/x')", encoding="utf-8")
    with pytest.raises(AvtError) as caught:
        run(project)
    assert caught.value.code == "PRODUCTION_TARGET" and k6.calls == []
    (project / "carico.js").write_text(SCRIPT, encoding="utf-8")
    assert run(project)[0] == "pass"
    argv = k6.calls[0][0]
    assert {"www.example.org", "app.example.com"} <= {
        argv[i + 1] for i, a in enumerate(argv) if a == "--block-hostnames"}


@pytest.mark.parametrize("name", ["demo", "product-demo"])  # il secondo contiene `prod`
def test_declared_non_production(project, monkeypatch, name):
    k6 = K6(monkeypatch, metrics())
    ambiguous(project, STAGING + ":8443", name, release={"non_production": [name]})
    assert run(project)[0] == "pass"
    assert "staging.example.test" not in k6.calls[0][0]
    with pytest.raises(AvtError) as caught:
        run(project, env=name)
    assert caught.value.code == "TARGET_NOT_ALLOWED"
    ambiguous(project, WWW, release={"non_production": ["production"]})
    with pytest.raises(AvtError) as caught:
        run(project)
    assert caught.value.code == "CONFIG_INVALID"


@pytest.mark.parametrize("address,code", [(None, None), ("", None), ("boh", "TARGET_NOT_ALLOWED")])
def test_ambiguous_environment_without_address(project, monkeypatch, address, code):
    K6(monkeypatch, metrics())
    ambiguous(project, address)
    if code is None:
        assert run(project)[0] == "pass"
        return
    with pytest.raises(AvtError) as caught:
        run(project)
    assert caught.value.code == code
