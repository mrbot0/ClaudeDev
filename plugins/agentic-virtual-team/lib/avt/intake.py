"""Liste di controllo del primo turno e registro delle domande di contesto (F4)."""

import json
import re
from pathlib import Path

from avt import clock
from avt.agents import require_agent
from avt.errors import AvtError
from avt.locking import atomic_write_text, file_lock
from avt.paths import area_path

TYPES = ("web", "mobile", "porting", "integrazione", "dati", "desktop")
REFERENCES = Path(__file__).resolve().parents[2] / "skills" / "context-intake" / "references"
COMMON_SECTION = "Voci comuni"
_ITEM = re.compile(r"^\s*[-*]\s+(\S.*?)\s*$")


def checklist(project_type: str) -> list[dict]:
    """Voci della lista del tipo: [{"id", "section", "text"}] nell'ordine del file."""
    path = REFERENCES / f"checklist-{project_type}.md"
    if project_type not in TYPES or not path.is_file():
        raise AvtError("TYPE_UNKNOWN",
                       f"Tipo di progetto senza lista di controllo: {project_type!r} "
                       f"(tipi: {', '.join(TYPES)})", "fail")
    items: list[dict] = []
    section, prefix, count = None, None, 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            prefix = "comune" if section == COMMON_SECTION else project_type
            count = 0
            continue
        match = _ITEM.match(line)
        if section and match:
            count += 1
            items.append({"id": f"{prefix}-{count}", "section": section, "text": match.group(1)})
    return items


def _dir(root: Path, create: bool = False) -> Path:
    return area_path(root, "intake", create=create)


def _project_file(root: Path) -> Path:
    return _dir(root) / "progetto.json"


def _log_file(root: Path) -> Path:
    return _dir(root) / "registro.jsonl"


def set_type(root: Path, project_type: str) -> None:
    checklist(project_type)  # valida il tipo
    _dir(root, create=True)
    atomic_write_text(_project_file(root),
                      json.dumps({"type": project_type}, ensure_ascii=False) + "\n")


def _registered_type(root: Path) -> str:
    path = _project_file(root)
    if not path.is_file():
        raise AvtError("TYPE_NOT_SET",
                       "Tipo di progetto non registrato: usare `checklist <tipo> --set`.", "not_run")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        project_type = data["type"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise AvtError("STATE_CORRUPT", f"File del tipo illeggibile: {path} ({exc})")
    if not isinstance(project_type, str):
        raise AvtError("STATE_CORRUPT", f"Tipo non valido in {path}")
    return project_type


def _rows(root: Path) -> list[dict]:
    path = _log_file(root)
    if not path.is_file():
        return []
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError as exc:
            raise AvtError("STATE_CORRUPT", f"Registro illeggibile: {path}:{number} ({exc})")
        if not isinstance(row, dict):
            raise AvtError("STATE_CORRUPT", f"Riga non valida nel registro: {path}:{number}")
        rows.append(row)
    return rows


def record(root: Path, question: str, answer: str, item: str | None = None,
           topic: str | None = None, agent: str | None = None) -> dict:
    if not (question or "").strip() or not (answer or "").strip():
        raise AvtError("ARGS_INVALID", "Domanda e risposta non possono essere vuote.")
    if agent is not None:
        require_agent(agent)
    if item is not None:
        known = {i["id"] for i in checklist(_registered_type(root))}
        if item not in known:
            raise AvtError("ITEM_UNKNOWN",
                           f"La voce {item!r} non è nella lista del tipo registrato.", "fail")
    row = {"at": clock.iso(clock.now()), "agent": agent, "topic": topic, "item": item,
           "question": question.strip(), "answer": answer.strip()}
    path = _log_file(root)
    _dir(root, create=True)
    with file_lock(path):
        _rows(root)  # un registro rovinato non si estende
        with open(path, "a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def missing(root: Path) -> list[dict]:
    """Voci del tipo registrato senza risposta registrata con il loro `item`."""
    items = checklist(_registered_type(root))
    answered = {row.get("item") for row in _rows(root)}
    return [i for i in items if i["id"] not in answered]


def asked(root: Path, topic: str | None = None) -> list[dict]:
    rows = _rows(root)
    if topic is None:
        return rows
    wanted = topic.strip().lower()
    return [r for r in rows if isinstance(r.get("topic"), str) and r["topic"].strip().lower() == wanted]
