"""Memoria usata da un firmware, letta dalla mappa di GNU ld (piano 2F, S11).

Formato: `lang_map` e `print_output_section_statement` in `ld/ldlang.c` di binutils 2.46. La mappa non
dice quali sezioni si caricano, quindi:

- una sezione a indirizzo 0, senza «load address» e preceduta da un'altra, non sta in memoria: è lì che ld
  mette debug e attributi. Se però non è di un tipo noto può essere un'area `(NOLOAD)` vera, anche quando
  nessuna regione comprende lo 0 (manca in `MEMORY`): l'esito è `SECTION_NOT_PLACED`;
- una sezione con un «load address» occupa anche la memoria di programma, se contiene dati iniziali: ld lo
  scrive anche accanto a `.bss`, allo stack e alle aree `(NOLOAD)`, che là non occupano nulla. Se i suoi
  pezzi non sono di un tipo noto i byte si contano, ma sono dubbi: da soli non fanno un superamento;
- l'uso di una regione arriva alla fine dell'ultima sezione, vuoti compresi;
- due regioni con la stessa origine e la stessa lunghezza sono una sola, con due nomi.

Una regione mancante, una sezione fuori posto o una mappa incompleta non sono mai un esito positivo. Non si
vede se due regioni con indirizzi diversi sono la stessa memoria fisica."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import NamedTuple

from avt import inputs
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_MAP_BYTES = 64 * 1024 * 1024  # le mappe di ESP-IDF e Zephyr superano i 5 MiB degli altri ingressi
MAX_LINE = 64 * 1024
MAX_SECTIONS = 10_000
MAX_REGIONS = 200
_UNBOUNDED = 0xFFFFFFFF
_LARGEST = 5
_HEX = re.compile(r"0x[0-9a-fA-F]{1,16}")
_ASSIGN = re.compile(r"([^=\s]{1,200})=(0x[0-9a-fA-F]{1,16}|[0-9]{1,15})([KkMm%]?)")
_UNITS = {"": 1, "k": 1024, "m": 1024 * 1024}
_ZEROED = (".bss", ".sbss", ".tbss", ".noinit")  # pezzi che il compilatore crea senza dati iniziali
_FILLED = (".data", ".sdata", ".tdata", ".text", ".rodata")  # e quelli che ne hanno
_EMPTY, _UNSURE, _DATA = 0, 1, 2  # che cosa si sa del contenuto di una sezione
# tipi che ld non carica; la nota è di avr-gcc, in ogni programma AVR (tabella di objdump nel manuale di avr-libc)
# `.xt.*` e `.xtensa.info` sono di Xtensa (ESP32), `.GCC.command.line` di -frecord-gcc-switches
_UNLOADED = re.compile(r"\.debug(_\w+)?|\.comment|\.stab(str|\.\w+)?|\.note\.gnu\.avr\.deviceinfo|\.xt\..+|"
                       r"\.xtensa\.info|\.GCC\.command\.line")
_NOT_RUN = {"MAP_INCOMPLETE", "SECTION_NOT_PLACED", "REGION_UNBOUNDED", "BUDGET_UNCERTAIN"}


@dataclass
class _Section:
    name: str
    start: int
    size: int
    load: int | None
    content: int = _EMPTY


class _Span(NamedTuple):
    start: int
    end: int
    section: str
    sure: bool  # falso: forse questi byte non si caricano


@dataclass
class _Region:
    name: str
    origin: int
    length: int
    attributes: str = ""  # facoltativi nello script del linker
    aliases: list[str] = field(default_factory=list)
    spans: list[_Span] = field(default_factory=list)
    copied: bool = False  # contiene una sezione con un «load address» altrove

    def holds(self, address: int) -> bool:
        return self.origin <= address < self.origin + self.length

    def is_ram(self) -> bool:
        return "w" in self.attributes if self.attributes else self.copied


@dataclass
class _Map:
    regions: list[_Region] = field(default_factory=list)
    sections: list[_Section] = field(default_factory=list)
    problem: str | None = None  # perché la lettura non è completa


def _show(name: str) -> str:
    return clip(redact(name[:1000]), 80)


def _is_hex(tokens: list[str], *at: int) -> bool:
    return all(i < len(tokens) and _HEX.fullmatch(tokens[i]) for i in at)


def _section(name: str, tokens: list[str]) -> _Section | None:
    """`0xINDIRIZZO 0xDIMENSIONE [load address 0xINDIRIZZO]`; None se la riga ha un'altra forma."""
    if not _is_hex(tokens, 0, 1):
        return None
    load = None
    if len(tokens) != 2:
        if len(tokens) != 5 or tokens[2:4] != ["load", "address"] or not _is_hex(tokens, 4):
            return None
        load = int(tokens[4], 16)
    return _Section(name, int(tokens[0], 16), int(tokens[1], 16), load)


def _is_a(name: str, kinds: tuple[str, ...]) -> bool:
    return any(name == kind or name.startswith(kind + ".") for kind in kinds)


def _content(name: str) -> int:
    if name in ("*fill*", "COMMON") or _is_a(name, _ZEROED):
        return _EMPTY
    return _DATA if _is_a(name, _FILLED) else _UNSURE


def _lines(path: Path):
    """Righe della mappa; solleva `ValueError` col motivo se una non si può leggere."""
    done = 0
    with open(path, "rb") as handle:
        while raw := handle.readline(MAX_LINE):
            done += len(raw)
            if done > MAX_MAP_BYTES:
                raise AvtError("INPUT_TOO_LARGE", f"--map supera {MAX_MAP_BYTES} byte: non viene letta", status="fail")
            if not raw.endswith(b"\n"):
                raise ValueError(f"riga oltre {MAX_LINE} byte" if len(raw) == MAX_LINE else "l'ultima riga è tagliata")
            yield raw.decode("utf-8", "replace").rstrip("\r\n")


def _parse(path: Path) -> _Map | None:
    """La mappa letta, None se non è di GNU ld in inglese."""
    found, lines, body = _Map(), _lines(path), False
    try:
        if not any(line == "Memory Configuration" for line in lines):
            return None
        for line in lines:
            if line == "Linker script and memory map":
                body = True
                break
            tokens = line.split()
            if not tokens or tokens[:3] == ["Name", "Origin", "Length"]:
                continue
            if not _is_hex(tokens, 1, 2) or len(found.regions) > MAX_REGIONS:
                found.problem = found.problem or f"riga delle regioni non riconosciuta: {_show(line)}"
            elif tokens[0] != "*default*":
                _add_region(found, tokens)
        if not body:
            return None
        found.problem = _read_body(lines, found.sections) or found.problem
    except ValueError as exc:
        if not body:
            return None
        found.problem = str(exc)
    names = [name for r in found.regions for name in (r.name, *r.aliases)]
    if len(set(names)) != len(names):
        found.problem = "due regioni con lo stesso nome"
    return found


def _add_region(found: _Map, tokens: list[str]) -> None:
    """Una regione, o un secondo nome di una già letta."""
    origin, length = int(tokens[1], 16), int(tokens[2], 16)
    attributes = tokens[3] if len(tokens) > 3 and not tokens[3].startswith("!") else ""
    twin = next((r for r in found.regions if (r.origin, r.length) == (origin, length)), None)
    if twin is None:
        found.regions.append(_Region(tokens[0], origin, length, attributes))
    elif len(twin.aliases) < MAX_REGIONS:
        twin.aliases.append(tokens[0])
        twin.attributes += attributes
    else:
        found.problem = "troppi nomi per la stessa regione"


def _read_body(lines, sections: list[_Section]) -> str | None:
    """Riempie `sections`; restituisce che cosa manca. Un nome lungo sta su una riga da solo, e
    indirizzo e dimensione sulla riga dopo."""
    current: _Section | None = None
    waiting: tuple[bool, str] | None = None  # (è una sezione, nome) in attesa della seconda riga
    ended = False
    problem = None
    for line in lines:
        before, waiting = waiting, None
        if line == "Cross Reference Table":
            break
        tokens = line.split(None, 5)
        if not tokens:
            continue
        if not line[0].isspace():
            current = None
            if line.startswith("OUTPUT("):  # ld la scrive dopo tutte le sezioni dello script
                ended = True
            elif len(tokens) == 1:
                waiting = (True, tokens[0])
            elif tokens[1].startswith("0x"):
                current = _section(tokens[0], tokens[1:])
                problem = problem or (None if current else f"riga di sezione non riconosciuta: {_show(line)}")
        elif before and before[0]:
            if _is_hex(tokens, 0) and len(tokens) > 1 and tokens[1].startswith("0x"):
                current = _section(before[1], tokens)
                problem = problem or (None if current else f"riga di sezione non riconosciuta: {_show(before[1])}")
        elif current is not None:
            if not line[1].isspace():  # un pezzo: un solo spazio e il nome
                if len(tokens) == 1:
                    waiting = (False, tokens[0])
                elif _is_hex(tokens, 1, 2) and int(tokens[2], 16):
                    current.content = max(current.content, _content(tokens[0]))
            elif _is_hex(tokens, 0, 1) and int(tokens[1], 16):  # seconda riga di un pezzo, o un dato (`LONG 0x1`)
                current.content = max(current.content, _content(before[1]) if before else _DATA)
        if current is not None and (not sections or sections[-1] is not current):
            if len(sections) >= MAX_SECTIONS:
                return f"oltre {MAX_SECTIONS} sezioni"
            sections.append(current)
    return problem or (None if ended else "manca la riga OUTPUT(…), che ld scrive dopo le sezioni")


def _split_unloaded(found: _Map) -> tuple[list[_Section], list[_Section], list[_Section]]:
    """(in memoria, non caricate, a 0 ma di tipo sconosciuto)."""
    kept, out, unknown = [], [], []
    for section in found.sections:
        if not section.size:
            continue
        # la prima con dati è sempre in memoria: a 0 può esserci il codice
        if section.start or section.load is not None or not (kept or out or unknown):
            kept.append(section)
        elif _UNLOADED.fullmatch(section.name) or section.name.endswith(".attributes"):
            out.append(section)
        else:
            unknown.append(section)
    return kept, out, unknown


def _homes(regions: list[_Region], start: int, end: int) -> list[_Region]:
    """Le regioni che contengono `start`, più quelle in cui la sezione entra se si sovrappongono."""
    homes = [r for r in regions if r.holds(start)]
    if len(homes) == 1:
        homes += [r for r in regions if start < r.origin < end and homes[0].holds(r.origin)]
    return homes


def _place(found: _Map, details: CappedDetails) -> list[str]:
    """Mette ogni sezione nelle sue regioni; restituisce i nomi di quelle non caricate."""
    def lost(section: _Section, start: int, why: str) -> None:
        details.add(Detail("SECTION_NOT_PLACED", "warning", f"{_show(section.name)}: {section.size} byte a {start:#x} "
                                                            f"non contati: {why}", _show(section.name)))
    kept, out, unknown = _split_unloaded(found)
    for section in kept:
        copied = section.load is not None and section.load != section.start
        places = [(section.start, True)]
        if copied and section.content != _EMPTY:
            places.append((section.load, section.content == _DATA))
        for start, sure in places:
            homes = _homes(found.regions, start, start + section.size)
            if len(homes) == 1:
                homes[0].spans.append(_Span(start, start + section.size, section.name, sure))
                homes[0].copied |= copied and start == section.start
            elif found.regions:
                lost(section, start, f"in {len(homes)} regioni che si sovrappongono" if homes else "fuori da ogni regione")
    remedy = "mettila prima delle altre nello script del linker"
    if not any(r.holds(0) for r in found.regions):
        remedy = f"dichiara in MEMORY la regione che comprende lo 0, che manca, e {remedy}"
    for section in unknown:
        lost(section, 0, "non si capisce se occupa la memoria a quell'indirizzo (un'area NOLOAD?) o se ld non la carica; "
                         f"se la occupa, {remedy}")
    return [_show(s.name) for s in out[:50]]


def _amounts(values: list[str], label: str, regions: list[_Region], percent: bool) -> dict[str, tuple[int, str]]:
    names, out = {name: r.name for r in regions for name in (r.name, *r.aliases)}, {}
    for value in values:
        match = _ASSIGN.fullmatch(value)
        if not match or (match[3] == "%" and not (percent and 1 <= int(match[2], 0) <= 100)):
            raise AvtError("ARGS_INVALID", f"{label}: serve REGIONE=BYTE, anche con K o M"
                                           f"{', o una percentuale da 1% a 100%' if percent else ''}: {clip(value)}")
        if names and match[1] not in names:
            raise AvtError("ARGS_INVALID", f"{label}: la regione {clip(match[1])} non è nella mappa, che ha "
                                           f"{', '.join(_show(n) for n in sorted(names)[:10])}")
        name = names.get(match[1], match[1])
        if name in out:
            raise AvtError("ARGS_INVALID", f"{label}: {clip(match[1])} indicata due volte"
                                           f"{f', anche come {_show(name)}' if name != match[1] else ''}")
        out[name] = (int(match[2], 0), match[3].lower())
    return out


def _reach(region: _Region, only_sure: bool = False) -> int:
    return max((s.end for s in region.spans if s.sure or not only_sure), default=region.origin) - region.origin


def _judge(region: _Region, limit: tuple[int, str] | None, reserved: int, details: CappedDetails) -> dict:
    used = _reach(region)
    filled, reach = 0, region.origin
    for start, end, *_ in sorted(region.spans):
        filled += max(0, end - max(start, reach))
        reach = max(reach, end)
    holes, total = used - filled, used + reserved
    unbounded = region.length >= _UNBOUNDED and (limit is None or limit[1] == "%")
    top = region.length
    if limit is not None and not unbounded:
        top = min(top, top * limit[0] // 100 if limit[1] == "%" else limit[0] * _UNITS[limit[1]])
    name = _show(region.name)
    over = total > top and not unbounded
    certain = over and _reach(region, only_sure=True) + reserved > top
    if unbounded and total:
        details.add(Detail("REGION_UNBOUNDED", "warning", f"{name}: la mappa non dà una dimensione vera; indica "
                                                          f"--limit {name}=BYTE", name))
    elif certain:
        message = f"{name}: {total} byte su {top}, {total - top} oltre il limite"
        if reserved:
            message += f" (sezioni {used}, riserva {reserved})"
        if holes and total - holes <= top:
            message += f"; {holes} byte sono vuoti tra le sezioni: una sezione a indirizzo fisso vuole una regione sua"
        details.add(Detail("MEMORY_OVER_BUDGET", "error", message, name))
    doubts = sorted((s for s in region.spans if not s.sure), key=lambda s: s.start - s.end)
    if doubts:
        listed = ", ".join(f"{_show(s.section)} {s.end - s.start}" for s in doubts[:_LARGEST])
        listed += f" e altre {len(doubts) - _LARGEST}" if len(doubts) > _LARGEST else ""
        why = (f"{name}: {sum(s.end - s.start for s in doubts)} byte dubbi ({listed}): hanno un indirizzo di caricamento "
               "qui, ma se la sezione è NOLOAD non occupano nulla")
        if over and not certain:
            details.add(Detail("BUDGET_UNCERTAIN", "warning", f"{why}. Il limite di {top} byte si supera, di {total - top}, "
                               "solo contandoli. Guarda lo script del linker: se la sezione è (NOLOAD), scrivi «AT>» con la "
                               "sua stessa regione di RAM e ripeti; se non lo è, vale come MEMORY_OVER_BUDGET", name))
        else:
            details.add(Detail("LOAD_UNCERTAIN", "warning", f"{why}. Sono contati", name))
    sizes: dict[str, int] = {}
    for start, end, section, _ in region.spans:
        sizes[section] = sizes.get(section, 0) + end - start
    largest = sorted(sizes.items(), key=lambda item: -item[1])[:_LARGEST]
    return {"name": name, "aliases": [_show(a) for a in region.aliases], "origin": region.origin,
            "length": region.length, "used": used, "reserved": reserved,
            "holes": holes, "limit": None if unbounded else top, "free": None if unbounded else top - total,
            "percent": None if unbounded or not top else round(100 * total / top, 1),
            "sections": [{"name": _show(n), "bytes": size} for n, size in largest]}


def check(root: Path, map_arg: str, limits: list[str], reserves: list[str]) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, extra) della mappa `map_arg`. Senza un limite vale la dimensione della regione, che
    un limite più alto non allarga."""
    path = inputs.resolve(Path(root), map_arg, kind="file", label="--map", missing_code="INPUT_NOT_FOUND")[1]
    try:
        found = _parse(path)
    except OSError as exc:
        raise AvtError("INPUT_UNREADABLE", f"--map illeggibile: {clip(map_arg)} ({exc.strerror})",
                       status="fail") from None
    if found is None:
        return "not_run", [Detail("FORMAT_UNSUPPORTED", "warning", "non è una mappa di GNU ld in inglese: per altri "
                                  "linker il conto non si fa; se ld è tradotto, ripeti il link con LC_ALL=C")], {
            "regions": [], "not_loaded": []}
    top = _amounts(limits, "--limit", found.regions, True)
    kept = _amounts(reserves, "--reserve", found.regions, False)
    details = CappedDetails()
    not_loaded = _place(found, details)
    regions = [_judge(r, top.get(r.name), kept[r.name][0] * _UNITS[kept[r.name][1]] if r.name in kept else 0, details)
               for r in found.regions]
    if not found.regions and found.problem is None:
        details.add(Detail("REGION_UNBOUNDED", "warning", "la mappa non ha regioni: lo script del linker non usa "
                                                          "MEMORY, quindi non c'è un limite da confrontare"))
    elif not any(r.spans for r in found.regions) and found.problem is None:
        found.problem = "nessuna sezione occupa memoria"
    if found.problem:
        details.add(Detail("MAP_INCOMPLETE", "warning", f"mappa non letta per intero: {found.problem}. I byte contati "
                                                        "sono un minimo"))
    if not any(r.is_ram() and kept.get(r.name, (0, ""))[0] for r in found.regions):
        details.add(Detail("STACK_NOT_COUNTED", "warning", "stack e heap contano solo se lo script del linker li "
                           "riserva con una sezione: altrimenti aggiungili con --reserve REGIONE=BYTE, su una regione "
                           "di RAM"))
    listed = details.result()
    seen = {d.code for d in listed}
    status = "fail" if details.error_total else "not_run" if seen & _NOT_RUN else "pass"
    return status, listed, {"regions": regions, "not_loaded": not_loaded}
