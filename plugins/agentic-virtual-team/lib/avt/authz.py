"""Matrice ruoli × risorse dei requisiti confrontata con i test (05 §5.4).

La matrice e una tabella del documento dei requisiti sotto un titolo `### Matrice ruoli × risorse`:
una riga per risorsa, una colonna per ruolo. Cio che non e dichiarato vale `negato` e si segnala. Un
test dichiara che cosa prova con `authz: <ruolo> | <risorsa> | consentito|negato` nel titolo, nella
docstring o in un commento del suo corpo o subito sopra. Contano solo i test che girano
(`livetests`). Non si eseguono: che siano verdi lo dice la suite."""

import re
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from avt import inputs, livetests, requirements, testsrc
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.requirements import Document
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.trace import _REF, EXCLUDED_DIRS
from avt.walk import bounded_walk

MAX_PAIRS = 20_000
MAX_WALK_ENTRIES = 10_000
MAX_TOTAL_BYTES = 50 * 1024 * 1024
MAX_ROWS = 500  # coppie elencate in uscita
_MAX_MARKERS = 9_999  # un ID provvisorio ha quattro cifre

ALLOW, DENY, OWN = "consentito", "negato", "solo propri"
_CELLS = {
    **dict.fromkeys(("sì", "si", "s", "consentito", "consentita", "permesso", "allow", "yes", "x",
                     "✓", "✔", "✅"), ALLOW),
    **dict.fromkeys(("no", "n", "negato", "negata", "vietato", "deny", "✗", "✘", "❌"), DENY),
    **dict.fromkeys(("propri", "proprie", "solo propri", "solo proprie", "own"), OWN)}
_BLANK = {"", "-", "–", "—"}

_FENCE = re.compile(r"\s*(`{3,}|~{3,})(.*)")
_HEADING = re.compile(r"(#{1,6})\s+(.*)")
_CELL_SEP = re.compile(r"(?<!\\)\|")
_RULE = re.compile(r":?-+:?")
_MARKER = re.compile(r"\bauthz:([^|\n]{1,200})\|([^|\n]{1,200})\|[ \t]{0,20}([^\W\d_]{1,20})", re.I)
_ACTORS = re.compile(r"[,;/]|\s+e\s+|\s+o\s+")


@dataclass
class _Pair:
    role: str
    resource: str
    expected: str
    line: int


def _key(text: str) -> str:
    return " ".join(text.replace("\\|", "|").strip(" *_`\t").casefold().split())


def _shown(text: str) -> str:
    return clip(" ".join(text.replace("\\|", "|").strip(" *_`\t").split()), 80)


def _cells(line: str) -> list[str]:
    cells = _CELL_SEP.split(line.strip())
    if not cells[0].strip():
        cells = cells[1:]
    return cells[:-1] if len(cells) > 1 and not cells[-1].strip() else cells


# ---------------------------------------------------------------- matrice

_Rows = list[tuple[int, str]]


def _sections(doc: Document) -> list[tuple[int, list[_Rows]]]:
    """(riga del titolo, blocchi di righe consecutive) di ogni sezione `Matrice ruoli ...`,
    sottotitoli compresi."""
    out: list[tuple[int, list[_Rows]]] = []
    fence = ""
    level = 0  # del titolo `Matrice ruoli`; 0 fuori dalla sezione
    joined = False
    for number, line in enumerate(doc.lines, 1):
        mark = _FENCE.match(line)
        if fence:
            if mark and mark[1].startswith(fence) and not mark[2].strip():
                fence = ""
            joined = False
            continue
        heading = _HEADING.match(line)
        if mark or heading or not line.strip():
            fence = mark[1] if mark else ""
            joined = False
            if heading and (not level or len(heading[1]) <= level):
                words = requirements.norm(heading[2]).split()
                level = len(heading[1]) if words[:1] == ["matrice"] and "ruoli" in words else 0
                if level:
                    out.append((number, []))
        elif level:
            if not joined:
                out[-1][1].append([])
            out[-1][1][-1].append((number, line))
            joined = True
    return out


def _is_rule(line: str) -> bool:
    return "-" in line and all(_RULE.fullmatch(c.strip()) for c in _cells(line))


def _tables(blocks: list[_Rows]) -> tuple[list[_Rows], int | None]:
    """(tabelle, prima riga con `|` che non sta in una tabella). La tabella comincia dalla riga
    sopra i trattini e prende tutto il resto del blocco, anche le righe senza `|` ai lati."""
    tables, loose = [], None
    for block in blocks:
        rule = next((i for i, (_, line) in enumerate(block) if i and _is_rule(line)
                     and _CELL_SEP.search(block[i - 1][1])), len(block) + 1)
        if rule <= len(block):
            tables.append(block[rule - 1:])
        if loose is None:
            loose = next((n for n, line in block[:rule - 1] if _CELL_SEP.search(line)), None)
    return tables, loose


def _matrix(doc: Document, details: CappedDetails) -> dict[tuple[str, str], _Pair]:
    pairs: dict[tuple[str, str], _Pair] = {}

    def invalid(message: str, line: int) -> None:
        details.add(Detail("AUTHZ_MATRIX_INVALID", "error", message, f"{clip(doc.where)}:{line}"))

    for start, blocks in _sections(doc):
        tables, loose = _tables(blocks)
        if loose is not None:
            invalid("Riga con `|` fuori da una tabella: manca l'intestazione con la riga di "
                    "trattini", loose)
        elif not tables:
            invalid("La sezione non ha una tabella con intestazione e riga di trattini", start)
        for rows in tables:
            _table(doc, rows, pairs, invalid, details)
    return pairs


def _table(doc: Document, rows: _Rows, pairs: dict[tuple[str, str], _Pair], invalid,
           details: CappedDetails) -> None:
    header = _cells(rows[0][1])
    roles = header[1:]
    keys = [_key(r) for r in roles]
    if len(rows) < 3:
        return invalid("Tabella senza risorse", rows[0][0])
    if _key(header[0]) in ("ruolo", "ruoli", "attore", "attori"):
        return invalid("La prima colonna deve elencare le risorse, non i ruoli", rows[0][0])
    if not roles or "" in keys or len(set(keys)) != len(keys):
        return invalid("L'intestazione deve avere una colonna per ruolo, con nomi diversi",
                       rows[0][0])
    if len(pairs) + len(roles) * (len(rows) - 2) > MAX_PAIRS:
        raise AvtError("INPUT_TOO_LARGE", f"Matrice oltre {MAX_PAIRS} coppie ruolo × risorsa",
                       status="fail")
    for number, line in rows[2:]:
        cells = _cells(line)
        if not _key(cells[0]) or len(cells) > len(roles) + 1:
            invalid("Riga senza risorsa o con più celle dei ruoli", number)
            continue
        for index, role in enumerate(roles):
            raw = _key(cells[index + 1]) if index + 1 < len(cells) else ""
            pair = _Pair(_shown(role), _shown(cells[0]), _CELLS.get(raw, DENY), number)
            key = (keys[index], _key(cells[0]))
            if key in pairs:
                invalid(f"{pair.role} × {pair.resource} è dichiarata due volte", number)
                continue
            pairs[key] = pair
            if raw not in _CELLS:
                blank = raw in _BLANK
                details.add(Detail(
                    "AUTHZ_UNDECLARED", "warning" if blank else "error",
                    f"{pair.role} × {pair.resource}: permesso "
                    f"{'non dichiarato' if blank else 'non riconosciuto'}: vale negato",
                    f"{clip(doc.where)}:{number}"))
    return None


def _undeclared_actors(doc: Document, roles: set[str], details: CappedDetails) -> None:
    seen: set[str] = set()
    for req in doc.requirements:
        if not req.active:
            continue
        for actor in _ACTORS.split(req.field("Attori")):
            key = _key(actor)
            if key and key not in roles and key not in seen:
                seen.add(key)
                details.add(Detail("AUTHZ_UNDECLARED", "warning",
                                   f"{_shown(actor)}: attore senza una colonna nella matrice: ogni "
                                   "accesso vale negato", f"{clip(doc.where)}:{req.line}"))


# ---------------------------------------------------------------- test

def _read_tests(root: Path, base: Path, details: CappedDetails
                ) -> tuple[dict[tuple[str, str, str], str], int, int]:
    """({(ruolo, risorsa, esito): `file:riga` del primo test}, test con una dichiarazione che non girano,
    file di test non leggibili).

    Per attribuire una dichiarazione al suo test si riusa `testsrc`, che collega ai test gli ID dei
    requisiti: ogni dichiarazione diventa un ID provvisorio, dopo aver tolto quelli veri."""
    before = details.total
    found, truncated = bounded_walk(
        root, base, accept=lambda n: PurePosixPath(n).suffix.lower() in testsrc.SUFFIXES,
        max_entries=MAX_WALK_ENTRIES, skipped=details,
        skip_dir=lambda n: n in EXCLUDED_DIRS or n == "__pycache__")
    if truncated or sum(info.st_size for _, info in found) > MAX_TOTAL_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"--tests: oltre {MAX_WALK_ENTRIES} voci o "
                       f"{MAX_TOTAL_BYTES} byte: indica una cartella più precisa", status="fail")
    claims: dict[tuple[str, str, str], str] = {}
    skipped, unread = 0, details.total - before  # ogni voce saltata dalla visita non e letta
    for path, _ in found:
        rel = rel_posix(root, path)
        try:
            _, text = inputs.read_text(root, rel, label="file di test",
                                       missing_code="INPUT_NOT_FOUND")
        except AvtError as exc:
            details.add(Detail("FILE_SKIPPED", "warning", f"File non letto: {exc.message}",
                               clip(rel)))
            unread += 1
            continue
        marks: list[tuple[str, str, str]] = []
        lines: list[int] = []
        prepared = _REF.sub("ID", text)  # non cambia le righe
        breaks = [m.start() for m in re.finditer("\n", prepared)]

        def replace(match: re.Match) -> str:
            outcome = _CELLS.get(match[3].casefold())
            role, resource = _key(match[1]), _key(match[2])
            if outcome not in (ALLOW, DENY) or not role or not resource:
                details.add(Detail("AUTHZ_MARKER_INVALID", "warning", "Dichiarazione non "
                                   "riconosciuta: serve `authz: <ruolo> | <risorsa> | consentito` "
                                   "oppure `negato`", clip(
                                       f"{rel}:{bisect_right(breaks, match.start()) + 1}")))
                return match[0]
            marks.append((role, resource, outcome))
            lines.append(bisect_right(breaks, match.start()) + 1)
            if len(marks) > _MAX_MARKERS:
                raise AvtError("INPUT_TOO_LARGE", f"Oltre {_MAX_MARKERS} dichiarazioni in "
                                                  f"{clip(rel)}", status="fail")
            return f"REQ-{len(marks):04d}"

        prepared = _MARKER.sub(replace, prepared)
        if not marks:
            continue
        tests, off = livetests.read(prepared, rel)
        if tests is None:
            details.add(Detail("FILE_SKIPPED", "warning", "File Python con errori di sintassi: i "
                                                          "suoi test non contano", clip(rel)))
            unread += 1
            continue
        skipped += off
        owned = {ref for test in tests for ref in test.ids}
        if len(owned) < len(marks):
            owned |= {ref for test in testsrc.read(prepared, rel) or [] for ref in test.ids}
        for index, line in enumerate(lines, 1):
            if f"REQ-{index:04d}" not in owned:
                details.add(Detail("AUTHZ_MARKER_INVALID", "warning", "Dichiarazione che non "
                                   "appartiene a nessun test riconosciuto: il test manca, è "
                                   "commentato o ha una forma che lo script non legge",
                                   clip(f"{rel}:{line}")))
        for test in tests:
            for ref in test.ids:
                claims.setdefault(marks[int(ref[4:]) - 1], clip(f"{rel}:{test.line}"))
    return claims, skipped, unread


# ---------------------------------------------------------------- confronto

def check(root: Path, requirements_arg: str, tests_arg: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi). `consentito` chiede un test di accesso riuscito, `negato` uno di
    accesso negato, `solo propri` entrambi."""
    doc = requirements.load(root, requirements_arg)
    root, base = inputs.resolve(root, tests_arg, kind="dir", label="--tests",
                                missing_code="PATH_NOT_FOUND")
    details = CappedDetails()
    if not _sections(doc):
        return "not_run", {"pairs": 0, "covered": 0, "skipped_tests": 0, "matrix": []}, [Detail(
            "AUTHZ_MATRIX_MISSING", "warning", "Il documento non ha una tabella sotto il titolo "
            "`### Matrice ruoli × risorse`: nessun permesso è dichiarato", clip(doc.where))]
    pairs = _matrix(doc, details)
    if pairs:
        _undeclared_actors(doc, {role for role, _ in pairs}, details)
    claims, skipped, unread = _read_tests(root, base, details)
    covered, matrix = 0, []
    for (role, resource), pair in pairs.items():
        name = f"{pair.role} × {pair.resource}"
        where = f"{clip(doc.where)}:{pair.line}"
        wanted = (ALLOW, DENY) if pair.expected == OWN else (pair.expected,)
        missing = [o for o in wanted if (role, resource, o) not in claims]
        for outcome in missing:
            details.add(Detail("ROLE_RESOURCE_UNTESTED", "error",
                               f"{name}: nessun test dichiara l'esito {outcome}", where))
        covered += not missing
        if len(matrix) < MAX_ROWS:
            matrix.append({"role": pair.role, "resource": pair.resource,
                           "expected": pair.expected, "tested": not missing})
    for (role, resource, outcome), where in claims.items():
        known = pairs.get((role, resource))
        name = f"{clip(role, 80)} × {clip(resource, 80)}"
        if known is None and outcome == DENY:
            details.add(Detail("AUTHZ_UNDECLARED", "warning", f"{name}: un test la prova ma la "
                               "matrice non la dichiara: vale negato", where))
        elif outcome != (known.expected if known else DENY) and (
                known is None or known.expected != OWN):
            details.add(Detail("AUTHZ_CONFLICT", "error", f"{name}: il test si aspetta {outcome}, "
                               f"la matrice dice {known.expected if known else DENY}"
                               f"{'' if known else ' (coppia non dichiarata)'}", where))
    extra = {"pairs": len(pairs), "covered": covered, "skipped_tests": skipped, "matrix": matrix}
    # un file di test non letto puo contraddire la matrice: niente `pass`
    status = "fail" if details.error_total else "not_run" if unread else "pass"
    return status, extra, details.result()
