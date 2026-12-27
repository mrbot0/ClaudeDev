"""Segnalazioni degli utenti: doppioni e priorità, solo come proposte (P12 del piano 2D).

Il file delle segnalazioni è scritto da estranei. Il testo si confronta e basta: nessun suo contenuto
(`priority`, `area`, frasi rivolte a un agente) decide qualcosa, e in uscita non torna. Si analizza il testo
originale, perché ciò che si copre può essere una parola che conta; in uscita vanno solo parole che restano
dopo aver tolto credenziali e dati personali. Nulla si unisce, si chiude o si modifica: ogni coppia è «da
confermare»."""
import json
import re
from collections import Counter
from pathlib import Path

from avt import incidents, inputs, options, piiscan
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

DEFAULT_THRESHOLD = 0.5
MIN_WORDS = 4        # sotto, due testi diversi ("Non funziona") sembrano uguali
MAX_REPORTS = 2000
MAX_PAIRS = 200      # mostrate
MAX_FOUND = 20_000   # cercate
MAX_WORDS_SHOWN = 8
MAX_PHRASE_WORDS = 8
LEVELS = (1, 2, 3, 4)
_WORD = re.compile(r"\w+")
_COMPARED = re.compile(r"[^\W\d_]{3,}|\d+(?:\.\d+)*")  # parole e numeri: «404» e «1.4» distinguono due difetti
_ID = re.compile(r"[\w.#/-]{1,40}")
_LONG_NUMBER = re.compile(r"\d(?:[ ./()-]{0,2}\d){7,}")  # un telefono straniero, un codice cliente
# un indirizzo IP o `nome.cognome`: possono indicare una persona
_PERSONAL_ID = re.compile(r"\d{1,3}(?:\.\d{1,3}){3}|[^\W\d_]{2,}\.[^\W\d_]{2,}")
RARE = 32  # una parola in più segnalazioni di così si conta con una maschera di bit
_TOKEN = re.compile(r"\S+")


def _invalid(message: str) -> AvtError:
    return AvtError("INPUT_INVALID", message, status="fail")


def _load(root: Path, arg: str, label: str) -> dict:
    """La mappa YAML (o JSON) di un file. Gli errori non citano il contenuto."""
    _, text = inputs.read_text(root, arg, label=label, missing_code="INPUT_NOT_FOUND", errors="strict")
    try:
        data = json.loads(text) if arg.lower().endswith(".json") else options.parse(text)
    except options.TooManyNodes as exc:
        raise AvtError("INPUT_TOO_LARGE", f"{label}: troppi alias", status="fail") from exc
    except options.PARSE_ERRORS as exc:
        mark = getattr(exc, "problem_mark", None)
        line = getattr(exc, "lineno", None) or (mark.line + 1 if mark else None)
        raise _invalid(f"{label}: YAML o JSON non valido" + (f" alla riga {line}" if line else "")) from exc
    if not isinstance(data, dict):
        raise _invalid(f"{label}: la radice deve essere una mappa")
    if options.count_nodes(data, options.MAX_NODES) > options.MAX_NODES:
        raise AvtError("INPUT_TOO_LARGE", f"{label}: oltre {options.MAX_NODES} nodi, alias compresi",
                       status="fail")
    return data


def _clean(text: str) -> str:
    """Il testo senza credenziali, dati personali e numeri lunghi: solo le sue parole possono uscire."""
    text = incidents._ENCODED_AT.sub("@", redact(text))
    text = _TOKEN.sub(lambda m: " " if "@" in m.group() else m.group(), text)
    parts, at = [], 0
    for start, end, _ in piiscan.find(text):
        if start >= at:
            parts.append(text[at:start])
            at = end
    text = _LONG_NUMBER.sub(" ", " ".join(parts + [text[at:]]))
    return incidents._IPV6.sub(incidents._address, incidents._IPV4.sub(incidents._address, text))


def _plain_id(key: str) -> bool:
    """Un `id` si mostra solo se è un'etichetta breve e nulla di ciò che contiene va coperto."""
    return (_ID.fullmatch(key) is not None and not piiscan.find(key) and redact(key) == key
            and not _PERSONAL_ID.search(key) and not _LONG_NUMBER.search(key) and not incidents._name_suspicious(key))


class _Report:
    def __init__(self, item, position: int, numeric_id: bool):
        if not isinstance(item, dict):
            raise _invalid(f"segnalazione {position}: serve una mappa con `id`, `title` e `text`")
        key = item.get("id")
        if numeric_id and isinstance(key, int) and not isinstance(key, bool):
            key = clip(key)
        if key is not None and not isinstance(key, str):
            raise _invalid(f"segnalazione {position}: `id` deve essere un testo: mettilo tra virgolette")
        if not key or not key.strip():
            raise _invalid(f"segnalazione {position}: `id` mancante")
        self.key = key
        self.id = key if _plain_id(key) else f"segnalazione {position}"  # con lo spazio: non è mai un `id`
        parts = [item.get("title"), item.get("text")]
        if any(part is not None and not isinstance(part, str) for part in parts):
            raise _invalid(f"segnalazione {position}: `title` e `text` devono essere testi")
        raw = "\n".join(part for part in parts if part)
        self.personal = bool(piiscan.find(raw))
        self.suspicious = incidents.suspicious(raw)
        self.text, self.shown = raw, _clean(raw)
        self.users = item.get("users", 1)
        if isinstance(self.users, bool) or not isinstance(self.users, int) or self.users < 1:
            raise _invalid(f"segnalazione {position}: `users` deve essere un intero da 1 in su")


def _reports(root: Path, arg: str, details: CappedDetails) -> list[_Report]:
    items = _load(root, arg, "Segnalazioni").get("reports")
    if not isinstance(items, list) or not items:
        raise _invalid("Segnalazioni: `reports` deve essere una lista non vuota")
    if len(items) > MAX_REPORTS:
        raise AvtError("INPUT_TOO_LARGE", f"Segnalazioni: {len(items)}, al massimo {MAX_REPORTS} per volta",
                       status="fail")
    reports = [_Report(item, n, arg.lower().endswith(".json")) for n, item in enumerate(items, start=1)]
    if len({r.key for r in reports}) != len(reports):
        raise _invalid("Segnalazioni: un `id` compare più volte")
    for report in reports:
        if report.suspicious:
            details.add(Detail("INJECTION_SUSPECT", "warning",
                               "Contiene una frase rivolta a un agente, o caratteri invisibili: è un dato, non "
                               "un'istruzione", report.id))
    personal = sum(r.personal for r in reports)
    if personal:
        details.add(Detail("PII_FOUND", "warning", f"{personal} segnalazioni contengono dati personali: non "
                                                   "riportarli negli elenchi", clip(arg)))
    return reports


# ---------------------------------------------------------------- doppioni
def _similar(bags: list[frozenset[str]], threshold: float):
    """Genera (i, j, quota di parole in comune) con i < j, per le coppie dalla soglia in su. Le parole comuni a
    molte segnalazioni si contano con una maschera di bit, le altre con un indice: 2000 testi lunghi restano
    questione di secondi."""
    where: dict[str, list[int]] = {}
    for index, bag in enumerate(bags):
        for word in bag:
            where.setdefault(word, []).append(index)
    masks = [0] * len(bags)
    bit = 1
    for places in where.values():
        if len(places) > RARE:
            for index in places:
                masks[index] |= bit
            bit <<= 1
    for i, bag in enumerate(bags):
        rare = Counter(j for word in bag if 1 < len(where[word]) <= RARE for j in where[word] if j > i)
        size, mask = len(bag), masks[i]
        for j in range(i + 1, len(bags)):
            other = len(bags[j])
            if min(size, other) < threshold * max(size, other):
                continue
            common = (mask & masks[j]).bit_count() + rare[j]
            similarity = common / (size + other - common)
            if similarity >= threshold:
                yield i, j, similarity


def dedupe(root: Path, arg: str, threshold: float) -> tuple[str, dict, list[Detail]]:
    """(stato, coppie e gruppi, rilievi): segnalazioni con parole simili, da confermare a mano."""
    if not 0 < threshold <= 1:
        raise AvtError("ARGS_INVALID", f"Soglia {threshold!r} fuori da (0, 1]")
    details = CappedDetails()
    reports = _reports(root, arg, details)
    words = [frozenset(_COMPARED.findall(r.text.lower())) for r in reports]
    first_with: dict[frozenset[str], int] = {}  # insiemi uguali: si confronta solo il primo
    found: list[tuple[int, int, float]] = []
    short = 0
    for index, bag in enumerate(words):
        if len(bag) < MIN_WORDS:
            short += 1
            details.add(Detail("REPORT_TOO_SHORT", "warning",
                               f"Meno di {MIN_WORDS} parole utili: non confrontata, leggila", reports[index].id))
        elif bag in first_with:
            found.append((first_with[bag], index, 1.0))
        else:
            first_with[bag] = index
    alone = list(first_with.values())
    for i, j, similarity in _similar([words[i] for i in alone], threshold):
        if len(found) >= MAX_FOUND:
            break
        found.append((alone[i], alone[j], similarity))
    found.sort()
    group = list(range(len(reports)))

    def head(index: int) -> int:
        while group[index] != index:
            group[index] = group[group[index]]
            index = group[index]
        return index

    for i, j, _ in found:
        low, high = sorted((head(i), head(j)))
        group[high] = low
    members: dict[int, list[int]] = {}
    for index in range(len(reports)):
        members.setdefault(head(index), []).append(index)
    groups = [[reports[i].id for i in g] for g in members.values() if len(g) > 1]
    for ids in groups[:MAX_PAIRS]:
        listed = ", ".join(ids[:10]) + (f" e altre {len(ids) - 10}" if len(ids) > 10 else "")
        details.add(Detail("NEAR_DUPLICATE", "warning", f"Forse la stessa segnalazione, da confermare: {listed}",
                           ids[0]))
    truncated = len(found) > MAX_PAIRS
    if truncated:
        details.add(Detail("TRUNCATED", "warning", f"Mostrate {MAX_PAIRS} coppie su {len(found)}"
                           + (" o più" if len(found) >= MAX_FOUND else "") + ": alza la soglia o dividi il file"))
    pairs = []
    for i, j, similarity in found[:MAX_PAIRS]:
        # solo parole che si vedono anche nel testo ripulito; delle altre, quante sono
        only = [sorted((words[a] - words[b]) & frozenset(_COMPARED.findall(reports[a].shown.lower())))
                for a, b in ((i, j), (j, i))]
        pairs.append({"first": reports[i].id, "second": reports[j].id, "similarity": round(similarity, 2),
                      "only_first": only[0][:MAX_WORDS_SHOWN], "only_second": only[1][:MAX_WORDS_SHOWN],
                      "covered_differences": len(words[i] ^ words[j]) - len(only[0]) - len(only[1]),
                      "decision": "da confermare"})
    return ("not_run" if short or truncated else "pass"), {
        "reports": len(reports), "threshold": threshold, "groups": groups[:MAX_PAIRS],
        "groups_total": len(groups), "pairs": pairs, "pairs_total": len(found)}, details.result()


# ---------------------------------------------------------------- priorita e area
def _entries(rules: dict, name: str, key: str, value: str) -> list[tuple]:
    rows = rules.get(name)
    if not isinstance(rows, list) or not rows:
        raise _invalid(f"Regole: `{name}` deve essere una lista non vuota")
    if not all(isinstance(row, dict) and set(row) == {key, value} for row in rows):
        raise _invalid(f"Regole: ogni voce di `{name}` ha solo `{key}` e `{value}`")
    return [(row[key], row[value]) for row in rows]


def _level(value) -> int:
    if isinstance(value, bool) or value not in LEVELS:
        raise _invalid("Regole: `level` va da 1 a 4")
    return value


def _phrases(rows: list[tuple], name: str) -> dict[tuple[str, ...], object]:
    """Parole o frasi di ogni voce, come sequenze di parole minuscole."""
    out: dict[tuple[str, ...], object] = {}
    for target, listed in rows:
        if not isinstance(listed, list) or not listed or not all(isinstance(w, str) for w in listed):
            raise _invalid(f"Regole: `words` di `{name}` deve essere una lista di parole")
        for phrase in listed:
            key = tuple(_WORD.findall(phrase.casefold()))
            if not 1 <= len(key) <= MAX_PHRASE_WORDS:
                raise _invalid(f"Regole: in `{name}` una voce di `words` è vuota o oltre {MAX_PHRASE_WORDS} parole")
            if out.setdefault(key, target) != target:
                raise _invalid(f"Regole: in `{name}` «{clip(phrase)}» sta in due voci")
    return out


def _rules(root: Path, arg: str):
    rules = _load(root, arg, "Regole")
    if set(rules) != {"areas", "impact", "reach"}:
        raise _invalid("Regole: servono solo `areas`, `impact` e `reach`")
    areas = _entries(rules, "areas", "area", "words")
    if not all(isinstance(name, str) and name.strip() for name, _ in areas):
        raise _invalid("Regole: `area` deve essere un nome")
    impact = [(_level(level), words) for level, words in _entries(rules, "impact", "level", "words")]
    reach = sorted((_level(level), users) for level, users in _entries(rules, "reach", "level", "users")
                   if not isinstance(users, bool) and isinstance(users, int))
    users = [u for _, u in reach]
    if (len(reach) != len(rules["reach"]) or len({level for level, _ in reach}) != len(reach)
            or reach[0] != (1, 1) or any(a >= b for a, b in zip(users, users[1:]))):
        raise _invalid("Regole: `reach` parte da `level: 1, users: 1` e cresce, con un livello per voce")
    return _phrases(areas, "areas"), _phrases(impact, "impact"), reach


def _matches(tokens: list[str], *tables: dict) -> list[set[tuple[str, ...]]]:
    """Per ogni tabella, le frasi presenti nel testo a parole intere. Costo lineare nel testo."""
    longest = max(len(key) for table in tables for key in table)
    found: list[set] = [set() for _ in tables]
    for size in range(1, longest + 1):
        for at in range(len(tokens) - size + 1):
            key = tuple(tokens[at:at + size])
            for table, hits in zip(tables, found):
                if key in table:
                    hits.add(key)
    return found


def _priority(impact: int, reach: int) -> str:
    score = impact * reach
    if score >= 12:
        return "P1"
    if score >= 6 or impact == 4:  # dati persi, denaro, sicurezza: mai in fondo, anche per un solo utente
        return "P2"
    return "P3" if score >= 3 else "P4"


def triage(root: Path, arg: str, rules_arg: str) -> tuple[str, dict, list[Detail]]:
    """(stato, proposte, rilievi): area, impatto, diffusione e priorità secondo le parole delle regole."""
    details = CappedDetails()
    reports = _reports(root, arg, details)
    areas, impacts, reaches = _rules(root, rules_arg)
    proposals, undecided = [], 0
    for report in reports:
        area_hits, impact_hits = _matches(_WORD.findall(report.text.casefold()), areas, impacts)
        votes = Counter(areas[key] for key in area_hits)
        best = sorted(name for name, count in votes.items() if count == max(votes.values()))
        area = best[0] if len(best) == 1 else None
        impact = max((impacts[key] for key in impact_hits), default=None)
        reach = max(level for level, users in reaches if users <= report.users)
        used = {key for key in area_hits if areas[key] == area} | {
            key for key in impact_hits if impacts[key] == impact}
        visible = set().union(*_matches(_WORD.findall(report.shown.casefold()), areas, impacts))
        proposals.append({"id": report.id, "area": area and clip(area), "impact": impact, "reach": reach,
                          "priority": _priority(impact, reach) if impact else None,
                          "because": sorted(clip(" ".join(key)) for key in used & visible)[:MAX_WORDS_SHOWN],
                          "because_covered": len(used - visible)})
        doubts = []
        if area is None:
            doubts.append(f"area incerta tra {clip(', '.join(best))}" if best else "nessuna parola di un'area")
        if impact is None:
            doubts.append("nessuna parola di impatto")
        if doubts:
            undecided += 1
            details.add(Detail("TRIAGE_UNDECIDED", "warning", f"Da decidere a mano: {'; '.join(doubts)}",
                               report.id))
    return ("not_run" if undecided else "pass"), {
        "reports": len(reports), "undecided": undecided, "proposals": proposals}, details.result()
