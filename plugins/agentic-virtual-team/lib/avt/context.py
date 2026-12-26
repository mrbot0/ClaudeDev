"""Pacchetto di contesto (CTX): costruzione, fette per agente e delta (decisioni F10 e F11)."""
import re
from pathlib import Path

from avt import (agents, approvals, clock, config, flows, ledger, repoindex, scheduler, sources,
                 waves)
from avt.entries import find_entry, read_entry, validate_entry, write_entry
from avt.errors import AvtError
from avt.ids import next_id
from avt.links import is_link
from avt.locking import file_lock
from avt.paths import area_path
from avt.result import Detail

DRAFT_SECTIONS = ("Sintesi del progetto", "Vincoli", "Glossario", "Domande aperte",
                  "Contraddizioni")
PACK_SECTIONS = ("Sintesi del progetto", "Vincoli", "Glossario", "Decisioni approvate",
                 "Contratti", "Indice del codice", "Domande aperte", "Contraddizioni")
# Ordine di inserimento nella fetta (F11): i primi due sono obbligatori.
SLICE_ORDER = ("Contratti", "Decisioni approvate", "Vincoli", "Indice del codice", "Glossario",
               "Sintesi del progetto", "Domande aperte", "Contraddizioni")
SLICE_REQUIRED = SLICE_ORDER[:2]
AUTHOR = "ContextKnowledge"

_FENCE = re.compile(r"^(`{3,}|~{3,})")
# `\d` di proposito (T8): una decisione con cifre non ASCII risulta inesistente, non ignorata
_DECISION_REF = re.compile(r"\b(?:DEC|RUL|ADR)-\d{4,}\b")
_TASK_ID = re.compile(r"(W\d{2,})-T\d{2,}", re.ASCII)
_BUILT_FROM_KEYS = ("sources", "decisions", "adr", "contracts")
_CONTROL = re.compile("[" + "".join(map(chr, [*range(0x20), *range(0x7f, 0xa0), 0x2028, 0x2029])) + "]+")
MAX_CONTRACT_BYTES = 1024 * 1024


def estimate_tokens(text: str) -> int:
    """Stima dei token: caratteri / 4, per eccesso."""
    return -(-len(text) // 4)


def _split_sections(body: str) -> tuple[list[tuple[str, list[str]]], bool]:
    """(titolo, righe) di ogni sezione `## ` in ordine, e se un blocco recintato resta aperto."""
    found: list[tuple[str, list[str]]] = []
    current: list[str] | None = None
    fence: str | None = None
    for line in body.splitlines():
        m = _FENCE.match(line)
        if fence is None:
            if m:
                fence = m.group(1)
        elif m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence) \
                and not line.strip(fence[0]):
            fence = None
        if fence is None and not m and line.startswith("## "):
            current = []
            found.append((line[3:].strip(), current))
            continue
        if current is not None:
            current.append(line)
    return found, fence is not None


def parse_sections(body: str) -> dict[str, str]:
    """Titolo → testo delle sezioni `## ` del corpo; i titoli dentro i blocchi recintati non contano."""
    merged: dict[str, list[str]] = {}
    for name, lines in _split_sections(body)[0]:
        merged.setdefault(name, []).extend(lines)
    return {name: "\n".join(lines).strip("\n").strip() for name, lines in merged.items()}


def _oneline(value) -> str:
    """Testo su una riga sola: a capo e caratteri di controllo diventano spazi."""
    return " ".join(_CONTROL.sub(" ", str(value if value is not None else "")).split())


def _fence_for(text: str) -> str:
    longest = max((len(r) for r in re.findall(r"`+", text)), default=0)
    return "`" * max(3, longest + 1)


def scan_packs(root: Path) -> tuple[list[tuple[Path, dict, str]], list[Detail]]:
    """Pacchetti `CTX-*.md` leggibili con `version` intera, e avvisi per quelli illeggibili."""
    folder = area_path(root, "pacchetti")
    found, warnings = [], []
    if folder.is_dir():
        for path in sorted(folder.glob("CTX-*.md")):
            try:
                meta, body = read_entry(path)
            except AvtError as exc:
                warnings.append(Detail(exc.code, "warning", exc.message, str(path)))
                continue
            version = meta.get("version")
            if isinstance(version, int) and not isinstance(version, bool):
                found.append((path, meta, body))
    return found, warnings


def latest_pack(root: Path) -> tuple[Path, dict, str] | None:
    """Il pacchetto con la `version` più alta (stessa regola per fette e `memory.py read-slice`)."""
    packs, _ = scan_packs(root)
    return max(packs, key=lambda p: p[1]["version"]) if packs else None


def load_pack(root: Path, version: int) -> tuple[Path, dict, str]:
    packs, _ = scan_packs(root)
    for pack in packs:
        if pack[1]["version"] == version:
            return pack
    raise AvtError("PACK_NOT_FOUND", f"Nessun pacchetto di contesto alla versione {version}",
                   status="fail")


def _fail(code: str, message: str, where: str | None = None) -> Detail:
    return Detail(code, "error", message, where)


def _decisions_section(root: Path) -> tuple[str, list[str]]:
    """Righe delle `DEC` e `RUL` attive, e i loro ID."""
    folder = area_path(root, "decisioni")
    lines, found = [], []
    if folder.is_dir():
        for path in sorted(list(folder.glob("DEC-*.md")) + list(folder.glob("RUL-*.md"))):
            try:
                meta, _ = read_entry(path)
            except AvtError:
                continue
            if meta.get("status") != "active":
                continue
            what = meta.get("decision") if meta.get("type") == "decision" else meta.get("ruling")
            lines.append(f"- {path.stem} — {_oneline(meta.get('subject'))}: {_oneline(what)}")
            found.append(path.stem)
    return "\n".join(lines), found


def _adr_ids(root: Path) -> list[str]:
    folder = area_path(root, "adr")
    out = []
    if folder.is_dir():
        for path in sorted(folder.glob("ADR-*.md")):
            try:
                meta, _ = read_entry(path)
            except AvtError:
                continue
            if meta.get("status") == "active":
                out.append(path.stem)
    return out


def _contracts_section(root: Path) -> tuple[str, list[str], list[Detail]]:
    folder = area_path(root, "contratti")
    blocks, names, warnings = [], [], []
    if folder.is_dir():
        base = folder.resolve()
        for path in sorted(folder.iterdir()):
            if is_link(path) or not path.is_file() or not path.resolve().is_relative_to(base):
                continue
            label = _oneline(path.name)
            names.append(f"contratti/{label}")
            if path.stat().st_size > MAX_CONTRACT_BYTES:
                blocks.append(f"### {label}\n\n(file oltre 1 MB: solo elencato, non incluso)")
                warnings.append(Detail("CONTRACT_TOO_LARGE", "warning",
                                       "Contratto oltre 1 MB: solo elencato", f"contratti/{label}"))
                continue
            text = path.read_bytes().decode("utf-8", errors="replace").strip("\n")
            fence = _fence_for(text)
            blocks.append(f"### {label}\n\n{fence}\n{text}\n{fence}")
    return "\n\n".join(blocks), names, warnings


def _index_section(root: Path) -> tuple[str, str | None, list[Detail]]:
    index = repoindex.load(root)
    if index is None:
        return ("Indice del codice non costruito.", None,
                [Detail("INDEX_MISSING", "warning", "Indice del codice assente: sezione vuota")])
    folders: dict[str, list[int]] = {}
    for name, entry in index["files"].items():
        top = _oneline(name.split("/", 1)[0]) + "/" if "/" in name else "(radice)"
        count = folders.setdefault(top, [0, 0])
        count[0] += 1
        count[1] += len(entry.get("symbols") or [])
    lines = [f"- {top}: {files} file, {symbols} simboli"
             for top, (files, symbols) in sorted(folders.items())]
    return "\n".join(lines) or "Nessun file indicizzato.", index.get("commit"), []


def _check_draft(root: Path, meta: dict, body: str) -> tuple[dict[str, str], list[str], list[Detail]]:
    sections = parse_sections(body)
    problems = []
    if _split_sections(body)[1]:
        problems.append(_fail("DRAFT_INVALID", "Bozza con un blocco recintato non chiuso"))
    problems += [_fail("SECTION_MISSING", f"Sezione mancante nella bozza: {name}", name)
                for name in DRAFT_SECTIONS if name not in sections]
    cited: list[str] = []
    for src_id, anchor in sources.parse_citations(body):
        if src_id == sources.UNRECOGNIZED:
            problems.append(_fail("SOURCE_MISSING", f"Citazione non riconosciuta: [S:{anchor}]"))
            continue
        if src_id in cited:
            continue
        cited.append(src_id)
        found = sources.read_source(root, src_id)
        if found is None:
            problems.append(_fail("SOURCE_MISSING", f"Fonte citata inesistente: {src_id}", src_id))
        elif found[0].get("status") != "active":
            problems.append(_fail("SOURCE_MISSING",
                                  f"Fonte citata non attiva ({found[0].get('status')}): {src_id}",
                                  src_id))
    for ref in sorted(set(_DECISION_REF.findall(body))):
        path = find_entry(root, ref)
        status = read_entry(path)[0].get("status") if path else None
        if status != "active":
            problems.append(_fail("DECISION_NOT_ACTIVE",
                                  f"{ref} citata nella bozza ma non attiva ({status or 'inesistente'})",
                                  ref))
    affected = meta.get("affected_agents", [])
    if not isinstance(affected, list) or not all(isinstance(a, str) for a in affected):
        problems.append(_fail("DRAFT_INVALID", "affected_agents deve essere una lista di agenti"))
    if not isinstance(meta.get("delta_summary", ""), str):
        problems.append(_fail("DRAFT_INVALID", "delta_summary deve essere un testo"))
    return sections, sorted(cited), problems


def build_pack(root: Path, version: int) -> tuple[str, list[Detail]]:
    """Assembla `CTX-nnnn.md` dalla bozza `bozza-v<N>.md` (F10); restituisce (ID, avvisi)."""
    root = Path(root)
    folder = area_path(root, "pacchetti", create=True)
    with file_lock(folder / ".build"):
        packs, _ = scan_packs(root)
        highest = max((p[1]["version"] for p in packs), default=0)
        if version != highest + 1:
            raise AvtError("VERSION_INVALID",
                           f"La versione deve essere {highest + 1} (la più alta esistente è "
                           f"{highest}), non {version}", status="fail")
        draft = folder / f"bozza-v{version}.md"
        if not draft.is_file():
            raise AvtError("DRAFT_MISSING", f"Bozza assente: contesto/pacchetti/{draft.name}",
                           status="fail")
        meta, body = read_entry(draft)
        sections, cited, problems = _check_draft(root, meta, body)
        if problems:
            raise CheckFailed(problems)
        decisions_text, decisions = _decisions_section(root)
        contracts_text, contracts, contract_warnings = _contracts_section(root)
        index_text, commit, warnings = _index_section(root)
        warnings = contract_warnings + warnings
        sections = dict(sections, **{
            "Decisioni approvate": decisions_text or "Nessuna decisione attiva.",
            "Contratti": contracts_text or "Nessun contratto.",
            "Indice del codice": index_text})
        previous = next((p[1]["id"] for p in packs if p[1]["version"] == version - 1), None)
        pack_id = next_id("CTX", root)
        front = {
            "schema_version": 1, "id": pack_id, "type": "context", "level": "project",
            "author": AUTHOR, "created": clock.iso(clock.now()), "status": "active",
            "version": version, "previous": previous,
            "built_from": {"sources": cited, "decisions": decisions, "adr": _adr_ids(root),
                           "contracts": contracts, "repo_index_commit": commit},
            "delta_summary": meta.get("delta_summary", ""),
            "affected_agents": list(meta.get("affected_agents", [])),
        }
        invalid = validate_entry(front, root)
        if invalid:
            raise CheckFailed(invalid)
        text = "".join(f"## {name}\n\n{sections[name]}\n\n" for name in PACK_SECTIONS)
        found, open_fence = _split_sections(text)
        if open_fence or tuple(n for n, _ in found) != PACK_SECTIONS:
            raise CheckFailed([_fail("PACK_INVALID", "Il pacchetto assemblato non ha esattamente "
                                     "le otto sezioni attese: nulla scritto")])
        write_entry(folder / f"{pack_id}.md", front, text.rstrip("\n") + "\n")
    return pack_id, warnings


class CheckFailed(AvtError):
    """Controlli non superati: porta tutti i rilievi."""

    def __init__(self, details: list[Detail]):
        first = details[0]
        super().__init__(first.code, first.message, status="fail")
        self.details = details


def slice_cap(root: Path, max_tokens: int | None) -> int:
    """Tetto di token: l'argomento, altrimenti `context.slice_max_tokens.default` del profilo."""
    if max_tokens is not None:
        if max_tokens < 1:
            raise AvtError("MAX_TOKENS_INVALID", "--max-tokens deve essere almeno 1",
                           status="fail")
        return max_tokens
    params = config.load_parameters(root, scheduler.profile(root))
    return int(params["context.slice_max_tokens.default"])


def _task_files(root: Path, task: str | None) -> list[str]:
    """File del task di wave; un lavoro di wave (`Wnn-<nome>`) o una fase non ne ha di propri."""
    if not task:
        return []
    m = _TASK_ID.fullmatch(task)
    if not m:
        if ledger.is_task_id(task) or task in approvals.PHASES or task in flows.phase_ids(root):
            return []
        raise AvtError("ARGS_INVALID", f"--task deve essere un task di wave (Wnn-Tnn), un lavoro "
                       f"di wave (Wnn-<nome>) o l'ID di una fase: {task!r}")
    wave = waves.parse_wave(waves.find_wave(root, m.group(1)))
    if task not in wave.tasks:
        raise AvtError("TASK_NOT_FOUND", f"Il task {task} non è nella wave {m.group(1)}",
                       status="fail")
    return wave.tasks[task].files


def _near_code(root: Path, task: str | None) -> str:
    files = _task_files(root, task)
    index = repoindex.load(root) if files else None
    if not files or index is None:
        return ""
    lines = []
    for name in repoindex.neighbours(index, files):
        symbols = (index["files"].get(name) or {}).get("symbols") or []
        lines.append(f"- {name}" + (f": {', '.join(symbols)}" if symbols else ""))
    return f"### Codice vicino a {task}\n\n" + "\n".join(lines)


def make_slice(root: Path, agent: str, task: str | None, max_tokens: int | None) -> dict:
    """Fetta di contesto per un agente (F11); non scrive nulla."""
    agents.require_agent(agent)
    pack = latest_pack(root)
    if pack is None:
        raise AvtError("CONTEXT_MISSING", "Nessun pacchetto di contesto disponibile",
                       status="not_run")
    cap = slice_cap(root, max_tokens)
    sections = parse_sections(pack[2])
    near = _near_code(root, task)
    blocks = []
    for name in SLICE_ORDER:
        text = sections.get(name, "")
        if name == "Indice del codice" and near:
            text = f"{text}\n\n{near}".strip()
        if text:
            blocks.append((name, f"## {name}\n\n{text}"))
    kept: list[str] = []
    included: list[str] = []
    omitted: list[str] = []
    for position, (name, block) in enumerate(blocks):
        candidate = "\n\n".join(kept + [block])
        if estimate_tokens(candidate) <= cap:
            kept.append(block)
            included.append(name)
        elif name in SLICE_REQUIRED:
            raise AvtError("SLICE_TOO_LARGE",
                           f"Contratti e decisioni superano il tetto di {cap} token: dividere "
                           "il task", status="fail")
        else:
            omitted = [n for n, _ in blocks[position:]]
            break
    text = "\n\n".join(kept)  # lo stesso testo la cui stima ha ammesso i blocchi
    return {"context_version": pack[1]["version"], "tokens": estimate_tokens(text),
            "included": included, "omitted": omitted, "slice": text}


def _flat_built_from(meta: dict) -> set[str]:
    built = meta.get("built_from") or {}
    out: set[str] = set()
    for key in _BUILT_FROM_KEYS:
        values = built.get(key) or []
        if isinstance(values, list):
            out.update(str(v) for v in values)
    return out


def delta(root: Path, old: int, new: int) -> dict:
    """Differenze tra due versioni del pacchetto (F11)."""
    _, old_meta, old_body = load_pack(root, old)
    _, new_meta, new_body = load_pack(root, new)
    old_items, new_items = _flat_built_from(old_meta), _flat_built_from(new_meta)
    added, removed = sorted(new_items - old_items), sorted(old_items - new_items)
    old_sections, new_sections = parse_sections(old_body), parse_sections(new_body)
    changed = [name for name in PACK_SECTIONS
               if old_sections.get(name) != new_sections.get(name)]
    affected = [a for a in (new_meta.get("affected_agents") or []) if isinstance(a, str)]
    for ref in added:
        if not _DECISION_REF.fullmatch(ref):
            continue
        path = find_entry(root, ref)
        try:
            listed = read_entry(path)[0].get("agents") if path else None
        except AvtError:
            continue
        affected += [a for a in (listed or []) if isinstance(a, str)]
    return {"added": added, "removed": removed, "changed_sections": changed,
            "affected_agents": list(dict.fromkeys(affected))}
