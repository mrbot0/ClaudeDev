"""Controlli di salute di un ambiente (piano 2D, P3): solo `GET`, solo l'indirizzo dichiarato in
`environments`, solo percorsi dichiarati. Un reindirizzamento non si segue; verso un altro host è un
errore, qualunque stato si attenda. Il corpo delle risposte non si legge."""

from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from avt import checks_target, config, httpget, inputs, options, releases
from avt.errors import AvtError
from avt.result import Detail
from avt.text import clip

MAX_ENDPOINTS = 20
STAGING = releases.STAGING  # il solo ambiente la cui salute vale come test di fumo del rilascio
_REDIRECTS = range(300, 400)


def base_url(project: dict, env: str) -> tuple[str, bool]:
    """(indirizzo controllato dell'ambiente, è la produzione). Fuori dalla produzione vale la regola di
    `target-guard.py`; la produzione si raggiunge solo con il suo nome. Che cosa è produzione lo dice
    `releases`, più severo: nel dubbio lo è."""
    envs = project.get("environments")
    if isinstance(envs, dict) and env in envs and env in releases.production_names(project):
        endpoint, reason = checks_target.read_endpoint(envs[env])
        if endpoint is None:
            raise AvtError("TARGET_NOT_ALLOWED", f"l'URL di {clip(env)} non è leggibile: {reason}",
                           status="fail")
        url, production = checks_target._checked_url(envs[env], endpoint), True
    else:
        found, reason = checks_target.target_url(project, env)
        if found is None:
            raise AvtError("TARGET_NOT_ALLOWED", reason, status="fail")
        if releases.is_production(project, env):
            raise AvtError("TARGET_NOT_ALLOWED", f"{clip(env)} punta allo stesso host e porta della "
                                                 "produzione", status="fail")
        url, production = found, False
    parts = urlsplit(url)
    if parts.query or parts.fragment:
        raise AvtError("TARGET_NOT_ALLOWED", f"l'URL di {clip(env)} ha una query o un frammento: "
                                             "i percorsi vanno in --endpoints", status="fail")
    return url.rstrip("/"), production


def _path_ok(path) -> bool:
    return (isinstance(path, str) and path.startswith("/") and len(path) <= 500 and path.isascii()
            and path.isprintable() and not set(" \\#").intersection(path) and not path.startswith("//")
            and ".." not in path.split("?")[0].split("/"))


def read_endpoints(root: Path, arg: str) -> list[tuple[str, int]]:
    """I `(percorso, stato atteso)` del file `endpoints: [{path, status}]`; `status` vale 200 se manca."""
    _, text = inputs.read_text(root, arg, label="--endpoints", missing_code="INPUT_NOT_FOUND")
    raw = options.parse_yaml_map(text, "--endpoints").get("endpoints")
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_ENDPOINTS:
        raise AvtError("INPUT_INVALID", f"--endpoints: serve `endpoints`, da 1 a {MAX_ENDPOINTS} voci "
                                        "{path, status}", status="fail")
    out = []
    for i, item in enumerate(raw, 1):
        if not isinstance(item, dict) or not set(item) <= {"path", "status"}:
            raise AvtError("INPUT_INVALID", f"--endpoints, voce {i}: servono solo path e status",
                           status="fail")
        status = item.get("status", 200)
        if not _path_ok(item.get("path")):
            raise AvtError("INPUT_INVALID", f"--endpoints, voce {i}: path deve cominciare con una sola "
                           "`/`, senza host, spazi, `#` o `..`", status="fail")
        if not isinstance(status, int) or isinstance(status, bool) or not 200 <= status < 400:
            raise AvtError("INPUT_INVALID", f"--endpoints, voce {i}: status deve essere tra 200 e 399",
                           status="fail")
        out.append((item["path"], status))
    return out


def _problem(url: str, expected: int) -> str | None:
    try:
        answer = httpget.get(url, {"Accept": "*/*"}, body=False)
    except httpget.RequestFailed as exc:
        return f"nessuna risposta utilizzabile ({exc})"
    if answer.status in _REDIRECTS and answer.status != 304:
        place = answer.headers.get("location", "")
        try:
            target = checks_target.read_endpoint(urljoin(url, place))[0] if place else None
        except ValueError:
            target = None
        if target != checks_target.read_endpoint(url)[0]:
            return f"stato {answer.status} con un reindirizzamento verso un altro host, non seguito"
    if answer.status != expected:
        return f"stato {answer.status} invece di {expected}"
    return None


def _require_deployed(root: Path, version: str, items: list[dict]) -> None:
    """Il registro dice che in staging c'è proprio questa versione, rilasciata bene con questi artefatti."""
    running = releases.deployed(root, STAGING)
    if running is None or running["version"] != version:
        there = running["version"] if running else "nessun rilascio concluso bene"
        raise AvtError("VERSION_NOT_DEPLOYED", f"in {STAGING} risulta {there}, non {version}: "
                       "registra avvio e fine del rilascio con release-record.py", status="fail")
    known = {item["digest"] for item in running["artifacts"]}
    other = next((item["artifact"] for item in items if item["digest"] not in known), None)
    if other:
        raise AvtError("VERSION_NOT_DEPLOYED", f"{clip(other)} non è tra gli artefatti rilasciati in "
                                               f"{STAGING}", status="fail")


def check(root: Path, env: str, endpoints: str | None, version: str | None = None,
          artifacts: Sequence[str] = ()) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, extra). Con `version` e `artifacts` registra l'esito `smoke`, anche quando il
    controllo si ferma: vale solo in staging e solo se il registro dice che lì c'è quel rilascio."""
    root = Path(root)
    if (version is None) != (not artifacts):
        raise AvtError("ARGS_INVALID", "--version e --artifact vanno insieme")
    if version is None:
        return _check(root, env, endpoints)
    releases.check_version(version)
    if env != STAGING:
        raise AvtError("ARGS_INVALID", f"l'esito `smoke` si registra solo dall'ambiente `{STAGING}`: "
                                       "l'ambiente delle prove deve chiamarsi così in environments")
    items, status = releases.identify(root, list(artifacts)), "error"
    try:
        _require_deployed(root, version, items)
        answer = _check(root, env, endpoints)
        status = answer[0]
        return answer
    except AvtError as exc:
        status = exc.status
        raise
    finally:
        releases.write_outcomes(root, "smoke", version, items, status)


def _check(root: Path, env: str, endpoints: str | None) -> tuple[str, list[Detail], dict]:
    url, production = base_url(config.load_project(root), env)
    if endpoints is None and production:
        return "not_run", [Detail("ENDPOINTS_NOT_DECLARED", "warning", "in produzione si controllano solo "
                                  "percorsi dichiarati: serve --endpoints")], {"env": env, "checked": 0}
    wanted = read_endpoints(root, endpoints) if endpoints is not None else [("/", 200)]
    details = []
    for path, expected in wanted:
        problem = _problem(url + path, expected)
        if problem:
            details.append(Detail("UNHEALTHY", "error", problem, clip(path.split("?")[0])))
    return "fail" if details else "pass", details, {"env": env, "production": production, "checked": len(wanted)}
