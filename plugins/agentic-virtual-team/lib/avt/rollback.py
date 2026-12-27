"""Piano di rollback (piano 2D, P5): documento Markdown a formato fisso, letto con `mdtable`."""

import html
import re
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path

from avt import clock, inputs, mdtable, releases
from avt.errors import AvtError
from avt.mdtable import Document, Row, Section, is_empty
from avt.result import Detail
from avt.text import clip

RELEASE, STEPS = "Rilascio", "Passi del rollback"
DRILL, MIGRATIONS = "Prova in staging", "Migrazioni dati"
SECTIONS = {
    RELEASE: Section(("Voce", "Valore")),
    STEPS: Section(("Passo", "Comando", "Verifica")),
    DRILL: Section(("Data", "Versione", "Esito"), required=False),
    MIGRATIONS: Section(("Migrazione", "Reversibile", "Approvazione")),
}
_FIELDS = ("Versione", "Versione precedente")
NO_VERSION = "nessuna"  # «Versione precedente» del primo rilascio in assoluto
_ZERO = re.compile(r"v?0(\.0)*", re.IGNORECASE)
_REVERSIBLE = re.compile(r"reversib")  # reversibile, irreversibile, irreversible
_OUTCOMES = ("riuscita", "fallita")
_CODE = re.compile(r"`([^`]+)`")
_PIPE = re.compile(r"(?<!\\)\|")
_SECTION_END = re.compile(r"#{1,2}[ \t]")
_TAG = re.compile(r"<[^<>]*>")
_PROGRAM = re.compile(r"[\w./~$%\\:-]*[A-Za-z][\w./~$%\\:-]*", re.ASCII)
# parole che occupano il posto di un comando
_NOT_COMMANDS = {"todo", "tbd", "fixme", "xxx", "nessun", "nessuno", "nessuna", "niente", "da", "comando", "vedi"}


def migration_line(name: str, version: str) -> str:
    """La riga dell'`action` che approva una migrazione irreversibile, distinta dal sì al rilascio."""
    return f"irreversible migration: {name} ({version})"


def _blank(value: str) -> bool:
    """Cella senza testo visibile: vuota, un segnaposto, o solo entità, marcatori e caratteri invisibili."""
    text = "".join(c for c in html.unescape(_TAG.sub("", value)) if c.isprintable())
    return is_empty(text) or not any(c.isalnum() for c in text)


def _is_command(cell: str) -> bool:
    """La cella, com'è scritta nel file, è un comando tra apici inversi. Se fa ciò che promette lo dice
    solo la prova in staging."""
    match = _CODE.fullmatch(cell.strip())
    text = match[1].strip() if match else ""
    if not text or not text.isprintable() or is_empty(text):
        return False
    first = text.split()[0]
    return bool(_PROGRAM.fullmatch(first)) and first.rstrip(":").casefold() not in _NOT_COMMANDS


def _steps(doc: Document, lines: list[str]) -> None:
    column = SECTIONS[STEPS].columns.index("Comando") + 1
    for row in doc.rows.get(STEPS, []):
        line = lines[row.line - 1]
        raw = _PIPE.split(line)  # `mdtable` toglie gli apici: qui servono
        # un commento può contenere `|`: le colonne del testo grezzo non sarebbero quelle lette
        if ("<!--" in line or "-->" in line or len(raw) <= column or not _is_command(raw[column])
                or _blank(row["Passo"]) or _blank(row["Verifica"])):
            doc.error("ROLLBACK_PLAN_INCOMPLETE", row.line, "ogni passo vuole un comando tra apici inversi, "
                      "copiabile, e una verifica, senza commenti HTML")


def _only_table(doc: Document, lines: list[str]) -> None:
    """In «Migrazioni dati» sta solo la tabella: una migrazione scritta altrove, anche in un commento,
    non la leggerebbe nessuno. Perciò fuori di lì nessuna riga parla di reversibile o irreversibile."""
    first, inside = doc.present.get(MIGRATIONS), False
    for number, raw in enumerate(lines, start=1):
        if number == first:
            inside = True
            continue
        inside = inside and not _SECTION_END.match(raw)
        line = raw.strip()
        if inside and line and (not line.startswith("|") or "<!--" in line):
            doc.bad(number, f"«{MIGRATIONS}»: solo la tabella, senza testo, commenti, sottotitoli o blocchi")
        elif not inside and _REVERSIBLE.search(html.unescape(line).casefold()):
            doc.bad(number, f"se una migrazione è reversibile o irreversibile si scrive solo in «{MIGRATIONS}»: "
                            "togli la parola da questa riga")


def _versions(doc: Document) -> dict[str, str]:
    found: dict[str, str] = {}
    for row in doc.rows[RELEASE]:
        name = row["Voce"]
        if name not in _FIELDS or name in found:
            doc.bad(row.line, f"«{RELEASE}»: voce ripetuta o non prevista: {clip(name)}")
            continue
        if name == _FIELDS[1] and row["Valore"].casefold() == NO_VERSION:
            found[name] = NO_VERSION
            continue
        try:
            found[name] = releases.check_version(row["Valore"])
            if found[name].casefold() == NO_VERSION or name == _FIELDS[1] and _ZERO.fullmatch(found[name]):
                raise AvtError("ARGS_INVALID", f"{found[name]} non è una versione: per il primo rilascio in "
                                               f"assoluto scrivi «{_FIELDS[1]}: {NO_VERSION}»")
        except AvtError as exc:
            doc.bad(row.line, f"{name}: {exc.message}")
            found[name] = ""
    for name in _FIELDS:
        if name not in found:
            doc.bad(doc.present[RELEASE], f"«{RELEASE}»: manca la voce «{name}»")
    if found.get(_FIELDS[0]) and found[_FIELDS[0]] == found.get(_FIELDS[1]):
        doc.bad(doc.present[RELEASE], "la versione precedente è uguale a quella del rilascio")
    return found


def _first_release(root: Path, doc: Document, version: str) -> None:
    """«nessuna» vale solo se il registro non ha un'altra versione in produzione."""
    other = next((r for r in releases.production_releases(root) or [] if r["result"] == "ok"
                  or r["result"] is None and r["version"] != version), None)
    if other:
        doc.error("ROLLBACK_PLAN_INCOMPLETE", doc.present[RELEASE], f"«{_FIELDS[1]}: {NO_VERSION}» vale solo per "
                  f"il primo rilascio in assoluto: il registro ha {clip(other['version'])} in "
                  f"{clip(other['env'])}")


def _moment(text: str) -> tuple[date, datetime | None]:
    """`AAAA-MM-GG` oppure `AAAA-MM-GG HH:MM`."""
    if len(text) > 10:
        moment = datetime.strptime(text, "%Y-%m-%d %H:%M")
        return moment.date(), moment
    return date.fromisoformat(text), None


def _local(moment: datetime) -> datetime:
    return moment.replace(tzinfo=None, second=0, microsecond=0)


def _in_staging(root: Path, version: str, items: list[dict], day: date, moment: datetime | None) -> str | None:
    """Perché la prova non è di questi artefatti: la stessa versione può essere stata ricostruita. Senza
    `items` valgono gli ultimi arrivati in staging; se il registro non conosce la versione tace, e a
    fermare il rilascio è il cancello."""
    known = [(_local(at), found) for at, found in releases.starts(root, releases.STAGING, version)]
    if not known:
        return None
    wanted = releases.digests(items) if items else known[-1][1]
    if all(found != wanted for _, found in known):
        return f"in staging {version} è stata rilasciata solo con altri artefatti"
    if moment:
        there = [found for at, found in known if at <= moment][-1:]
    else:
        there = ([found for at, found in known if at.date() < day][-1:]
                 + [found for at, found in known if at.date() == day])
    if there and all(found == wanted for found in there):
        return None
    if wanted in there:
        return f"il {day} in staging c'erano artefatti diversi della {version}: scrivi anche l'ora (AAAA-MM-GG HH:MM)"
    since = next(at for at, found in known if found == wanted)
    return f"la prova è del {moment or day}, ma questi artefatti della {version} sono in staging dal {since}"


def _drill(root: Path, doc: Document, version: str, items: list[dict]) -> None:
    """L'ultima prova di questa versione deve essere riuscita, e fatta quando in staging c'erano proprio
    questi artefatti."""
    now, last = _local(clock.now()), None
    today = now.date()
    for row in doc.rows.get(DRILL, []):
        try:
            day, moment = _moment(row["Data"])
        except ValueError:
            doc.bad(row.line, f"«{DRILL}»: data non valida (AAAA-MM-GG, o AAAA-MM-GG HH:MM): {clip(row['Data'])}")
            continue
        if row["Esito"].casefold() not in _OUTCOMES:
            doc.bad(row.line, f"«{DRILL}»: esito non previsto ({' o '.join(_OUTCOMES)})")
        elif day > today or moment and moment > now:
            doc.bad(row.line, f"«{DRILL}»: data futura")
        elif row["Versione"] == version and (last is None or day >= last[0]):
            last = day, row, moment
    if last is None:
        doc.error("ROLLBACK_NOT_TESTED_IN_STAGING", doc.present.get(DRILL, 1),
                  f"nessuna prova del rollback in staging per la versione {version}")
    elif last[1]["Esito"].casefold() != _OUTCOMES[0]:
        doc.error("ROLLBACK_NOT_TESTED_IN_STAGING", last[1].line,
                  f"l'ultima prova in staging della versione {version} è fallita")
    else:
        why = _in_staging(root, version, items, last[0], last[2])
        if why:
            doc.error("ROLLBACK_NOT_TESTED_IN_STAGING", last[1].line, why)


def _migration(root: Path, doc: Document, row: Row, version: str, single: bool,
               needs: list[dict]) -> None:
    """Un errore nel documento, o in `needs` il sì che la migrazione irreversibile ha richiesto."""
    name, reversible = row["Migrazione"], row["Reversibile"].casefold()
    if is_empty(name):
        if name.casefold() != "nessuna" or not single:
            doc.bad(row.line, f"«{MIGRATIONS}»: scrivi il nome, oppure la sola riga «nessuna»")
        return
    if reversible in ("sì", "si"):
        return
    if reversible != "no":
        doc.bad(row.line, f"«{MIGRATIONS}»: Reversibile deve essere sì o no")
        return
    try:
        backup = releases.read_outcome(root, releases.RESTORE)
    except AvtError as exc:
        doc.error(exc.code, row.line, exc.message)
        backup = None
    if (backup is None or backup["version"] != version or backup["status"] != "pass"
            or backup["tool"] != releases.TOOLS[releases.RESTORE]):
        doc.error("BACKUP_NOT_VERIFIED", row.line, f"{clip(name)} è irreversibile: serve la prova di "
                  f"ripristino del backup (`{releases.RESTORE}`) riuscita per la versione {version}")
    line = migration_line(name, version)
    try:
        if is_empty(row["Approvazione"]):
            raise AvtError("APPROVAL_NOT_FOUND", "nessuna approvazione indicata", status="fail")
        releases.require_migration_yes(root, row["Approvazione"], line)
        needs.append({"approval": row["Approvazione"], "line": line})
    except AvtError as exc:
        if exc.status != "fail":
            raise
        doc.error("MIGRATION_APPROVAL_MISSING", row.line, f"{clip(name)} è irreversibile: serve "
                  f"un'`action` a parte con la riga `{clip(line)}` ({exc.code}: {exc.message})")


def check(root: Path, plan: str, artifacts: Sequence[str] = ()) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, extra). Con `artifacts` registra l'esito `rollback` per la versione del piano,
    anche quando il piano non si legge: altrimenti resterebbe valido l'esito vecchio."""
    root = Path(root)
    items = releases.identify(root, list(artifacts)) if artifacts else []
    status, version, needs = "error", None, []
    try:
        status, details, version = _check(root, plan, items, needs)
        return status, details, {"version": version}
    except AvtError as exc:
        status = exc.status
        raise
    finally:
        releases.write_outcomes(root, "rollback", version or releases.UNKNOWN_VERSION, items, status,
                                needs)


def _check(root: Path, plan: str, items: list[dict], needs: list[dict]) -> tuple[str, list[Detail], str | None]:
    _, text = inputs.read_text(root, plan, label="--plan", missing_code="ROLLBACK_PLAN_MISSING")
    doc = mdtable.parse(text, plan, SECTIONS)
    lines, version = text.split("\n"), ""
    if doc.rows.get(RELEASE):
        found = _versions(doc)
        version = found.get(_FIELDS[0], "")
        if version and found.get(_FIELDS[1]) == NO_VERSION:
            _first_release(root, doc, version)
    _steps(doc, lines)
    _only_table(doc, lines)
    if version:
        _drill(root, doc, version, items)
        migrations = doc.rows.get(MIGRATIONS, [])
        for row in migrations:
            _migration(root, doc, row, version, len(migrations) == 1, needs)
    details = doc.details.result()
    return "fail" if doc.details.error_total else "pass", details, version or None
