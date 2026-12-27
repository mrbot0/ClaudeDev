"""Contratti OpenAPI (H13): lettura sicura, risoluzione dei `$ref` locali, regole interne e adattatore Spectral."""
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote

from .errors import AvtError
from .options import MAX_NODES, PARSE_ERRORS, TooManyNodes, count_nodes, parse
from .requirements import MAX_INPUT_BYTES
from .result import Detail
from .text import MAX_TEXT_CHARS, clip as _clip

MAX_PATH_CHARS = 1000
METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")
TOOL_TIMEOUT = 120
_PATH_PARAM = re.compile(r"\{([^{}]+)\}")
_SUCCESS = re.compile(r"^2(\d\d|XX)$", re.IGNORECASE)


def contract_path(root: Path, arg: str) -> Path:
    path = Path(arg)
    return path if path.is_absolute() else Path(root) / path


def load(root: Path, arg: str) -> dict:
    """Legge un contratto YAML o JSON: esistenza, dimensione, `parse`, tipo, nodi, formato."""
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
        data = parse(text)
    except TooManyNodes as exc:
        raise AvtError("INPUT_TOO_LARGE",
                       f"{arg}: {exc} (alias a cascata?): non viene elaborato",
                       status="fail") from exc
    except PARSE_ERRORS as exc:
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


def _walk_refs(doc: dict, strict: bool = False):
    """Ogni `$ref` stringa con l'`id` del contenitore che lo ospita; visita iterativa, un oggetto una volta.

    Per ogni contenitore si tiene solo il puntatore al padre (`id -> (id del padre, chiave)`): il
    percorso si costruisce a richiesta, cosi la memoria resta lineare anche con annidamenti profondi.
    I contenitori vuoti non si registrano. Con `strict` si restituisce anche un `$ref` non stringa."""
    parents: dict[int, tuple[int, object] | None] = {id(doc): None}
    stack = [doc]
    while stack:
        node = stack.pop()
        items = node.items() if isinstance(node, dict) else enumerate(node)
        for key, value in list(items):
            if key == "$ref" and (strict or isinstance(value, str)):
                yield value, id(node), parents
            elif isinstance(value, (dict, list)) and value and id(value) not in parents:
                parents[id(value)] = (id(node), key)
                stack.append(value)


def _where(node_id: int, parents) -> str | None:
    """Percorso del contenitore con le chiavi tagliate; si legge dalla foglia verso la radice e si
    ferma dopo `MAX_PATH_CHARS` caratteri (poi `…` in testa)."""
    keys = []
    size = 0
    while parents[node_id] is not None:
        if size >= MAX_PATH_CHARS:
            keys.append("…")
            break
        node_id, key = parents[node_id]
        keys.append(_clip(key))
        size += len(keys[-1]) + 1
    return ".".join(reversed(keys)) or None


def has_external_refs(doc: dict) -> bool:
    """Vero se il documento contiene un `$ref` non locale (che non inizia con `#`) o non stringa."""
    return any(not isinstance(ref, str) or not ref.startswith("#")
               for ref, _id, _parents in _walk_refs(doc, strict=True))


MAX_CANONICAL_BYTES = 4 * MAX_INPUT_BYTES


def write_canonical(doc: dict, directory, name: str) -> Path:
    """Scrive il documento gia validato come JSON canonico in `directory`: gli strumenti esterni leggono
    questa copia e mai il file dell'utente (nessuna differenza tra parser, nessuna modifica a meta).
    La serializzazione e a flusso con un tetto di byte (`MAX_CANONICAL_BYTES`): gli alias YAML
    espandono il documento; oltre il tetto `fail` `INPUT_TOO_LARGE` e il file parziale si cancella."""
    target = Path(directory) / name
    total = 0
    try:
        with open(target, "wb") as handle:
            for chunk in json.JSONEncoder(ensure_ascii=False, default=str).iterencode(doc):
                data = chunk.encode("utf-8")
                total += len(data)
                if total > MAX_CANONICAL_BYTES:
                    raise AvtError("INPUT_TOO_LARGE",
                                   f"La copia canonica supera {MAX_CANONICAL_BYTES} byte "
                                   "(alias a cascata?): lo strumento non viene avviato",
                                   status="fail")
                handle.write(data)
    except (TypeError, ValueError, RecursionError) as exc:
        target.unlink(missing_ok=True)
        raise AvtError("CONTRACT_INVALID", f"Contratto non convertibile in JSON: {exc}",
                       status="fail") from exc
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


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
    return [Detail("EXAMPLE_MISSING", "error", f"Nessun esempio per il contenuto {_clip(media)}",
                   f"{where}.content.{_clip(media)}")
            for media, body in content.items() if not _has_example(doc, body)]


def example_details(doc: dict) -> list[Detail]:
    """`EXAMPLE_MISSING` per ogni contenuto di `requestBody` o risposta 2xx senza esempio (ogni motore)."""
    details: list[Detail] = []
    for method, key, _item, op in _iter_operations(doc):
        where = f"paths.{_clip(key, MAX_PATH_CHARS)}.{method.lower()}"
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
                                                     f"{where}.responses.{_clip(code)}"))
    return details


def lint_internal(doc: dict) -> list[Detail]:
    """Regole interne di H13; nessuna rete, nessuna ricorsione."""
    details: list[Detail] = []
    version = doc.get("openapi")
    if not _clip(version).startswith("3."):
        details.append(Detail("LINT_ERROR", "error",
                              f"Versione OpenAPI {_clip(version)!r} non supportata: serve 3.x", "openapi"))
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
                                  f"$ref esterno non seguito: {_clip(ref)}", place))
        elif not _lookup(doc, ref)[0]:
            details.append(Detail("LINT_ERROR", "error", f"$ref non risolto: {_clip(ref)}", place))

    seen_ids: dict[str, str] = {}
    for method, key, item, op in _iter_operations(doc):
        where = f"paths.{_clip(key, MAX_PATH_CHARS)}.{method.lower()}"
        responses = resolve(doc, op.get("responses"))
        if not isinstance(responses, dict) or not responses:
            details.append(Detail("LINT_ERROR", "error", "Operazione senza 'responses'", where))
            responses = {}
        op_id = op.get("operationId")
        if not isinstance(op_id, str) or not op_id:
            details.append(Detail("LINT_WARNING", "warning", "Operazione senza operationId", where))
        elif op_id in seen_ids:
            details.append(Detail("LINT_ERROR", "error",
                                  f"operationId duplicato: {_clip(op_id)} (gia in {seen_ids[op_id]})", where))
        else:
            seen_ids[op_id] = where
        if not (op.get("summary") or op.get("description")):
            details.append(Detail("LINT_WARNING", "warning",
                                  "Operazione senza summary ne description", where))
        declared = _declared_path_params(doc, item, op)
        for name in _PATH_PARAM.findall(str(key)):
            if name not in declared:
                details.append(Detail("LINT_ERROR", "error",
                                      f"Parametro di percorso {{{_clip(name)}}} non dichiarato "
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
                               f"Argomento non ammesso per {Path(argv[0]).name}: {arg}")


def run_tool(argv: list[str], cwd: str | None = None) -> str:
    """Unico punto che lancia un processo (`cwd` facoltativo). Uscita 0 senza testo = nessun rilievo
    (stringa vuota); uscita 0 o 1 con testo si restituisce; altro o tempo scaduto -> `TOOL_FAILED`."""
    from avt.tools import child_env  # import tardivo: tools importa questo modulo
    check_argv(argv)
    try:
        proc = subprocess.run(argv, shell=False, timeout=TOOL_TIMEOUT, capture_output=True,
                              text=True, encoding="utf-8", errors="replace", cwd=cwd, env=child_env())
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


def _joined(parts: list) -> str:
    """Parti unite con `.`, ognuna tagliata; dopo `MAX_PATH_CHARS` caratteri si chiude con `…`."""
    out, size = [], 0
    for part in parts:
        if size >= MAX_PATH_CHARS:
            out.append("…")
            break
        out.append(_clip(part))
        size += len(out[-1]) + 1
    return ".".join(out)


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
        where = _joined(path) if isinstance(path, list) and path else None
        code = item.get("code")
        message = _clip(item.get("message", ""), MAX_PATH_CHARS)
        text = f"{message} ({_clip(code)})" if code not in (None, "") else message
        if severity == 0:
            details.append(Detail("LINT_ERROR", "error", text, where))
        else:
            details.append(Detail("LINT_WARNING", "warning", text, where))
    return details


def _template_names(path: str) -> list[str]:
    return _PATH_PARAM.findall(path)


def _normalized(path: str) -> str:
    """Percorso con i nomi dei parametri `{x}` ridotti a `{}`: `/a/{id}` e `/a/{userId}` coincidono."""
    return _PATH_PARAM.sub("{}", path)


def _params(doc, item, op, path: str) -> dict[tuple, dict]:
    """Parametri efficaci di un'operazione: chiave -> parametro; quelli dell'operazione prevalgono.
    Un parametro di percorso si identifica per posizione nel modello, cosi un rinomino non conta."""
    names = _template_names(path)
    found: dict[tuple, dict] = {}
    for source in (item.get("parameters"), op.get("parameters")):
        if not isinstance(source, list):
            continue
        for raw in source:
            param = resolve(doc, raw)
            if isinstance(param, dict) and isinstance(param.get("name"), str):
                where = param.get("in")
                where = _clip(where) if isinstance(where, str) else ""
                ident = names.index(param["name"]) if where == "path" and param["name"] in names \
                    else param["name"]
                found[(ident, where)] = param
    return found


MAX_TYPES = 20  # i tipi di JSON Schema sono 7: il resto di una lista piu lunga non conta


def _types_of(schema) -> tuple[str, ...]:
    """Tipi ammessi da uno schema: `type` testuale o lista (OpenAPI 3.1); `nullable: true` (3.0)
    vale `null`. Vuoto = nessun vincolo."""
    kind = schema.get("type") if isinstance(schema, dict) else None
    kinds = kind[:MAX_TYPES] if isinstance(kind, list) else [kind]
    found = dict.fromkeys(k for k in kinds if isinstance(k, str))
    if found and schema.get("nullable") is True:
        found["null"] = None
    return tuple(found)


def _types_break(old: tuple, new: tuple, request: bool) -> bool:
    """Una richiesta non deve perdere tipi, una risposta non deve aggiungerne."""
    if not old or not new:
        return False
    return bool(set(old) - set(new)) if request else bool(set(new) - set(old))


def _types_text(types: tuple) -> str:
    return _clip("|".join(_clip(t) for t in types))


def _enum_of(schema):
    """`{chiave: valore}` dei valori scalari di `enum`, None senza `enum`. La chiave distingue
    `true` da `1` ma non `1` da `1.0`, come JSON; mappe e liste non si confrontano."""
    values = schema.get("enum")
    if not isinstance(values, list):
        return None
    return {("bool" if isinstance(v, bool) else "", v): v
            for v in values if not isinstance(v, (dict, list, set))}


def _required(schema) -> set:
    req = schema.get("required")
    return {r for r in req if isinstance(r, str)} if isinstance(req, list) else set()


def _props(schema) -> dict:
    props = schema.get("properties")
    return props if isinstance(props, dict) else {}


def _charge(budget: dict, amount: int = 1) -> None:
    """Un solo budget di passi per tutta l'analisi (coppie, archi, unioni `allOf`, rilievi)."""
    budget["steps"] += amount
    if budget["steps"] > MAX_NODES:
        raise AvtError("INPUT_TOO_LARGE",
                       f"Il confronto degli schemi supera {MAX_NODES} passi", status="fail")


def _flatten(doc, node, budget: dict, cache: dict):
    """`(tipi, {nome: [definizioni]}, obbligatorie, [items], enum)` di uno schema con i membri di
    `allOf` uniti, per `enum` i valori comuni (iterativo, ogni nodo una volta, risultato in cache,
    ogni membro nuovo addebitato al budget).
    Le definizioni di una proprieta si deduplicano per nodo risolto prima di ogni prodotto.
    `oneOf`/`anyOf` non si confrontano."""
    hit = cache.get(id(node))
    if hit is not None:
        return hit
    kind, props, required, items, enum = (), {}, set(), [], None
    prop_ids: dict[str, set] = {}
    item_ids: set = set()
    stack, seen = [node], set()
    while stack:
        raw = stack.pop()
        current = resolve(doc, raw)
        if not isinstance(current, dict) or id(current) in seen:
            continue
        seen.add(id(current))
        values = _enum_of(current)
        if isinstance(raw, dict) and "$ref" in raw:
            # i membri inline sono gia contati dal tetto dei nodi del documento
            _charge(budget, 1 + len(values or ()))
        kind = kind or _types_of(current)
        if values is not None:
            enum = values if enum is None else {k: v for k, v in enum.items() if k in values}
        for name, value in _props(current).items():
            ids = prop_ids.setdefault(name, set())
            rid = id(resolve(doc, value))
            if rid not in ids:
                ids.add(rid)
                props.setdefault(name, []).append(value)
        required |= _required(current)
        raw_items = current.get("items")
        if isinstance(raw_items, (dict, list)) and id(resolve(doc, raw_items)) not in item_ids:
            item_ids.add(id(resolve(doc, raw_items)))
            items.append(raw_items)
        members = current.get("allOf")
        if isinstance(members, list):
            stack.extend(reversed(members))
    cache[id(node)] = (kind, props, required, items, enum)
    return cache[id(node)]


MAX_NAME_CHARS = MAX_TEXT_CHARS


_COMPONENT = "#/components/schemas/"
MAX_CHANGES = 1000
MAX_ENUM_SHOWN = 5


def _local_ref(raw):
    """Testo di un `$ref` locale `#/...`: ogni `$ref` locale e il confine di una parte condivisa (S13)."""
    ref = raw.get("$ref") if isinstance(raw, dict) else None
    return ref if isinstance(ref, str) and ref.startswith("#/") else None


def _label_name(label: str) -> str:
    """Nome mostrato di un confine: `X` per `#/components/schemas/X`, altrimenti il `$ref`; tagliato."""
    start = len(_COMPONENT) if label.startswith(_COMPONENT) else 0
    return _clip(label[start:start + MAX_NAME_CHARS + 1])


def _media_with_boundary(doc, content, boundary):
    """`{media: (schema, confine)}`; il confine e l'ultimo `$ref` locale attraversato per arrivare
    allo schema (risposta o corpo, `content`, voce del media type), altrimenti quello ricevuto."""
    boundary = _local_ref(content) or boundary
    content = resolve(doc, content)
    if not isinstance(content, dict):
        return {}
    out = {}
    for media, body in content.items():
        here = _local_ref(body) or boundary
        body = resolve(doc, body)
        out[str(media)] = (body.get("schema") if isinstance(body, dict) else None, here)
    return out


def _unresolved(doc, node) -> bool:
    """Vero per un `$ref` che non si risolve (esterno, inesistente o circolare): del suo contenuto
    non si sa nulla."""
    node = resolve(doc, node)
    return isinstance(node, dict) and "$ref" in node


def _media_name(media: str) -> str:
    """Media type senza parametri e in minuscolo: `Text/CSV; charset=utf-8` -> `text/csv`."""
    return media.split(";", 1)[0].strip().lower()


class _MediaTypes:
    """I media type del contratto nuovo, cercati per nome esatto, poi senza parametri e
    maiuscole, poi per intervallo (`text/*`, `*/*`) che comprende quello vecchio. In una risposta
    basta anche il contrario: un intervallo vecchio precisato in un tipo e compatibile."""

    def __init__(self, media: dict, request: bool):
        self.media, self.request = media, request
        self._names: dict | None = None  # costruiti solo se un nome esatto manca
        self._ranges: dict = {}          # intervallo -> primo tipo che ne fa parte

    def find(self, media: str):
        if media in self.media:
            return self.media[media]
        if self._names is None:
            self._names = {}
            for key, value in self.media.items():
                name = _media_name(key)
                self._names.setdefault(name, value)
                for wider in self._wider(name):
                    self._ranges.setdefault(wider, value)
        name = _media_name(media)
        for wanted in (name, *self._wider(name)):
            if wanted in self._names:
                return self._names[wanted]
        return None if self.request else self._ranges.get(name)

    @staticmethod
    def _wider(name: str) -> tuple[str, str]:
        return f"{name.split('/', 1)[0]}/*", "*/*"


class _PairGraph:
    """Grafo delle coppie di schemi `(vecchio, nuovo, richiesta?)`, costruito una volta per analisi.

    Per ogni coppia: i soli rilievi locali (relativi al nodo) e gli archi verso le coppie figlie,
    deduplicati; nessun rilievo si copia. La chiave non contiene l'origine. Costruzione con pila
    esplicita; i cicli sono semplici archi. Una coppia raggiunta da un `$ref` locale ha come
    etichetta il testo di quel `$ref` (S13)."""

    def __init__(self, old_doc, new_doc, budget):
        self.old_doc, self.new_doc, self.budget = old_doc, new_doc, budget
        self.flat_old: dict = {}
        self.flat_new: dict = {}
        self.local: dict = {}      # chiave -> [(regola, segmenti, coda)]
        self.edges: dict = {}      # chiave -> [(segmento, chiave figlia)]
        self.label: dict = {}      # chiave -> testo del `$ref` locale che la raggiunge
        self.labelled: list = []   # chiavi con etichetta, in ordine di scoperta
        self.reach: set = set()
        self._reports: dict = {}
        self._pending: list = []

    def _open(self, o_raw, n_raw, request, boundary=None):
        o, n = resolve(self.old_doc, o_raw), resolve(self.new_doc, n_raw)
        if not isinstance(o, dict) or not isinstance(n, dict):
            return None
        key = (id(o), id(n), request)
        label = _local_ref(o_raw) or boundary
        if key not in self.local:
            self.local[key] = None
            self._pending.append((key, o, n, request))
        if label and not self.label.get(key):
            self.label[key] = label
            self.labelled.append(key)
        return key

    def add_root(self, o_raw, n_raw, request, boundary=None):
        key = self._open(o_raw, n_raw, request, boundary)
        self._drain()
        return key

    def _expand(self, key, o, n, request):
        budget = self.budget
        _charge(budget)
        o_types, o_props, o_req, o_items, o_enum = _flatten(self.old_doc, o, budget, self.flat_old)
        n_types, n_props, n_req, n_items, n_enum = _flatten(self.new_doc, n, budget, self.flat_new)
        own, pairs = [], []
        if _types_break(o_types, n_types, request):
            own.append(("TYPE_CHANGED", (), (o_types, n_types)))  # testo reso solo se mostrato
        if not o_types or not n_types or set(o_types) & set(n_types):
            if request and o_enum and n_enum is not None:
                _charge(budget, len(o_enum))
                gone = [value for ident, value in o_enum.items() if ident not in n_enum]
                if gone:
                    own.append(("REQUEST_ENUM_VALUE_REMOVED", (), gone))
            if request:
                own.extend(("REQUEST_PROPERTY_REQUIRED_ADDED", (("p", name),), "")
                           for name in sorted(n_req - o_req))
            else:
                own.extend(("RESPONSE_PROPERTY_REMOVED", (("p", name),), "")
                           for name in o_props if name not in n_props)
            for name, o_defs in o_props.items():
                n_defs = n_props.get(name, ())
                _charge(budget, len(o_defs) * len(n_defs))
                pairs.extend((("p", name), od, nd) for od in o_defs for nd in n_defs)
            _charge(budget, len(o_items) * len(n_items))
            pairs.extend((("i",), od, nd) for od in o_items for nd in n_items)
        _charge(budget, len(own))
        edges, seen = [], set()
        for seg, od, nd in pairs:
            child = self._open(od, nd, request)
            if child is not None and child not in seen:
                seen.add(child)
                edges.append((seg, child))
        _charge(budget, len(edges))
        self.local[key] = own
        self.edges[key] = edges

    def _drain(self):
        while self._pending:
            self._expand(*self._pending.pop())

    def compute_reach(self) -> None:
        """Coppie che raggiungono un rilievo: ricerca all'indietro dalle coppie con rilievi locali."""
        parents: dict = {}
        for key, edges in self.edges.items():
            for _seg, child in edges:
                parents.setdefault(child, []).append(key)
        reach = {key for key, own in self.local.items() if own}
        stack = list(reach)
        while stack:
            for parent in parents.get(stack.pop(), ()):
                if parent not in reach:
                    reach.add(parent)
                    stack.append(parent)
        self.reach = reach

    def report(self, root):
        """`(rilievi, confini)` della parte inline sotto `root`, calcolato una volta per coppia radice.

        `rilievi` = le coppie con rilievi locali fino ai confini `$ref`; `confini` = le coppie
        etichettate raggiunte direttamente che portano a un rilievo. Si scende solo nelle coppie di
        `reach`; si tengono i puntatori al genitore (nessun testo: il percorso si rende solo per le
        voci mostrate, con `text`). Ogni coppia e arco costa un passo del budget."""
        hit = self._reports.get(root)
        if hit is not None:
            return hit[0], hit[1]
        budget = self.budget
        found, used, used_seen = [], [], set()
        parent = {root: None}
        stack = [root]
        while stack:
            key = stack.pop()
            _charge(budget)
            if self.local[key]:
                found.append(key)
            for seg, child in self.edges[key]:
                if child not in self.reach:
                    continue
                _charge(budget)
                if self.label.get(child):
                    if child not in used_seen:
                        used_seen.add(child)
                        used.append(child)
                elif child not in parent:
                    parent[child] = (key, seg)
                    stack.append(child)
        self._reports[root] = (found, used, parent)
        return found, used

    def text(self, root, pair, index) -> str:
        """Testo del rilievo `index` della coppia `pair` sotto `root`, reso solo per una voce tenuta.

        Il percorso si legge dalla foglia verso la radice e si ferma dopo `MAX_PATH_CHARS` caratteri
        (poi `…` in testa); ogni nome e tagliato a `MAX_NAME_CHARS`. Al massimo `MAX_CHANGES` voci
        di questa misura: il costo e limitato senza addebiti al budget."""
        rule, local_segs, tail = self.local[pair][index]
        parent = self._reports[root][2]

        def upward():
            yield from reversed(local_segs)
            link = parent[pair]
            while link is not None:
                yield link[1]
                link = parent[link[0]]

        names, size, cut = [], 0, False
        for seg in upward():
            if size >= MAX_PATH_CHARS:
                cut = True
                break
            name = None if seg[0] == "i" else _clip(seg[1])
            names.append(name)
            size += 2 if name is None else len(name) + 1
        parts = ["…"] if cut else []
        for name in reversed(names):
            parts.append("[]" if name is None else (f".{name}" if parts else name))
        place = "".join(parts)
        if rule == "TYPE_CHANGED":
            return f"{place or '(radice)'}: {_types_text(tail[0])} -> {_types_text(tail[1])}"
        if rule == "REQUEST_ENUM_VALUE_REMOVED":
            shown = ", ".join(_clip(value) for value in tail[:MAX_ENUM_SHOWN])
            more = f" e altri {len(tail) - MAX_ENUM_SHOWN}" if len(tail) > MAX_ENUM_SHOWN else ""
            return f"{place or '(radice)'} non accetta piu {shown}{more}"
        if rule == "REQUEST_PROPERTY_REQUIRED_ADDED":
            return f"{place} e ora obbligatoria"
        return f"{place} non e piu nella risposta"


class _Changes:
    """Raccolta limitata: le prime `MAX_CHANGES` voci distinte, le altre solo contate.

    I duplicati si riconoscono da una chiave strutturale (regola, coppia, indice, operazione), fatta
    di riferimenti a oggetti gia esistenti: nessun testo si costruisce per riconoscerli. Il testo
    (`render`, stringa o funzione) si produce solo per le voci tenute. Ogni voce proposta costa un
    passo del budget, quindi anche l'insieme delle chiavi e limitato."""

    def __init__(self, budget):
        self.budget = budget
        self.kept: list[dict] = []
        self.total = 0
        self._marks: set = set()

    def add(self, mark, rule, method, path, render):
        _charge(self.budget)
        if mark in self._marks:
            return
        self._marks.add(mark)
        self.total += 1
        if len(self.kept) < MAX_CHANGES:
            detail = render if isinstance(render, str) else render()
            self.kept.append({"rule": rule, "method": method, "path": path, "detail": detail})


def breaking_internal(old: dict, new: dict) -> tuple[list[dict], int]:
    """Modifiche incompatibili tra due contratti (H14): `(voci, totale)`, con al massimo
    `MAX_CHANGES` voci `{"rule", "method", "path", "detail"}` e `totale` il conteggio vero.

    Le coppie di schemi formano un grafo costruito una volta (`_PairGraph`). Ogni `$ref` locale e un
    confine (S13): i rilievi oltre il confine compaiono una volta sola con `path` = il testo del
    `$ref`; ogni operazione che usa direttamente un confine con rilievi riceve una voce
    `SCHEMA_CHANGED` (richiesta e risposta distinte). I rilievi nella parte inline hanno
    `method`/`path` dell'operazione. Ordine: regole sulle operazioni, rilievi sui confini,
    rilievi inline e voci `SCHEMA_CHANGED`. Ogni testo preso dal documento (percorso, nome,
    `$ref`, tipo, media type) entra in una voce tagliato a `MAX_NAME_CHARS` caratteri. Un solo
    budget (`MAX_NODES`) per costruzione, visita e voci."""
    budget = {"steps": 0}
    out = _Changes(budget)
    add = out.add
    graph = _PairGraph(old, new, budget)
    jobs: list = []
    new_ops: dict = {}
    for m, p, item, op in _iter_operations(new):
        new_ops.setdefault((m, _normalized(str(p))), []).append((str(p), item, op))
    new_paths = ({_normalized(str(p)) for p in new["paths"]}
                 if isinstance(new.get("paths"), dict) else set())

    def compare_schema(old_raw, new_raw, request, boundary, prefix, method, key, shown):
        root = graph.add_root(old_raw, new_raw, request, boundary)
        if root is not None:
            jobs.append((method, key, shown, _clip(prefix), root))

    def compare(old_media, new_node, request, prefix, removed, method, key, shown):
        """`new_node` e il corpo o la risposta nuova; `removed(media)` segnala un media type tolto."""
        content = new_node.get("content") if isinstance(new_node, dict) else None
        known = not _unresolved(new, new_node) and not _unresolved(new, content)
        new_media = _MediaTypes(_media_with_boundary(new, content, None), request)
        for media, (schema, boundary) in old_media.items():
            match = new_media.find(media)
            if match is not None:
                compare_schema(schema, match[0], request, boundary, prefix(media),
                               method, key, shown)
            elif known:
                removed(media)

    for method, old_key, old_item, old_op in _iter_operations(old):
        old_key = str(old_key)
        norm = _normalized(old_key)

        if (method, norm) not in new_ops:
            shown_old = _clip(old_key)
            if norm not in new_paths:
                add(("PATH_REMOVED", method, old_key), "PATH_REMOVED", method, shown_old,
                    f"il percorso {shown_old} non esiste piu")
            else:
                add(("OPERATION_REMOVED", method, old_key), "OPERATION_REMOVED", method, shown_old,
                    f"{method} {shown_old} non esiste piu")
            continue
        candidates = new_ops[(method, norm)]
        key, new_item, new_op = next((c for c in candidates if c[0] == old_key), candidates[0])
        shown = _clip(key)

        def emit(rule, tag, detail, _m=method, _key=key, _shown=shown):
            add((rule, tag, _m, _key), rule, _m, _shown, detail)

        old_params = _params(old, old_item, old_op, old_key)
        new_params = _params(new, new_item, new_op, key)
        for pkey, param in new_params.items():
            before = old_params.get(pkey)
            name = _clip(param["name"])
            if param.get("required") is True and (before is None or before.get("required") is not True):
                emit("PARAM_REQUIRED_ADDED", pkey,
                     f"il parametro {name} ({_clip(pkey[1])}) e ora obbligatorio")
            if before is not None:
                a = _types_of(resolve(old, before.get("schema")))
                b = _types_of(resolve(new, param.get("schema")))
                if _types_break(a, b, True):
                    emit("TYPE_CHANGED", pkey,
                         f"il parametro {name} passa da {_types_text(a)} a {_types_text(b)}")
                else:
                    compare_schema(before.get("schema"), param.get("schema"), True, None,
                                   f"parametro {name}", method, key, shown)

        old_body = resolve(old, old_op.get("requestBody"))
        new_body = resolve(new, new_op.get("requestBody"))
        if isinstance(new_body, dict):
            was_required = isinstance(old_body, dict) and old_body.get("required") is True
            if new_body.get("required") is True and not was_required:
                emit("REQUEST_BODY_REQUIRED", None, "il corpo della richiesta e ora obbligatorio")
        if isinstance(old_body, dict):
            compare(_media_with_boundary(old, old_body.get("content"),
                                         _local_ref(old_op.get("requestBody"))),
                    new_body, True, lambda media: media,
                    lambda media: emit("REQUEST_MEDIA_REMOVED", media,
                                       f"il corpo della richiesta non accetta piu {_clip(media)}"),
                    method, key, shown)

        old_resp = resolve(old, old_op.get("responses"))
        new_resp = resolve(new, new_op.get("responses"))
        if not isinstance(old_resp, dict):
            continue
        resp_boundary = _local_ref(old_op.get("responses"))
        new_by_code = ({str(c).upper(): r for c, r in new_resp.items()}
                       if isinstance(new_resp, dict) else {})
        for code, raw in old_resp.items():
            if not _SUCCESS.match(str(code)):
                continue
            if str(code).upper() not in new_by_code:
                emit("RESPONSE_REMOVED", str(code).upper(), f"la risposta {code} non esiste piu")
                continue
            before = resolve(old, raw)
            after = resolve(new, new_by_code[str(code).upper()])
            if not isinstance(before, dict) or not isinstance(after, dict):
                continue
            compare(_media_with_boundary(old, before.get("content"),
                                         _local_ref(raw) or resp_boundary),
                    after, False, lambda _media, _c=str(code): _c,
                    lambda media, _c=str(code): emit(
                        "RESPONSE_MEDIA_REMOVED", (_c, media),
                        f"la risposta {_clip(_c)} non offre piu {_clip(media)}"),
                    method, key, shown)

    graph.compute_reach()
    # prima i rilievi sui confini condivisi (la causa), poi le voci delle operazioni
    for pair in graph.labelled:
        if pair not in graph.reach:
            continue
        label = graph.label[pair]
        where, name = _clip(label), _label_name(label)
        found, _used = graph.report(pair)
        for member in found:
            for index, (rule, _segs, _tail) in enumerate(graph.local[member]):
                # richiesta e risposta della stessa coppia di nodi danno lo stesso rilievo una volta
                add((rule, member[0], member[1], index, label), rule, "", where,
                    lambda p=pair, m=member, i=index, n=name: f"{graph.text(p, m, i)} (schema {n})")
    for method, key, shown, prefix, root in jobs:
        if root not in graph.reach:
            continue
        found, used = ((), (root,)) if graph.label.get(root) else graph.report(root)
        for member in found:
            for index, (rule, _segs, _tail) in enumerate(graph.local[member]):
                add((rule, member, index, method, key), rule, method, shown,
                    lambda r=root, m=member, i=index, x=prefix: f"{x} {graph.text(r, m, i)}")
        for child in used:
            label, request = graph.label[child], child[2]
            side = "nella richiesta" if request else "nella risposta"
            add(("SCHEMA_CHANGED", label, request, method, key), "SCHEMA_CHANGED", method, shown,
                lambda n=label, s=side: f"usa lo schema {_label_name(n)} {s}, "
                                        "che ha modifiche incompatibili")
    return out.kept, out.total


def oasdiff_changes(json_text: str) -> list[dict]:
    """Converte l'uscita JSON di `oasdiff breaking -f json`: ogni voce di livello ERR e una modifica."""
    if not json_text.strip():
        return []
    try:
        items = json.loads(json_text)
    except (ValueError, RecursionError) as exc:
        raise AvtError("TOOL_FAILED", f"Uscita di oasdiff non leggibile: {exc}",
                       status="error") from exc
    if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
        raise AvtError("TOOL_FAILED",
                       "Uscita di oasdiff non leggibile: attesa una lista di modifiche",
                       status="error")
    changes = []
    for item in items:
        level = item.get("level")
        if isinstance(level, bool) or _clip(level).upper() not in ("ERR", "ERROR", "3"):
            continue
        changes.append({"rule": _clip(item.get("id") or "oasdiff"),
                        "method": _clip(item.get("operation") or ""),
                        "path": _clip(item.get("path") or "", MAX_PATH_CHARS),
                        "detail": _clip(item.get("text") or item.get("details") or "",
                                        MAX_PATH_CHARS)})
    return changes


_REQ_ID = re.compile(r"\b(?:REQ|NFR)-[0-9]{4}\b")
MAX_TRACE_DETAILS = 1000
MAX_TRACE_IDS = 100
MAX_TRACE_ENDPOINTS = 1000
MAX_TRACE_LISTED_IDS = 20
_API = re.compile(r"\bapi\b", re.IGNORECASE)


def _string_ids(text: str, cache: dict) -> list[str]:
    """Primi ID di una stringa (al massimo MAX_TRACE_IDS + 1), una volta sola per oggetto
    stringa: gli alias YAML condividono lo stesso oggetto."""
    hit = cache.get(id(text))
    if hit is None:
        found = []
        for match in _REQ_ID.finditer(text):
            found.append(match.group())
            if len(found) > MAX_TRACE_IDS:
                break
        hit = cache[id(text)] = (text, found)  # tiene viva la stringa: l'id resta valido
    return hit[1]


def _op_ids(op: dict, cache: dict) -> tuple[list[str], bool, list[str]]:
    """ID citati da un'operazione (`x-requirements`, `summary`, `description`): al massimo
    MAX_TRACE_IDS ID DISTINTI, ognuno una volta (un ID ripetuto non nasconde i successivi); se ce
    ne sono di piu il secondo valore e vero. Il terzo sono i problemi di forma di `x-requirements`.
    Ogni stringa si legge una volta (quelle ripetute per alias sono in `cache`); la lettura si
    ferma appena gli ID distinti superano il tetto."""
    ids: dict[str, None] = {}
    problems: list[str] = []

    def collect(text: str) -> bool:
        for rid in _string_ids(text, cache):
            ids[rid] = None
        return len(ids) > MAX_TRACE_IDS

    declared = op.get("x-requirements")
    full = False
    if declared is not None and not isinstance(declared, list):
        problems.append("x-requirements deve essere una lista di ID")
    elif isinstance(declared, list):
        for item in declared:
            if isinstance(item, str):
                if collect(item):
                    full = True
                    break
            elif "x-requirements contiene un valore che non e una stringa" not in problems:
                problems.append("x-requirements contiene un valore che non e una stringa")
    if not full:
        for key in ("summary", "description"):
            if isinstance(op.get(key), str) and collect(op[key]):
                break
    listed = list(ids)
    return listed[:MAX_TRACE_IDS], len(listed) > MAX_TRACE_IDS, problems


class _Bounded:
    """Raccoglie al massimo MAX_TRACE_DETAILS rilievi e conta tutti gli altri."""

    def __init__(self):
        self.items: list[Detail] = []
        self.total = 0

    def add(self, code: str, severity: str, message: str, where: str | None) -> None:
        self.total += 1
        if len(self.items) < MAX_TRACE_DETAILS:
            self.items.append(Detail(code, severity, message, where))


def trace_full(doc: dict, reqs) -> tuple[list[dict], list[Detail], dict]:
    """Collega le operazioni ai requisiti. Ritorna gli endpoint (`method`, `path`,
    `requirements`, al massimo MAX_TRACE_LISTED_IDS; al massimo MAX_TRACE_ENDPOINTS, gli altri si contano nel dettaglio
    TRACE_TRUNCATED) e i rilievi: ENDPOINT_WITHOUT_REQ e REQ_WITHOUT_ENDPOINT (error);
    UNDEFINED_ID (ID non definito o rimosso, una volta per ID) e CONTRACT_INVALID (warning; una
    sola voce per tutte le operazioni oltre MAX_TRACE_IDS ID distinti). Al massimo MAX_TRACE_DETAILS
    errori e MAX_TRACE_DETAILS avvisi, piu un riepilogo coi totali veri."""
    active = {r.id for r in reqs.requirements if r.active}
    removed = {r.id for r in reqs.requirements if not r.active} - active
    cited: set[str] = set()
    cache: dict = {}
    endpoints: list[dict] = []
    operations_total = 0
    errors, warnings = _Bounded(), _Bounded()
    undefined: dict[str, list] = {}
    crowded: list | None = None  # [prima operazione, quante] oltre MAX_TRACE_IDS ID distinti
    for method, path, op in operations(doc):
        operations_total += 1
        ids, more, problems = _op_ids(op, cache)
        where = f"{method} {_clip(path, MAX_PATH_CHARS)}"
        for problem in problems:
            warnings.add("CONTRACT_INVALID", "warning", problem, where)
        if more:
            crowded = crowded or [where, 0]
            crowded[1] += 1
        if not ids:
            errors.add("ENDPOINT_WITHOUT_REQ", "error",
                       "L'operazione non cita nessun requisito", where)
        for rid in ids:
            cited.add(rid)
            if rid not in active:
                seen = undefined.setdefault(rid, [where, 0])
                seen[1] += 1
        if len(endpoints) < MAX_TRACE_ENDPOINTS:
            entry = {"method": method, "path": _clip(path, MAX_PATH_CHARS),
                     "requirements": ids[:MAX_TRACE_LISTED_IDS]}
            if more or len(ids) > MAX_TRACE_LISTED_IDS:
                entry["requirements_truncated"] = True
            endpoints.append(entry)
    if crowded:
        warnings.add("CONTRACT_INVALID", "warning",
                     f"{crowded[1]} operazioni citano piu di {MAX_TRACE_IDS} ID distinti: per "
                     f"ognuna si considerano i primi {MAX_TRACE_IDS}", crowded[0])
    for rid, (where, count) in undefined.items():
        warnings.add("UNDEFINED_ID", "warning",
                     f"{rid} {'e rimosso' if rid in removed else 'non e definito'} "
                     "nel documento dei requisiti "
                     f"(citato da {count} operazioni)", where)
    for req in reqs.requirements:
        if req.active and _API.search(req.field("Interfaccia")) and req.id not in cited:
            errors.add("REQ_WITHOUT_ENDPOINT", "error",
                       f"{req.id} ha un'interfaccia API ma nessuna operazione lo cita", req.id)
    found = errors.items + warnings.items
    omitted_endpoints = operations_total - len(endpoints)
    omitted = (errors.total - len(errors.items)) + (warnings.total - len(warnings.items))
    if omitted or omitted_endpoints:
        found.append(Detail(
            "TRACE_TRUNCATED", "warning",
            f"... {omitted} rilievi omessi (totale {errors.total + warnings.total}, "
            f"di cui {errors.total} errori) e {omitted_endpoints} endpoint omessi "
            f"(totale {operations_total})"))
    totals = {"operations": operations_total, "errors": errors.total, "warnings": warnings.total}
    return endpoints, found, totals


def trace(doc: dict, reqs) -> tuple[list[dict], list[Detail]]:
    """Come `trace_full`, senza i totali veri."""
    endpoints, found, _totals = trace_full(doc, reqs)
    return endpoints, found
