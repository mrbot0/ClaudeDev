"""Contratti OpenAPI (H13): lettura sicura, risoluzione dei `$ref` locali, regole interne e adattatore Spectral."""
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

import yaml

from .errors import AvtError
from .options import MAX_NODES, count_nodes
from .requirements import MAX_INPUT_BYTES
from .result import Detail

METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")
TOOL_TIMEOUT = 120
_PATH_PARAM = re.compile(r"\{([^{}]+)\}")
_SUCCESS = re.compile(r"^2(\d\d|XX)$", re.IGNORECASE)


def contract_path(root: Path, arg: str) -> Path:
    path = Path(arg)
    return path if path.is_absolute() else Path(root) / path


def load(root: Path, arg: str) -> dict:
    """Legge un contratto YAML o JSON: esistenza, dimensione, `safe_load`, tipo, nodi, formato."""
    path = contract_path(root, arg)
    try:
        if not path.is_file():
            raise AvtError("CONTRACT_NOT_FOUND", f"Contratto non trovato: {arg}", status="fail")
        if path.stat().st_size > MAX_INPUT_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"{arg} supera {MAX_INPUT_BYTES} byte: non viene letto", status="fail")
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise AvtError("CONTRACT_INVALID", f"Contratto illeggibile: {arg} ({exc})",
                       status="fail") from exc
    try:
        data = yaml.safe_load(text)
    except (yaml.YAMLError, RecursionError, ValueError) as exc:
        raise AvtError("CONTRACT_INVALID", f"YAML o JSON non valido in {arg}: {exc}",
                       status="fail") from exc
    if not isinstance(data, dict):
        raise AvtError("CONTRACT_INVALID", f"{arg}: la radice deve essere una mappa", status="fail")
    if count_nodes(data, MAX_NODES) > MAX_NODES:
        raise AvtError("INPUT_TOO_LARGE",
                       f"{arg} supera {MAX_NODES} nodi (alias a cascata?): non viene elaborato",
                       status="fail")
    if "asyncapi" in data:
        raise AvtError("CONTRACT_FORMAT_UNSUPPORTED",
                       f"{arg} e un contratto AsyncAPI: questo controllo legge solo OpenAPI",
                       status="not_run")
    if "openapi" not in data:
        raise AvtError("CONTRACT_INVALID", f"{arg}: manca la chiave 'openapi'", status="fail")
    return data


def _lookup(doc, ref: str):
    """Valore puntato da un `$ref` locale `#/...`; `(False, None)` se non si risolve."""
    if ref == "#":
        return True, doc
    if not ref.startswith("#/"):
        return False, None
    node = doc
    for raw in ref[2:].split("/"):
        key = unquote(raw).replace("~1", "/").replace("~0", "~")
        if isinstance(node, dict) and key in node:
            node = node[key]
        elif (isinstance(node, list) and key.isascii() and key.isdigit()
              and int(key) < len(node)):
            node = node[int(key)]
        else:
            return False, None
    return True, node


def resolve(doc: dict, node, depth: int = 10):
    """Segue la catena di `$ref` locali di `node`; un ciclo, un riferimento che non si risolve o
    la profondita esaurita restituiscono l'ultimo nodo raggiunto senza espanderlo."""
    seen: set[str] = set()
    while depth > 0 and isinstance(node, dict) and isinstance(node.get("$ref"), str):
        ref = node["$ref"]
        if ref in seen:
            return node
        seen.add(ref)
        found, target = _lookup(doc, ref)
        if not found:
            return node
        node = target
        depth -= 1
    return node


def _iter_operations(doc: dict):
    paths = doc.get("paths")
    if not isinstance(paths, dict):
        return
    for key, raw in paths.items():
        item = resolve(doc, raw)
        if not isinstance(item, dict):
            continue
        for method in METHODS:
            op = item.get(method)
            if isinstance(op, dict):
                yield method.upper(), key, item, op


def operations(doc: dict) -> list[tuple[str, str, dict]]:
    """`(METHOD, path, operazione)` in ordine del documento, poi ordine di METHODS."""
    return [(m, str(p), op) for m, p, _item, op in _iter_operations(doc)]


def _walk_refs(doc: dict):
    """Ogni `$ref` stringa con l'`id` del contenitore che lo ospita; visita iterativa, un oggetto una volta.

    Per ogni contenitore si tiene solo il puntatore al padre (`id -> (id del padre, chiave)`): il
    percorso si costruisce a richiesta, cosi la memoria resta lineare anche con annidamenti profondi.
    I contenitori vuoti non si registrano."""
    parents: dict[int, tuple[int, object] | None] = {id(doc): None}
    stack = [doc]
    while stack:
        node = stack.pop()
        items = node.items() if isinstance(node, dict) else enumerate(node)
        for key, value in list(items):
            if key == "$ref" and isinstance(value, str):
                yield value, id(node), parents
            elif isinstance(value, (dict, list)) and value and id(value) not in parents:
                parents[id(value)] = (id(node), key)
                stack.append(value)


def _where(node_id: int, parents) -> str | None:
    keys = []
    while parents[node_id] is not None:
        node_id, key = parents[node_id]
        keys.append(str(key))
    return ".".join(reversed(keys)) or None


def has_external_refs(doc: dict) -> bool:
    """Vero se il documento contiene un `$ref` non locale (che non inizia con `#`)."""
    return any(not ref.startswith("#") for ref, _id, _parents in _walk_refs(doc))


def _declared_path_params(doc, item, op) -> set[str]:
    declared = set()
    for source in (item.get("parameters"), op.get("parameters")):
        if not isinstance(source, list):
            continue
        for raw in source:
            param = resolve(doc, raw)
            if (isinstance(param, dict) and param.get("in") == "path"
                    and param.get("required") is True and isinstance(param.get("name"), str)):
                declared.add(param["name"])
    return declared


def _has_example(doc, media) -> bool:
    media = resolve(doc, media)
    if not isinstance(media, dict):
        return True
    if media.get("example") is not None or media.get("examples"):
        return True
    schema = resolve(doc, media.get("schema"))
    return isinstance(schema, dict) and (schema.get("example") is not None
                                         or bool(schema.get("examples")))


def _missing_examples(doc, content, where: str) -> list[Detail]:
    content = resolve(doc, content)
    if not isinstance(content, dict):
        return []
    return [Detail("EXAMPLE_MISSING", "error", f"Nessun esempio per il contenuto {media}",
                   f"{where}.content.{media}")
            for media, body in content.items() if not _has_example(doc, body)]


def example_details(doc: dict) -> list[Detail]:
    """`EXAMPLE_MISSING` per ogni contenuto di `requestBody` o risposta 2xx senza esempio (ogni motore)."""
    details: list[Detail] = []
    for method, key, _item, op in _iter_operations(doc):
        where = f"paths.{key}.{method.lower()}"
        body = resolve(doc, op.get("requestBody"))
        if isinstance(body, dict):
            details.extend(_missing_examples(doc, body.get("content"), f"{where}.requestBody"))
        responses = resolve(doc, op.get("responses"))
        if not isinstance(responses, dict):
            continue
        for code, raw in responses.items():
            if _SUCCESS.match(str(code)):
                response = resolve(doc, raw)
                if isinstance(response, dict):
                    details.extend(_missing_examples(doc, response.get("content"),
                                                     f"{where}.responses.{code}"))
    return details


def lint_internal(doc: dict) -> list[Detail]:
    """Regole interne di H13; nessuna rete, nessuna ricorsione."""
    details: list[Detail] = []
    version = doc.get("openapi")
    if not str(version).startswith("3."):
        details.append(Detail("LINT_ERROR", "error",
                              f"Versione OpenAPI {version!r} non supportata: serve 3.x", "openapi"))
    info = doc.get("info") if isinstance(doc.get("info"), dict) else {}
    for key in ("title", "version"):
        if info.get(key) in (None, ""):
            details.append(Detail("LINT_ERROR", "error", f"Manca info.{key}", f"info.{key}"))
    if not isinstance(doc.get("paths"), dict):
        details.append(Detail("LINT_ERROR", "error", "Manca la sezione 'paths'", "paths"))

    for ref, node_id, parents in _walk_refs(doc):
        place = _where(node_id, parents)
        if not ref.startswith("#"):
            details.append(Detail("LINT_WARNING", "warning",
                                  f"$ref esterno non seguito: {ref}", place))
        elif not _lookup(doc, ref)[0]:
            details.append(Detail("LINT_ERROR", "error", f"$ref non risolto: {ref}", place))

    seen_ids: dict[str, str] = {}
    for method, key, item, op in _iter_operations(doc):
        where = f"paths.{key}.{method.lower()}"
        responses = resolve(doc, op.get("responses"))
        if not isinstance(responses, dict) or not responses:
            details.append(Detail("LINT_ERROR", "error", "Operazione senza 'responses'", where))
            responses = {}
        op_id = op.get("operationId")
        if not isinstance(op_id, str) or not op_id:
            details.append(Detail("LINT_WARNING", "warning", "Operazione senza operationId", where))
        elif op_id in seen_ids:
            details.append(Detail("LINT_ERROR", "error",
                                  f"operationId duplicato: {op_id} (gia in {seen_ids[op_id]})", where))
        else:
            seen_ids[op_id] = where
        if not (op.get("summary") or op.get("description")):
            details.append(Detail("LINT_WARNING", "warning",
                                  "Operazione senza summary ne description", where))
        declared = _declared_path_params(doc, item, op)
        for name in _PATH_PARAM.findall(str(key)):
            if name not in declared:
                details.append(Detail("LINT_ERROR", "error",
                                      f"Parametro di percorso {{{name}}} non dichiarato "
                                      "con in: path e required: true", where))
    details.extend(example_details(doc))
    return details


_CMD_META = "&|<>^%"


def check_argv(argv: list[str]) -> None:
    """Un lanciatore `.cmd`/`.bat` passa da cmd.exe, che interpreta `& | < > ^ %`: argomenti con
    questi caratteri si rifiutano (`ARGS_INVALID`)."""
    if str(argv[0]).lower().endswith((".cmd", ".bat")):
        for arg in argv[1:]:
            if any(ch in str(arg) for ch in _CMD_META):
                raise AvtError("ARGS_INVALID",
                               f"Argomento non ammesso per {Path(argv[0]).name}: {arg}",
                               status="fail")


def run_tool(argv: list[str], cwd: str | None = None) -> str:
    """Unico punto che lancia un processo (`cwd` facoltativo). Uscita 0 senza testo = nessun rilievo
    (stringa vuota); uscita 0 o 1 con testo si restituisce; altro o tempo scaduto -> `TOOL_FAILED`."""
    check_argv(argv)
    try:
        proc = subprocess.run(argv, shell=False, timeout=TOOL_TIMEOUT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", cwd=cwd)
    except subprocess.TimeoutExpired as exc:
        raise AvtError("TOOL_FAILED", f"{Path(argv[0]).name} oltre {TOOL_TIMEOUT} s: interrotto",
                       status="error") from exc
    except OSError as exc:
        raise AvtError("TOOL_FAILED", f"{Path(argv[0]).name} non avviabile: {exc}",
                       status="error") from exc
    clean = proc.returncode == 0 and not proc.stdout.strip()
    if not clean and (proc.returncode not in (0, 1) or not proc.stdout.strip()):
        raise AvtError("TOOL_FAILED",
                       f"{Path(argv[0]).name} uscito con {proc.returncode}: "
                       f"{(proc.stderr or '').strip()[:200] or 'nessun risultato'}", status="error")
    return proc.stdout


def spectral_details(json_text: str) -> list[Detail]:
    """Converte l'uscita JSON di `spectral lint -f json`: severity 0 errore, 1 avviso, altre ignorate."""
    if not json_text.strip():
        return []
    try:
        items = json.loads(json_text)
    except (ValueError, RecursionError) as exc:
        raise AvtError("TOOL_FAILED", f"Uscita di spectral non leggibile: {exc}",
                       status="error") from exc
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise AvtError("TOOL_FAILED", "Uscita di spectral non leggibile: attesa una lista di rilievi",
                       status="error")
    details = []
    for item in items:
        severity = item.get("severity")
        if isinstance(severity, bool) or severity not in (0, 1):
            continue
        path = item.get("path")
        where = ".".join(str(p) for p in path) if isinstance(path, list) and path else None
        code = item.get("code")
        message = str(item.get("message", ""))
        text = f"{message} ({code})" if code not in (None, "") else message
        if severity == 0:
            details.append(Detail("LINT_ERROR", "error", text, where))
        else:
            details.append(Detail("LINT_WARNING", "warning", text, where))
    return details
