"""Bozza e controllo di `riepilogo.md` (file 00, 16.3-16.4).

Aperto e chiuso li decide chi scrive i punti (decisione P2 del piano 2C); qui si pretende la prova.
Il riepilogo si ricava per intero da tre fonti: i dati dell'archivio, `punti.jsonl` e `note.jsonl`
(temi, sintesi, azioni in piu, avvisi in piu, esclusioni). `draft` lo scrive, `check` lo ricalcola e
lo confronta riga per riga, cosi non puo dire altro."""
import hashlib
import json
import os
import re
from collections import Counter
from datetime import date
from pathlib import Path

from avt import clock, inputs
from avt.errors import AvtError
from avt.mailbox import (INDEX, MESSAGES, _read_index, archive_lock, locate, nfc, read_rows,
                         safe_text, write_private)
from avt.mailthread import CERTAIN, READ_INCOMPLETE, italian_day, person, threads
from avt.result import Detail
from avt.text import CappedDetails, clip

KINDS = {"key_point", "decision", "request", "question", "commitment", "deadline", "risk"}
STATUSES = {"key", "open", "closed"}
NOTES = {"themes", "synthesis", "action", "warning", "only", "excluded"}
POINTS, NOTE, SUMMARY, STATE = ("punti.jsonl", "note.jsonl", "riepilogo.md", "riepilogo.stato.json")
MAX_NOTE_CHARS = 2000
MAX_NAMED_UNREAD = 20
MAX_NAMED_IDS = 10
MAX_SHOWN_ATTACHMENTS = 50
TODO = "(da scrivere)"

_POINT_ID = re.compile(r"PT-\d{4,9}")
_ANY_CITATION = re.compile(r"\[\s?MSG-")
_CITED = re.compile(r"\[(MSG-\d{4,9})(?: ·[^\[\]\n]{0,200})?\]")
_RANGE = re.compile(r"T-(\d{4,9})(?: ?- ?T-(\d{4,9}))?")
# avvisi del messaggio che indeboliscono il riepilogo -> frase dell'avviso
_NOTICES = (
    ("injection_suspect", "Testo che sembra un'istruzione, trattato come dato"),
    ("encrypted", "Contenuto cifrato, non letto"),
    ("incomplete", "Contenuto letto solo in parte"),
    ("deleted_in_client", "Cancellati nel programma di posta"),
    ("alternative_differs", "Versione HTML e testo semplice diverse, tenute entrambe"),
    ("duplicate_differs", "Copie diverse dello stesso messaggio, tenuta la piu lunga"),
)
_INCOMPLETE = {"body_truncated", "structure_too_deep", "part_unreadable", "winmail_dat"}


class _Data:
    """Cio che si ricava dall'archivio, e le righe che ne derivano."""

    def __init__(self, folder: Path):
        self.folder = folder
        self.threads = threads(folder)
        if not self.threads:
            raise AvtError("INPUT_NOT_FOUND", "nessun thread nell'archivio: lanciare mail-thread.py",
                           status="fail")
        self.order = {m: n for t in self.threads.values() for n, m in enumerate(t["messages"])}
        place = {m: t for t, data in self.threads.items() for m in data["messages"]}
        self.messages: dict[str, dict] = {}
        self.names: dict[str, str] = {}
        for row in read_rows(folder / MESSAGES):
            flags = set(row["parse_warnings"])
            if flags & _INCOMPLETE:
                flags.add("incomplete")
            self.messages[row["id"]] = {
                "day": italian_day(row), "when": clock.parse_iso(row["date"]), "person": person(row),
                "thread": place.get(row["id"]), "flags": flags,
                "attachments": [nfc(a["name"]) for a in row["attachments"]],
                "sha": row["sha256"]}
            self.names.setdefault(row["from"]["address"], person(row))
        self.orphans = [m for m, d in self.messages.items() if d["thread"] is None]
        self.ghosts = sorted(set(place) - set(self.messages))
        index = _read_index(folder / INDEX)
        unread = index.get("unread")
        self.unread = [nfc(f["file"]) for f in (unread if isinstance(unread, list) else [])
                       if isinstance(f, dict) and isinstance(f.get("file"), str)]
        self.outside = index.get("outside_period") or 0
        self.incomplete = index.get("complete") is False
        found = index.get("suspect_separators")
        self.separators = [(nfc(str(x.get("file"))), x.get("count")) for x in
                           (found if isinstance(found, list) else []) if isinstance(x, dict)]

    # --- righe ricavate ---
    def cite(self, mid: str) -> str:
        m = self.messages[mid]
        return f"[{mid} · {m['day']} · {m['person']}]"

    def _period(self, ids) -> str:
        found = [self.messages[m] for m in ids if m in self.messages]
        if not found:
            return "Periodo: nessuno."
        first, last = (f(found, key=lambda m: m["when"]) for f in (min, max))
        return f"Periodo: {first['day']} - {last['day']}. Messaggi: {len(found)}."

    def _people(self, ids, limit: int) -> str:
        count = Counter(self.messages[m]["person"] for m in ids if m in self.messages)
        names = [n for n, _ in sorted(count.items(), key=lambda x: (-x[1], x[0]))]
        out = ", ".join(names[:limit])
        out += f" e altri {len(names) - limit}" if len(names) > limit else ""
        return _stop(out)

    def overview(self) -> list[str]:
        return [f"{self._period(self.messages)} Thread: {len(self.threads)}.",
                f"Partecipanti principali: {self._people(self.messages, 8)}"]

    def heading(self, tid: str) -> str:
        t = self.threads[tid]
        return (f"{self._period(t['messages'])} Partecipanti: {self._people(t['messages'], 8)} "
                f"Ricostruzione: {t['threading_method']} ({t.get('confidence')}).")

    def owner(self, owner: str | None) -> str:
        if not owner:
            return "da definire"
        return self.names.get(owner.strip().lower()) or safe_text(owner, 100)

    def line(self, point: dict, general: bool = False) -> str:
        """Riga del punto, uguale in ogni sezione in cui compare."""
        text = " ".join(nfc(point["text"]).split())
        text = _stop(text)
        out = f"- **{point['id']}** " + (f"[{point['thread']}] " if general else "") + text
        if point["status"] == "key":
            return f"{out} {' '.join(map(self.cite, point['evidence']))}"
        if point["status"] == "open":
            due = point["due"].strftime("%d/%m/%Y") if point["due"] else "nessuna"
            return (f"{out} Responsabile: {_stop(self.owner(point['owner']))} Scadenza: {due}. "
                    f"apre: {self.cite(point['opened_by'])}")
        return f"{out} apre: {self.cite(point['opened_by'])}; chiude: {self.cite(point['closed_by'])}"

    def action(self, point: dict) -> str:
        return (f"- **{point['id']}** {self.owner(point['owner'])}: "
                f"{_stop(' '.join(nfc(point['text']).split()))} {self.cite(point['opened_by'])}")

    def attachments(self, tid: str) -> list[str]:
        out = [f"- {a} {self.cite(m)}" for m in self.threads[tid]["messages"] if m in self.messages
               for a in self.messages[m]["attachments"]]
        if len(out) > MAX_SHOWN_ATTACHMENTS:
            out[MAX_SHOWN_ATTACHMENTS:] = [f"- Altri {len(out) - MAX_SHOWN_ATTACHMENTS} allegati: "
                                           f"vedi testo/{tid}.md"]
        return out

    def notices(self, excluded: set[str], silent: list[str]) -> list[str]:
        """Avvisi obbligatori: cio che indebolisce il riepilogo."""
        out = []
        if len(self.unread) > MAX_NAMED_UNREAD:
            out.append(f"- {len(self.unread)} file non letti: elenco in {INDEX}")
        else:
            out += [f"- File non letto: `{name}`" for name in self.unread]
        out += [f"- Separatori dubbi in `{name}`: {count}; due messaggi possono essere uniti in uno"
                for name, count in self.separators]
        if self.incomplete:
            out.append("- Lettura della posta interrotta: mancano messaggi")
        weak = [tid for tid, t in self.threads.items()
                if (t.get("confidence") or 0) < CERTAIN and tid not in excluded]
        if weak:
            out.append(f"- Thread di ricostruzione incerta: {_few(weak)}")
        if silent:
            out.append(f"- Thread senza punti ne sintesi: {_few(silent)}")
        for flag, text in _NOTICES:
            ids = [m for m, d in self.messages.items()
                   if flag in d["flags"] and (d["thread"] not in excluded or flag == "injection_suspect")]
            if ids:
                out.append(f"- {text}: {_few(ids)}")
        if self.outside:
            out.append(f"- Messaggi fuori dal periodo chiesto, ancora in archivio: {self.outside}")
        return out

    # --- punti.jsonl ---
    def points(self, text: str, error) -> dict[str, dict]:
        """Punti validi; di ogni riga con un problema si dice il motivo con `error`."""
        out: dict[str, dict] = {}
        for number, line in enumerate(text.split("\n"), 1):
            if not line.strip():
                continue
            where = f"{POINTS}:{number}"
            try:
                point = json.loads(line)
            except (ValueError, RecursionError):
                point = None
            problem = self._shape(point, out)
            if problem:
                error("INPUT_INVALID", problem, where)
                continue
            problem = self._evidence(point)
            if problem:
                error(problem[0], f"{point['id']}: {problem[1]}", where)
                continue
            out[point["id"]] = point
        return out

    def _shape(self, point, seen: dict) -> str | None:
        if not isinstance(point, dict) or not isinstance(point.get("id"), str) \
                or not _POINT_ID.fullmatch(point["id"]):
            return "riga senza un id PT-nnnn valido"
        pid = point["id"]
        if pid in seen:
            return f"{pid} ripetuto"
        if point.get("kind") not in KINDS or point.get("status") not in STATUSES:
            return f"{pid}: kind o status non ammesso"
        if not isinstance(point.get("thread"), str) or point["thread"] not in self.threads:
            return f"{pid}: thread inesistente"
        if not isinstance(point.get("text"), str) or not point["text"].strip():
            return f"{pid}: text vuoto"
        if _ANY_CITATION.search(point["text"]):
            return f"{pid}: le citazioni vanno in evidence, non in text"
        evidence = point.get("evidence")
        if not isinstance(evidence, list) or any(not isinstance(m, str) for m in evidence):
            return f"{pid}: evidence deve essere un elenco di messaggi"
        for key in ("owner", "due", "opened_by", "closed_by"):
            if not isinstance(point.setdefault(key, None), (str, type(None))):
                return f"{pid}: {key} non valido"
        if point["closed_by"] and point["status"] != "closed":
            return f"{pid}: closed_by su un punto che non e closed"
        if point["due"] is not None:
            try:
                point["due"] = date.fromisoformat(point["due"])
            except ValueError:
                return f"{pid}: due deve essere AAAA-MM-GG"
        return None

    def _evidence(self, point: dict) -> tuple[str, str] | None:
        unknown = [m for m in point["evidence"] if m not in self.messages]
        if not point["evidence"] or unknown:
            return "POINT_WITHOUT_EVIDENCE", (f"messaggio inesistente {clip(unknown[0])}" if unknown
                                              else "evidence vuoto")
        opener, closer = (self.messages.get(point[k]) for k in ("opened_by", "closed_by"))
        if opener is None:
            return "POINT_WITHOUT_EVIDENCE", "opened_by manca o non esiste nell'archivio"
        if opener["thread"] != point["thread"]:
            return "POINT_WITHOUT_EVIDENCE", (f"opened_by {point['opened_by']} e nel thread "
                                              f"{opener['thread']}, non in {point['thread']}")
        if point["status"] != "closed":
            return None
        if closer is None:
            problem = "manca il messaggio che chiude, o non esiste nell'archivio"
        elif point["closed_by"] == point["opened_by"]:
            problem = "il messaggio che apre non puo anche chiudere: e un punto chiave"
        elif closer["thread"] == opener["thread"] \
                and self.order[point["closed_by"]] < self.order[point["opened_by"]] \
                or closer["thread"] != opener["thread"] and closer["when"] < opener["when"]:
            problem = "il messaggio che chiude viene prima di quello che apre"
        else:
            return None
        return "CLOSED_WITHOUT_CLOSER", problem

    # --- note.jsonl ---
    def notes(self, text: str, error) -> dict[str, list[dict]]:
        """Note valide per tipo, con le citazioni scritte per intero."""
        out: dict[str, list[dict]] = {kind: [] for kind in NOTES}
        for number, line in enumerate(text.split("\n"), 1):
            if not line.strip():
                continue
            try:
                note = json.loads(line)
            except (ValueError, RecursionError):
                note = None
            code, problem = "INPUT_INVALID", None
            if not isinstance(note, dict) or note.get("kind") not in NOTES \
                    or not isinstance(note.get("text"), str) or not note["text"].strip():
                problem = f"serve un oggetto con kind ({', '.join(sorted(NOTES))}) e text"
            elif len(note["text"]) > MAX_NOTE_CHARS:
                problem = f"text oltre {MAX_NOTE_CHARS} caratteri"
            else:
                note["text"], cited, problem = self._expand(note["text"])
                code = "POINT_WITHOUT_EVIDENCE" if problem else code
                if not problem and note["kind"] in ("synthesis", "action"):
                    code, problem = self._cited(note, cited)
                elif not problem and note["kind"] in ("only", "excluded"):
                    note["ids"], problem = self._listed(note.get("threads"))
                    if re.search(r"[()]", note["text"]):
                        problem = "text (il motivo) senza parentesi"
            if not problem and note["kind"] in ("themes", "only") and out[note["kind"]]:
                problem = f"{note['kind']} ripetuto"
            if problem:
                error(code, f"nota: {problem}", f"{NOTE}:{number}")
            else:
                out[note["kind"]].append(note)
        if out["only"] and out["excluded"]:
            error("INPUT_INVALID", "only esclude gia tutti gli altri thread: togliere excluded", NOTE)
        return out

    def _expand(self, text: str) -> tuple[str, list[str], str | None]:
        text = " ".join(nfc(text).split())
        found = _CITED.findall(text)
        if len(found) != len(_ANY_CITATION.findall(text)):
            return text, found, "citazione fuori formato: basta [MSG-0001]"
        unknown = [m for m in found if m not in self.messages]
        if unknown:
            return text, found, f"messaggio inesistente: {clip(unknown[0])}"
        return _CITED.sub(lambda m: self.cite(m[1]), text), found, None

    def _cited(self, note: dict, cited: list[str]) -> tuple[str, str | None]:
        tid = note.get("thread")
        if not isinstance(tid, str) or tid not in self.threads:
            return "INPUT_INVALID", "thread inesistente"
        if not cited:
            return "POINT_WITHOUT_EVIDENCE", "nessuna citazione [MSG-nnnn]"
        if any(self.messages[m]["thread"] != tid for m in cited):
            return "POINT_WITHOUT_EVIDENCE", f"cita un messaggio che non e in {tid}"
        return "INPUT_INVALID", None

    def _listed(self, listed) -> tuple[set[str], str | None]:
        """Thread di un elenco come `T-0002, T-0005 - T-0009`."""
        out: set[str] = set()
        numbers = [(int(t[2:]), t) for t in self.threads]
        for item in listed.split(",") if isinstance(listed, str) else [""]:
            span = _RANGE.fullmatch(item.strip())
            low = int(span[1]) if span else 1
            high = int(span[2] or span[1]) if span else 0
            chosen = {t for n, t in numbers if low <= n <= high}
            if not chosen:
                return out, f"threads: nessun thread in '{clip(item.strip(), 60)}'"
            out |= chosen
        return out, None

    # --- thread cambiati dall'ultimo riepilogo in regola ---
    def state(self) -> dict[str, str]:
        return {tid: hashlib.sha256("\n".join(
            f"{m} {self.messages[m]['sha']}" for m in t["messages"] if m in self.messages
        ).encode()).hexdigest()[:16] for tid, t in self.threads.items()}

    def old(self) -> tuple[dict | None, dict]:
        """(thread dell'ultimo riepilogo in regola o `None`, thread rivisti dopo)."""
        path = self.folder / STATE
        if not path.is_file():
            return None, {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            data = None
        known, reviewed = (data.get(k) if isinstance(data, dict) else None
                           for k in ("threads", "reviewed"))
        return (known if isinstance(known, dict) else {}), (reviewed if isinstance(reviewed, dict) else {})

    def changed(self) -> list[str]:
        """Thread nuovi o cambiati dall'ultimo riepilogo in regola e non ancora rivisti; nessuno se
        e il primo."""
        known, reviewed = self.old()
        return [] if known is None else [t for t, value in self.state().items()
                                         if value not in (known.get(t), reviewed.get(t))]


def _stop(text: str) -> str:
    return text if text.endswith((".", "!", "?")) else text + "."


def _few(ids: list[str]) -> str:
    more = f" e altri {len(ids) - MAX_NAMED_IDS} ({len(ids)} in tutto)" if len(ids) > MAX_NAMED_IDS else ""
    return ", ".join(ids[:MAX_NAMED_IDS]) + more


def _silent(silent: list[str]) -> list[Detail]:
    return [Detail("THREAD_WITHOUT_POINTS", "warning", f"{len(silent)} thread mostrati senza punti ne "
                   "sintesi: rileggerli, o escluderli con il motivo. " + clip(", ".join(silent), 600),
                   SUMMARY)] if silent else []


def _general(points: dict[str, dict]) -> list[dict]:
    """Punti aperti in ordine di scadenza, senza scadenza in fondo."""
    return sorted((p for p in points.values() if p["status"] == "open"),
                  key=lambda p: (p["due"] or date.max, p["id"]))


def _render(data: _Data, points: dict[str, dict], notes: dict[str, list[dict]], name: str
            ) -> tuple[list[str], set[str], list[str]]:
    """(righe del riepilogo, thread esclusi, thread mostrati senza punti ne sintesi). Un thread con
    punti si mostra sempre."""
    busy = {p["thread"] for p in points.values()}
    excluded: set[str] = set()
    lines = []
    for note in notes["excluded"] + notes["only"]:
        others = note["kind"] == "only"
        out = (set(data.threads) - note["ids"] if others else note["ids"]) - busy - excluded
        excluded |= out
        if out:
            lines.append(f"Thread esclusi ({len(out)}): " + (
                "tutti gli altri" if others else ", ".join(sorted(out))) + f" ({note['text']})")
    themes = notes["themes"][0]["text"] if notes["themes"] else TODO
    out = [f"# Riepilogo: {safe_text(name)}", "", "## Panoramica", *data.overview(), f"Temi: {themes}",
           *lines, "", "## Punti aperti",
           *([data.line(p, general=True) for p in _general(points)] or ["Nessuno."]), ""]
    mine: dict[tuple, list] = {}
    for point in points.values():
        mine.setdefault((point["thread"], point["status"]), []).append(point)
    said: dict[tuple, list] = {}
    for kind in ("synthesis", "action"):
        for note in notes[kind]:
            said.setdefault((note["thread"], kind), []).append(note["text"])
    for tid in sorted(set(data.threads) - excluded, key=lambda t: int(t[2:])):
        title = " ".join(nfc(data.threads[tid]["subject"]).split()) or "(senza oggetto)"
        opened = mine.get((tid, "open"), [])
        actions = [data.action(p) for p in opened if p["owner"]] \
            + [f"- Nota: {x}" for x in said.get((tid, "action"), [])]
        out += [f"## {tid} — {title}", data.heading(tid),
                *(f"Sintesi: {x}" for x in said.get((tid, "synthesis"), [])), ""]
        for section, rows, empty in (
                ("Punti chiave", map(data.line, mine.get((tid, "key"), [])), "Nessuno."),
                ("Punti aperti", map(data.line, opened), "Nessuno."),
                ("Punti chiusi", map(data.line, mine.get((tid, "closed"), [])), "Nessuno."),
                ("Azioni", actions, "Nessuna."),
                ("Allegati citati", data.attachments(tid), "Nessuno.")):
            out += [f"### {section}", *(list(rows) or [empty]), ""]
    silent = [tid for tid in data.threads
              if tid not in excluded and tid not in busy and (tid, "synthesis") not in said]
    silent.sort(key=lambda t: int(t[2:]))
    warnings = data.notices(excluded, silent) + [f"- Nota: {n['text']}" for n in notes["warning"]]
    return [*out, "## Avvisi", *(warnings or ["Nessuno."])], excluded, silent


def _placed(lines: list[str]) -> list[tuple[str, str]]:
    """Righe non vuote con la sezione in cui stanno."""
    out, top, inner = [], "", ""
    for line in lines:
        line = line.rstrip()
        if not line:
            continue
        if line.startswith("## "):
            top, inner = line[3:].split(" — ")[0], ""
        elif line.startswith("### "):
            inner = " / " + line[4:]
        out.append((top + inner, line))
    return out


def _code(section: str, line: str) -> str:
    """Codice per una riga del riepilogo che manca o e in piu."""
    if line.startswith("#"):
        return "THREAD_SECTION_MISSING"
    if section == "Avvisi":
        return "WARNING_NOT_DECLARED"
    return "POINT_MISMATCH" if line.startswith("- **PT-") else "SUMMARY_DATA_MISMATCH"


def _compare(right: list[str], text: str, details: CappedDetails) -> None:
    """Un errore per ogni riga che manca o e in piu rispetto a quelle ricavate dai dati."""
    expected, actual = _placed(right), _placed(text.split("\n"))
    missing, extra = Counter(expected), Counter(actual)
    for some, other, what in ((missing - extra, missing, "manca"), (extra - missing, extra, "e di troppo")):
        for (section, line), _ in some.items():
            details.add(Detail(_code(section, line), "error", f"{what}: {clip(line, 600)}",
                               f"{SUMMARY} ({clip(section) or 'inizio'})"))
    if missing == extra and expected != actual:
        details.add(Detail("SUMMARY_DATA_MISMATCH", "error", "Righe in un altro ordine", SUMMARY))


def _load(root: Path, arg: str, label: str) -> tuple[Path, _Data, dict, dict, CappedDetails]:
    """(cartella, dati, punti, note, problemi) dell'archivio in cui sta `arg`."""
    folder = locate(Path(root), arg, label).parent
    for item in (MESSAGES, INDEX):
        inputs.resolve(folder, item, kind="file", label=item, missing_code="INPUT_NOT_FOUND")
    raw = inputs.read_text(folder, POINTS, label=POINTS, missing_code="INPUT_NOT_FOUND")[1]
    said = inputs.read_text(folder, NOTE, label=NOTE, missing_code="INPUT_NOT_FOUND")[1] \
        if os.path.lexists(folder / NOTE) else ""
    data, details = _Data(folder), CappedDetails()

    def error(code: str, message: str, where: str) -> None:
        details.add(Detail(code, "error", message, where))

    return folder, data, data.points(raw, error), data.notes(said, error), details


def _save_state(folder: Path, known: dict | None, reviewed: dict) -> None:
    write_private(folder / STATE, json.dumps(
        {"schema_version": 1, "threads": known, "reviewed": reviewed}, indent=1) + "\n")


def draft(root: Path, arg: str, reviewed: str | None = None) -> tuple[str, dict, list[Detail]]:
    """Scrive `riepilogo.md`. `reviewed`: thread nuovi o cambiati che sono stati riletti."""
    folder, data, points, notes, details = _load(root, arg, "archivio")
    extra = {"points": len(points), "threads": len(data.threads), "excluded": 0, "changed": []}
    if details.error_total:
        return "fail", extra, details.result()
    seen, problem = data._listed(reviewed) if reviewed is not None else (set(), None)
    if problem:
        raise AvtError("ARGS_INVALID", f"--reviewed: {problem}")
    right, excluded, silent = _render(data, points, notes, folder.name)
    with archive_lock(folder / MESSAGES):
        write_private(folder / SUMMARY, "\n".join(right) + "\n")
        known, before = data.old()
        if seen and known is not None:
            now = data.state()
            _save_state(folder, known, {**before, **{t: now[t] for t in seen}})
    changed = data.changed()
    if changed:
        details.add(Detail("THREAD_CHANGED", "warning", f"{len(changed)} thread nuovi o cambiati "
                           "dall'ultimo riepilogo in regola, anche tra gli esclusi: rileggerli, poi "
                           "--reviewed. " + clip(", ".join(changed), 600), SUMMARY))
    if data.incomplete:
        details.add(READ_INCOMPLETE)
    for detail in _silent(silent):
        details.add(detail)
    return "pass", {**extra, "excluded": len(excluded), "changed": changed[:200]}, details.result()


def check(root: Path, arg: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, dettagli) del riepilogo `arg`, che sta nella cartella dell'archivio. Se e in
    regola ricorda i messaggi di ogni thread, per pretendere poi la rilettura di quelli cambiati."""
    folder, data, points, notes, details = _load(root, arg, "riepilogo")

    def error(code: str, message: str, where: str) -> None:
        details.add(Detail(code, "error", message, where))

    excluded: set[str] = set()
    silent: list[str] = []
    if not details.error_total:
        text = inputs.read_text(folder, Path(arg).name, label="riepilogo",
                                missing_code="INPUT_NOT_FOUND")[1]
        right, excluded, silent = _render(data, points, notes, folder.name)
        _compare(right, nfc(text), details)
    if not notes["themes"]:
        error("SUMMARY_DATA_MISMATCH", "mancano i temi: scrivere una nota `themes`", NOTE)
    for ids, what in ((data.orphans, "non sono in nessun thread"),
                      (data.ghosts, "sono in un thread ma non nell'archivio")):
        if ids:
            error("MESSAGES_NOT_THREADED", f"{len(ids)} messaggi {what}: rilanciare mail-thread.py e "
                  f"mail-clean.py ({clip(', '.join(ids))})", MESSAGES)
    if data.incomplete:
        error(READ_INCOMPLETE.code, READ_INCOMPLETE.message, INDEX)
    changed = data.changed()
    if changed:
        error("THREAD_NOT_REVIEWED", f"{len(changed)} thread nuovi o cambiati da rileggere, poi "
              "mail-summary-draft.py --reviewed: " + clip(", ".join(changed), 600), STATE)
    problems = details.error_total
    today = clock.now().date()
    for pid, point in points.items():
        if point["status"] == "open" and point["due"] and point["due"] < today:
            details.add(Detail("OVERDUE_OPEN_POINT", "warning",
                               f"{pid} e scaduto il {point['due']:%d/%m/%Y}", SUMMARY))
    for detail in _silent(silent):
        details.add(detail)
    if len(excluded) == len(data.threads):
        details.add(Detail("NO_THREAD_SHOWN", "warning", "Il riepilogo esclude tutti i thread", SUMMARY))
    if not problems:
        _save_state(folder, data.state(), {})
    return ("fail" if problems else "pass"), {
        "points": len(points), "threads": len(data.threads), "excluded": len(excluded),
        "changed": changed[:200], "problems": problems}, details.result()
