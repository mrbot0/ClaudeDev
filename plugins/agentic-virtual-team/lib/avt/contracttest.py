"""Test di un contratto OpenAPI (`contract-test.py`, piano 2A Task 3).

`check_examples` convalida gli esempi del contratto contro i loro schemi, senza rete.
`check_provider` chiama un servizio vero, ammesso da `checks_target.check_url`: solo operazioni
`GET`, senza credenziali e con i valori scritti come esempio nel contratto; il percorso si
costruisce dal contratto e non puo cambiare host. Cio che non si puo verificare si dichiara con il
motivo e l'esito non e `pass` ma `not_run`; le operazioni diverse da `GET`, mai chiamate per scelta,
si contano soltanto."""
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, urlsplit

from . import httpget
from .checks_target import check_url
from .errors import AvtError
from .jsonschema_lite import Problem, Schemas, _plain
from .openapi import _iter_operations, _media_name, _params, resolve
from .result import Detail
from .text import CappedDetails, clip

MAX_CALLS = 200
MAX_FAILURES = 3  # richieste di fila senza risposta: il fornitore non c'e
MAX_SHOWN = 5  # violazioni mostrate per un esempio o una risposta
_VERSION = re.compile(r"3\.[01](\.[0-9]+)?(-.*)?")
_TEMPLATE = re.compile(r"/(?!/)[A-Za-z0-9\-._~!$&'()*+,;=:@%/{}]*")
_PARAM = re.compile(r"\{([^{}]*)\}")
# segmenti che un server puo risolvere altrove: `.`, `..`, `..;x`, una barra codificata
_ELSEWHERE = re.compile(r"(?:^|/)(?:\.|%2e){1,2}(?:;[^/]*|%3b[^/]*)?(?:/|$)|%2f|%5c", re.IGNORECASE)
_TOKEN = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
# intestazioni che cambiano inquadramento o identita della richiesta
_RESERVED = {"connection", "content-length", "transfer-encoding", "te", "trailer", "upgrade",
             "expect", "authorization", "proxy-authorization", "cookie", "accept-encoding"}
# una di queste parole nel nome: l'intestazione puo cambiare metodo, indirizzo o provenienza
_REDIRECTING = {"override", "method", "host", "url", "uri", "path", "original", "rewrite", "forward",
                "forwarded", "remote", "ip", "proto", "scheme", "server"}
_METHOD_QUERY = re.compile(r"[_$]method|.*method[_-]?override", re.IGNORECASE)


def _is_reserved(header: str) -> bool:
    """Alcuni server leggono `_` come `-`."""
    header = header.lower().replace("_", "-")
    return header in _RESERVED or not _REDIRECTING.isdisjoint(header.split("-"))


def check_version(doc: dict) -> None:
    if not _VERSION.fullmatch(str(doc["openapi"])):
        raise AvtError("CONTRACT_FORMAT_UNSUPPORTED",
                       f"Versione OpenAPI {clip(doc['openapi'])} non gestita: serve 3.0 o 3.1",
                       status="not_run")


def _is_json(media: str) -> bool:
    return media == "application/json" or media.endswith("+json")


def _mapping(doc: dict, node) -> dict:
    node = resolve(doc, node)
    return node if isinstance(node, dict) else {}


def _schema_detail(problem: Problem, where: str) -> Detail:
    if problem.kind == "invalid":
        return Detail("SCHEMA_INVALID", "error", problem.message, where)
    return Detail("SCHEMA_KEYWORD_UNSUPPORTED", "info" if problem.kind == "note" else "warning",
                  problem.message, where)


def _blocking(problems: list[Problem]) -> bool:
    return any(p.kind != "note" for p in problems)


def _describe(violations: list) -> str:
    shown = "; ".join(f"{v.path or '(radice)'}: {v.message}" for v in violations[:MAX_SHOWN])
    more = len(violations) - MAX_SHOWN
    return shown + (f"; altre {more} differenze" if more > 0 else "")


# ---------------------------------------------------------------- esempi

@dataclass
class _Example:
    value: object
    schema: object
    where: str
    direction: str | None  # `None`: esempio scritto dentro uno schema, vale per entrambe
    reason: str | None = None  # perche non si puo controllare


def _all_operations(doc: dict) -> Iterator[tuple[str, dict, dict]]:
    """`(METODO percorso, path item, operazione)` di `paths`, `webhooks` e `callbacks`."""
    pending, seen = [("", doc.get("paths")), ("webhook ", doc.get("webhooks"))], set()
    while pending:
        prefix, paths = pending.pop(0)
        if not isinstance(paths, dict) or id(paths) in seen:
            continue
        seen.add(id(paths))
        for method, path, item, op in _iter_operations({**doc, "paths": paths}):
            label = f"{prefix}{method} {clip(path)}"
            yield label, item, op
            for name, callback in _mapping(doc, op.get("callbacks")).items():
                pending.append((f"{clip(label)} callback {clip(name)} ", resolve(doc, callback)))


def _written(doc: dict, holder: dict, where: str) -> Iterator[tuple[object, str, str | None]]:
    """`(valore, posizione, motivo se manca)` di `example` ed `examples` di un oggetto OpenAPI."""
    if "example" in holder:
        yield holder["example"], where, None
    examples = holder.get("examples")
    for name, raw in (examples.items() if isinstance(examples, dict) else ()):
        entry = _mapping(doc, raw)
        yield (entry.get("value"), f"{where} ({clip(name)})",
               None if "value" in entry else "il valore non e nel contratto")


def _media(doc: dict, content, where: str, direction: str) -> Iterator[_Example | tuple]:
    for media, raw in _mapping(doc, content).items():
        holder, here = _mapping(doc, raw), f"{where} {clip(media)}"
        schema = holder.get("schema")
        yield schema, here
        kind = _mapping(doc, schema).get("type")
        for value, at, reason in _written(doc, holder, here):
            if (reason is None and isinstance(value, str) and kind != "string"
                    and not _is_json(_media_name(str(media)))):
                reason = f"testo {clip(media)}: si convalida solo JSON"
            yield _Example(value, schema, at, direction, reason)


def _described(doc: dict, raw, where: str, direction: str) -> Iterator[_Example | tuple]:
    """Un parametro o un'intestazione: `schema` con esempi, oppure `content`."""
    holder = _mapping(doc, raw)
    yield holder.get("schema"), where
    for value, at, reason in _written(doc, holder, where):
        yield _Example(value, holder.get("schema"), at, direction, reason)
    yield from _media(doc, holder.get("content"), where, direction)


def _sites(doc: dict) -> Iterator[_Example | tuple]:
    """Ogni esempio, e ogni `(schema, posizione)`, in ordine del documento."""
    for label, item, op in _all_operations(doc):
        for source in (item.get("parameters"), op.get("parameters")):
            for raw in source if isinstance(source, list) else ():
                name = clip(_mapping(doc, raw).get("name"))
                yield from _described(doc, raw, f"{label} parametro {name}", "request")
        body = _mapping(doc, op.get("requestBody"))
        yield from _media(doc, body.get("content"), f"{label} richiesta", "request")
        for code, raw in _mapping(doc, op.get("responses")).items():
            response, where = _mapping(doc, raw), f"{label} risposta {clip(code)}"
            yield from _media(doc, response.get("content"), where, "response")
            for name, header in _mapping(doc, response.get("headers")).items():
                yield from _described(doc, header, f"{where} intestazione {clip(name)}",
                                      "response")
    components = _mapping(doc, doc.get("components"))
    for name, schema in _mapping(doc, components.get("schemas")).items():
        yield schema, f"#/components/schemas/{clip(name)}"


def check_examples(doc: dict) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, conti) degli esempi del contratto."""
    check_version(doc)
    schemas, seen, blocked = Schemas(doc), set(), False
    details, examples = CappedDetails(), []
    for site in _sites(doc):
        if isinstance(site, _Example):
            examples.append(site)
            continue
        schema, where = site
        if schema is None:
            continue
        for at, node in schemas.walk(schema, "", seen):
            place = at if at.startswith("#") else (
                f"{where} {'' if where.startswith('#') else 'schema '}{at}".strip())
            found = schemas.node_problems(node, place, node is schema)
            blocked = blocked or _blocking(found)
            details.extend(_schema_detail(p, place) for p in found)
            if isinstance(node, dict):
                values = [node["example"]] if "example" in node else []
                listed = node.get("examples")
                values += listed if isinstance(listed, list) else []
                examples += [_Example(value, node, place, None) for value in values]
    checked = unchecked = wrong = 0
    for example in examples:
        reason = example.reason
        if reason is None and example.schema is None:
            reason = "manca lo schema"
        if reason is not None:
            details.add(Detail("EXAMPLE_NOT_CHECKED", "warning", f"Esempio non controllato: {reason}",
                               example.where))
        # senza problemi in tutto il contratto non serve cercarli schema per schema
        elif not (blocked and _blocking(schemas.problems(example.schema))):
            try:
                found = _differences(schemas, example)
            except AvtError as exc:  # uno schema troppo costoso: gli altri esempi restano
                details.add(Detail("EXAMPLE_NOT_CHECKED", "warning",
                                   f"Esempio non controllato: {exc.message}", example.where))
                unchecked += 1
                continue
            checked += 1
            if found:
                wrong += 1
                details.add(Detail("CONTRACT_VIOLATION", "error", "L'esempio non rispetta lo "
                                   f"schema: {_describe(found)}", example.where))
            continue
        unchecked += 1  # per uno schema non gestito il motivo e gia nel rilievo dello schema
    if not examples:
        details.add(Detail("NO_EXAMPLES", "warning", "Nessun esempio nel contratto"))
    status = ("fail" if details.error_total else
              "pass" if checked and not unchecked else "not_run")
    return status, details.result(), {"examples_checked": checked, "examples_wrong": wrong,
                                      "examples_unchecked": unchecked}


def _differences(schemas: Schemas, example: _Example) -> list:
    if example.direction is not None:
        return schemas.violations(example.value, example.schema, direction=example.direction)
    # un esempio dentro uno schema puo essere pensato per la richiesta o per la risposta
    found: list = []
    for direction in ("request", "response"):
        found = schemas.violations(example.value, example.schema, direction=direction)
        if not found:
            break
    return found


# ---------------------------------------------------------------- fornitore

class _NotCallable(Exception):
    """L'operazione non si puo chiamare: il testo dice perche."""


def _text(value, name: str) -> str:
    value = _plain(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if not isinstance(value, str) or not value:
        raise _NotCallable(f"l'esempio del parametro {name} non e un valore semplice")
    return value


def _quoted(text: str, name: str) -> str:
    try:
        return quote(text, safe="")
    except UnicodeEncodeError:
        raise _NotCallable(f"il parametro {name} contiene caratteri non validi") from None


def _param_example(doc: dict, param: dict, name: str):
    for value, _where, reason in _written(doc, param, ""):
        if reason is None:
            return value
    schema = _mapping(doc, param.get("schema"))
    if "example" in schema:
        return schema["example"]
    listed = schema.get("examples")
    if isinstance(listed, list) and listed:
        return listed[0]
    raise _NotCallable(f"il parametro obbligatorio {name} non ha un esempio")


def _request(doc: dict, path: str, item: dict, op: dict) -> tuple[str, dict[str, str]]:
    """`(percorso con query, intestazioni)` della chiamata, o `_NotCallable`."""
    if not _TEMPLATE.fullmatch(path):
        raise _NotCallable("il percorso del contratto non e un percorso semplice")
    security = op.get("security", doc.get("security"))
    if isinstance(security, list) and security and {} not in security:
        raise _NotCallable("richiede credenziali, che questo controllo non usa")
    if _mapping(doc, op.get("requestBody")).get("required") is True:
        raise _NotCallable("richiede un corpo")
    values: dict[str, str] = {}
    query: list[str] = []
    headers: dict[str, str] = {}
    for param in _params(doc, item, op, path).values():
        name, place = clip(param["name"]), param.get("in")
        if place != "path" and param.get("required") is not True:
            continue
        value = _param_example(doc, param, name)
        default = {"query": "form", "path": "simple", "header": "simple"}.get(place)
        if "content" in param or default is None or param.get("style", default) != default:
            raise _NotCallable(f"il parametro {name} ha una forma non gestita")
        if place == "query":
            if _METHOD_QUERY.fullmatch(param["name"]):
                raise _NotCallable(f"il parametro {name} puo cambiare il metodo della richiesta")
            many = isinstance(value, list) and param.get("explode", True) is True
            query += [f"{_quoted(param['name'], name)}={_quoted(_text(v, name), name)}"
                      for v in (value if many else [value])]
        elif place == "path":
            values[param["name"]] = _quoted(_text(value, name), name)
        else:
            text = _text(value, name)
            if (not _TOKEN.fullmatch(param["name"]) or _is_reserved(param["name"])
                    or not text.isascii() or not text.isprintable()):
                raise _NotCallable(f"l'intestazione {name} non si puo inviare")
            headers[param["name"]] = text
    missing = [name for name in _PARAM.findall(path) if name not in values]
    if missing:
        raise _NotCallable(f"il parametro di percorso {clip(missing[0])} non e dichiarato")
    target = _PARAM.sub(lambda match: values[match[1]], path)
    if _ELSEWHERE.search(target):
        raise _NotCallable("il percorso contiene una barra codificata o un segmento '.' o '..'")
    return target + (f"?{'&'.join(query)}" if query else ""), headers


def _by_media(content: dict, media: str):
    names = {_media_name(str(key)): value for key, value in content.items()}
    for wanted in (media, f"{media.split('/', 1)[0]}/*", "*/*"):
        if wanted in names:
            return names[wanted]
    return None


def _not_json(name: str):
    raise ValueError(name)


def _judge(doc: dict, schemas: Schemas, op: dict, answer: httpget.Response
           ) -> tuple[str, str | None]:
    """`(violazione, None)`, `("", motivo)` se non si puo verificare, `("", None)` se va bene."""
    responses = {str(code).upper(): raw
                 for code, raw in _mapping(doc, op.get("responses")).items()}
    code = answer.status
    used = next((key for key in (str(code), f"{code // 100}XX", "DEFAULT") if key in responses),
                None)
    if used is None:
        return f"risponde con lo stato {code}, che il contratto non prevede", None
    response = _mapping(doc, responses[used])
    for name, header in _mapping(doc, response.get("headers")).items():
        if (_mapping(doc, header).get("required") is True
                and str(name).lower() not in answer.headers):
            return f"nella risposta {code} manca l'intestazione obbligatoria {clip(name)}", None
    content = _mapping(doc, response.get("content"))
    if content:
        media = _media_name(answer.headers.get("content-type", ""))
        if not media:
            return f"la risposta {code} non dichiara Content-Type", None
        declared = _by_media(content, media)
        if declared is None:
            return f"la risposta {code} e {clip(media)}, che il contratto non prevede", None
        schema = _mapping(doc, declared).get("schema")
        if schema is not None and not _is_json(media):
            return "", f"corpo {clip(media)}: si convalida solo JSON"
        if schema is not None:
            if answer.truncated:
                return "", f"corpo oltre {httpget.MAX_BODY_BYTES} byte: non convalidato"
            problems = [p for p in schemas.problems(schema) if p.kind != "note"]
            if problems:
                return "", f"schema non utilizzabile: {problems[0].message}"
            try:
                value = json.loads(answer.body.decode("utf-8-sig"), parse_constant=_not_json)
            except (ValueError, RecursionError):
                return f"il corpo della risposta {code} non e JSON valido", None
            try:
                found = schemas.violations(value, schema, direction="response")
            except AvtError as exc:
                return "", exc.message
            if found:
                return f"la risposta {code} non rispetta lo schema: {_describe(found)}", None
    if not 200 <= code < 300 and (used == "DEFAULT"
                                  or any(key.startswith("2") for key in responses)):
        return "", f"risponde con {code}: il caso che riesce non e provato"
    return "", None


def check_provider(root: Path, doc: dict, url: str) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, conti) delle risposte del fornitore in `url`."""
    base = check_url(root, url)
    parts = urlsplit(base)
    if parts.query or parts.fragment or "?" in base or "#" in base:
        raise AvtError("ARGS_INVALID", "--provider-url: serve un indirizzo senza query né frammento")
    check_version(doc)
    base = base.rstrip("/")
    schemas, details = Schemas(doc), CappedDetails()
    calls = answered = verified = unverified = others = failures = 0
    for method, path, item, op in _iter_operations(doc):
        if method != "GET":
            others += 1
            continue
        where = f"GET {clip(path)}"
        try:
            target, headers = _request(doc, str(path), item, op)
            if failures >= MAX_FAILURES:
                raise _NotCallable("il fornitore non risponde")
            if calls >= MAX_CALLS:
                raise _NotCallable(f"oltre il massimo di {MAX_CALLS} chiamate")
            calls += 1
            answer = httpget.get(base + target, {"Accept": "application/json, */*;q=0.8",
                                                 **headers})
        except (_NotCallable, httpget.RequestFailed) as exc:
            failures += isinstance(exc, httpget.RequestFailed)
            violation, reason = "", str(exc)
        else:
            answered, failures = answered + 1, 0
            violation, reason = _judge(doc, schemas, op, answer)
        if violation:
            details.add(Detail("CONTRACT_VIOLATION", "error", f"Fornitore: {violation}", where))
        elif reason is not None:
            unverified += 1
            details.add(Detail("OPERATION_NOT_VERIFIED", "warning",
                               f"Operazione non verificata: {reason}", where))
        else:
            verified += 1
    if others:
        details.add(Detail("OPERATION_NOT_VERIFIED", "info",
                           f"{others} operazioni diverse da GET: non si chiamano mai"))
    if calls and not answered:
        details.add(Detail("ENV_NOT_READY", "warning", "Il fornitore non risponde a nessuna "
                                                       "chiamata"))
    if not verified and not unverified and not details.error_total:
        details.add(Detail("NO_OPERATIONS", "warning", "Nessuna operazione GET nel contratto"))
    status = ("fail" if details.error_total else
              "pass" if verified and not unverified else "not_run")
    return status, details.result(), {"operations_verified": verified,
                                      "operations_unverified": unverified,
                                      "operations_never_called": others, "calls": calls}
