"""Messaggi di esempio contro il loro JSON Schema (`message-schema.py`, piano 2A Task 3)."""
import json
from pathlib import Path

from . import inputs
from .errors import AvtError
from .jsonschema_lite import Schemas
from .options import MAX_NODES, PARSE_ERRORS, count_nodes, parse
from .result import Detail
from .text import CappedDetails, clip
from .walk import bounded_walk

MAX_ENTRIES = 10_000
MAX_SHOWN = 5


def _load_schema(root: Path, arg: str) -> dict:
    _, text = inputs.read_text(root, arg, label="Lo schema", missing_code="INPUT_NOT_FOUND",
                               errors="strict")
    try:
        schema = parse(text)
    except PARSE_ERRORS as exc:
        raise AvtError("SCHEMA_INVALID", f"Schema illeggibile: {clip(str(exc))}",
                       status="fail") from exc
    if not isinstance(schema, dict):
        raise AvtError("SCHEMA_INVALID", "Lo schema deve essere una mappa", status="fail")
    if count_nodes(schema, MAX_NODES) > MAX_NODES:
        raise AvtError("INPUT_TOO_LARGE", f"Lo schema supera {MAX_NODES} nodi", status="fail")
    if "asyncapi" in schema or "openapi" in schema:
        raise AvtError("CONTRACT_FORMAT_UNSUPPORTED", "Serve il JSON Schema del messaggio, non "
                       "l'intero contratto AsyncAPI o OpenAPI", status="not_run")
    return schema


def _not_json(name: str):
    raise ValueError(name)


def check(root: Path, schema_arg: str, samples: str) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, conti): ogni file `.json` sotto `samples` e un messaggio."""
    schema = _load_schema(root, schema_arg)
    base_root, folder = inputs.resolve(root, samples, kind="dir", label="La cartella dei messaggi",
                                       missing_code="PATH_NOT_FOUND")
    details = CappedDetails()
    extra = {"messages_checked": 0, "messages_invalid": 0}
    schemas = Schemas(schema)
    problems = schemas.problems(schema)
    for problem in problems:
        invalid = problem.kind == "invalid"
        details.add(Detail("SCHEMA_INVALID" if invalid else "SCHEMA_KEYWORD_UNSUPPORTED",
                           {"invalid": "error", "note": "info"}.get(problem.kind, "warning"),
                           problem.message, problem.where or clip(schema_arg)))
    if any(p.kind != "note" for p in problems):  # nessun messaggio si puo dire valido
        return "fail" if details.error_total else "not_run", details.result(), extra
    if not schemas.constrains(schema):
        raise AvtError("SCHEMA_INVALID", "Lo schema non ha vincoli: accetterebbe qualunque "
                                         "messaggio", status="fail")
    files, truncated = bounded_walk(base_root, folder, accept=lambda name: True,
                                    max_entries=MAX_ENTRIES, skipped=details)
    if truncated:
        details.add(Detail("WALK_TRUNCATED", "warning",
                           f"Visita interrotta dopo {MAX_ENTRIES} voci"))
    for path, _ in files:
        where = path.relative_to(base_root).as_posix()
        if path.suffix.lower() != ".json":
            details.add(Detail("FILE_SKIPPED", "warning", "Non è un file .json", clip(where)))
            continue
        extra["messages_checked"] += 1
        code, reason = "MESSAGE_INVALID", None
        try:
            _, text = inputs.read_text(base_root, where, label="Il messaggio",
                                       missing_code="PATH_NOT_FOUND", errors="strict")
            # un'istanza per messaggio: il tetto dei passi vale per ciascuno
            found = Schemas(schema).violations(json.loads(text, parse_constant=_not_json), schema)
        except (ValueError, RecursionError):
            reason = "non è JSON valido"
        except AvtError as exc:
            code, reason = exc.code, exc.message
        else:
            if found:
                shown = [f"{v.path or '(radice)'}: {v.message}" for v in found[:MAX_SHOWN]]
                more = [f"altre {len(found) - MAX_SHOWN}"] if len(found) > MAX_SHOWN else []
                reason = "; ".join(shown + more)
        if reason:
            extra["messages_invalid"] += 1
            details.add(Detail(code, "error", f"Messaggio non valido: {reason}", clip(where)))
    if not extra["messages_checked"]:
        details.add(Detail("NO_SAMPLES", "warning", "Nessun messaggio .json nella cartella",
                           clip(samples)))
    # una visita interrotta lascia messaggi non letti: niente `pass`
    complete = extra["messages_checked"] and not truncated
    status = "fail" if details.error_total else "pass" if complete else "not_run"
    return status, details.result(), extra
