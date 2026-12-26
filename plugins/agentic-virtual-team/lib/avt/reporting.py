"""Controlli sui messaggi per l'utente: titoli, campi dell'approvazione e lunghezza (F13)."""

import re
from pathlib import Path

import yaml

from avt.approvals import REJECT
from avt.entries import _split_frontmatter
from avt.errors import AvtError
from avt.result import Detail

REQUIRED_HEADINGS: dict[str, tuple[str, ...]] = {
    "approval": ("Che cosa è successo", "Che cosa si chiede", "Opzioni", "Raccomandazione"),
    "notification": ("Che cosa è successo", "Che cosa cambia", "Prossimo passo"),
    "status": ("Dove siamo", "Fatto di recente", "In corso", "In attesa dell'utente",
               "Problemi e rischi", "Costo e tempo", "Prossimi passi"),
}

# Parole del corpo (dopo il frontmatter, titoli compresi) oltre le quali il messaggio è troppo lungo.
REPORT_MAX_WORDS = {"approval": 300, "notification": 200, "status": 400}

_FENCE = re.compile(r"^\s*(```|~~~)")


def _normalize(text: str) -> str:
    """Titolo senza numero iniziale, senza enfasi Markdown, senza maiuscole."""
    text = re.sub(r"^\s*\d+\s*[.)]?\s*", "", text.replace("*", "").replace("_", " "))
    return re.sub(r"\s+", " ", text).strip().casefold()


def _headings(body: str) -> list[str]:
    found, fenced = [], False
    for line in body.splitlines():
        if _FENCE.match(line):
            fenced = not fenced
            continue
        m = None if fenced else re.match(r"^##\s+(.*?)\s*#*\s*$", line)
        if m:
            found.append(_normalize(m.group(1)))
    return found


def _split(text: str) -> tuple[dict, str, str | None]:
    """(frontmatter, corpo, errore del frontmatter). Il frontmatter è facoltativo."""
    text = text.lstrip("﻿")
    parts = _split_frontmatter(text)
    if parts is None:  # assente o non chiuso: tutto è corpo
        return {}, text, None
    head, body = parts
    try:
        meta = yaml.safe_load(head)
    except yaml.YAMLError as exc:
        return {}, body, f"YAML non valido ({exc})"
    if meta is None:
        meta = {}
    if not isinstance(meta, dict):
        return {}, body, "il frontmatter non è una mappa"
    return meta, body, None


def _check_approval_fields(meta: dict, where: str) -> list[Detail]:
    out: list[Detail] = []

    def missing(msg):
        out.append(Detail("FIELD_MISSING", "error", msg, where))

    question = meta.get("question")
    if not (isinstance(question, str) and question.strip()):
        missing("Frontmatter: manca `question`")
    options = meta.get("options")
    ids: list[str] = []
    if not isinstance(options, list) or len(options) < 2:
        missing("Frontmatter: servono almeno 2 `options`")
        options = options if isinstance(options, list) else []
    for i, opt in enumerate(options, 1):
        if not isinstance(opt, dict):
            missing(f"Opzione {i}: non è una mappa con `id`, `label`, `consequences`")
            continue
        oid = opt.get("id")
        for key in ("id", "label", "consequences"):
            val = opt.get(key)
            if val is None or (isinstance(val, str) and not val.strip()):
                missing(f"Opzione {i}: manca `{key}`")
        if oid is not None:
            ids.append(str(oid))
    if REJECT not in ids:
        missing(f"Frontmatter: manca l'opzione di rifiuto con `id: {REJECT}`")
    rec = meta.get("recommendation")
    if rec is None or str(rec) not in ids:
        missing(f"Frontmatter: `recommendation` ({rec!r}) non è tra gli `id` delle opzioni")
    return out


def check(path: Path, kind: str) -> list[Detail]:
    """Titoli richiesti, campi dell'approvazione e lunghezza. Vuoto = messaggio valido."""
    if kind not in REQUIRED_HEADINGS:
        raise AvtError("ARGS_INVALID", f"--kind non valido: {kind!r}")
    path = Path(path)
    where = path.as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return [Detail("MESSAGE_NOT_FOUND", "error",
                       f"Messaggio assente o illeggibile: {where}", where)]
    meta, body, meta_error = _split(text)
    out: list[Detail] = []

    present = _headings(body)
    for title in REQUIRED_HEADINGS[kind]:
        wanted = _normalize(title)
        if not any(h.startswith(wanted) for h in present):
            out.append(Detail("FIELD_MISSING", "error", f"Manca la parte «{title}» (titolo `## `)",
                              where))

    if kind == "approval":
        if meta_error:
            out.append(Detail("FIELD_MISSING", "error", f"Frontmatter: {meta_error}", where))
        else:
            out.extend(_check_approval_fields(meta, where))

    words = len(body.split())
    limit = REPORT_MAX_WORDS[kind]
    if words > limit:
        out.append(Detail("TOO_LONG", "error",
                          f"Il corpo ha {words} parole; il massimo per questo tipo è {limit}",
                          where))
    return out
