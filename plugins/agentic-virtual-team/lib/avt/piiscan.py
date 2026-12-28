"""Dati personali nei file di test (`pii-scan.py`, M9 del piano 2A).

Si cercano email, telefoni italiani, IBAN, codici fiscali e carte. `avt.injection` ha riconoscitori
piu larghi, adatti a coprire un testo; qui ogni rilievo blocca una consegna, quindi servono forme precise:
una data, un decimale o un istante in millisecondi non sono un telefono ne una carta. Il valore trovato non esce mai, neppure in parte: solo tipo, file e riga. Gli indirizzi email
su un dominio riservato agli esempi non sono dati personali. Un file che non si puo leggere come testo
si dichiara e l'esito non e mai `pass`: proprio li potrebbe stare una copia di dati veri."""
import bisect
import re
from collections import Counter
from pathlib import Path

from avt import inputs
from avt.ingest.text import decode
from avt.injection import iban_ok, luhn_ok, tax_code_ok
from avt.links import is_link_info
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.sast import _read_bounded
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

MAX_ENTRIES = 10_000
# RFC 2606 e RFC 6761
RESERVED_DOMAINS = ("example.com", "example.org", "example.net", "test", "example", "invalid",
                    "localhost")
KINDS = {"iban": "IBAN", "tax_code": "codice fiscale", "card": "numero di carta",
         "phone": "numero di telefono", "email": "indirizzo email"}
_BLANK = "\x00"  # copre un dato gia riconosciuto: un tipo non si conta anche come un altro
# lunghezza dell'IBAN per paese (registro SWIFT)
_IBAN_CHARS = {code[:2]: int(code[2:]) for code in (
    "AD24 AE23 AL28 AT20 AZ28 BA20 BE16 BG22 BH22 BR29 BY28 CH21 CR22 CY28 CZ24 DE22 DK18 DO28 EE20 EG29 "
    "ES24 FI18 FO18 FR27 GB22 GE22 GI23 GL18 GR27 GT28 HR21 HU28 IE22 IL23 IQ23 IS26 IT27 JO30 KW30 KZ20 "
    "LB28 LC32 LI21 LT20 LU20 LV21 LY25 MC27 MD24 ME22 MK19 MR27 MT31 MU30 NL18 NO15 PK24 PL28 PS29 PT25 "
    "QA29 RO24 RS22 SA24 SC31 SE24 SI19 SK24 SM27 ST25 SV28 TL23 TN24 TR26 UA29 VA22 VG24 XK20").split()}
# `(?i:...)` e `[A-Za-z]`: anche in minuscolo; gruppi di 4 separati da spazio o trattino
_IBAN = re.compile(r"(?<![A-Za-z0-9])(?=[A-Za-z]{2}[0-9]{2})(?:" + "|".join(
    rf"(?i:{code})[0-9]{{2}}(?:[A-Za-z0-9]{{{size - 4}}}|"
    rf"(?:[ -][A-Za-z0-9]{{4}}){{{(size - 4) // 4}}}"
    + (rf"[ -][A-Za-z0-9]{{{size % 4}}}" if size % 4 else "") + ")"
    for code, size in _IBAN_CHARS.items()) + r")(?![A-Za-z0-9])")
_TAX_CODE = re.compile(r"(?i)(?<![A-Z0-9])[A-Z]{6}[0-9]{2}[A-EHLMPR-T][0-9]{2}[A-Z][0-9]{3}[A-Z](?![A-Z0-9])")
# intero, 4-4-4-4 (con una coda fino a 3) o 4-6-4/4-6-5
_CARD = re.compile(r"(?<![\w.+-])(?:[0-9]{14,19}|[0-9]{4}(?:([ .-])[0-9]{4})(?:\1[0-9]{4}){2}(?:\1[0-9]{1,3})?"
                   r"|[0-9]{4}([ .-])[0-9]{6}\2[0-9]{4,5})(?![.-]?\w)")
# prefissi e lunghezze: Visa, Mastercard, American Express, Diners, JCB, Discover, UnionPay, Maestro
_CIRCUIT = re.compile(
    r"4(?:[0-9]{15}|[0-9]{18})|5[1-5][0-9]{14}|2(?:22[1-9]|2[3-9][0-9]|[3-6][0-9]{2}|7[01][0-9]|720)[0-9]{12}"
    r"|3[47][0-9]{13}|3(?:0[0-5]|[689][0-9])[0-9]{11}|35(?:2[89]|[3-8][0-9])[0-9]{12}"
    r"|(?:6011|65[0-9]{2}|64[4-9][0-9]|62[0-9]{2})[0-9]{12,15}"
    r"|(?:5018|5020|5038|5893|6304|6759|6761|6762|6763)[0-9]{12,15}")
_MOBILE = (r"\(?3[2-9][0-9]\)?(?:[ /-]?(?:[0-9]{7}|[0-9]{3}[ -][0-9]{4}|[0-9]{4}[ -][0-9]{3}"
           r"|[0-9]{2}[ -][0-9]{2}[ -][0-9]{3}|[0-9]{3}[ -][0-9]{2}[ -][0-9]{2})|\.[0-9]{3}\.[0-9]{4})")
_PHONE = re.compile(rf"(?<!\w)\+39\)?[ ./-]?\(?[03][0-9]\)?(?:[ ./-]?[0-9]){{4,9}}(?![.-]?\w)"
                    rf"|(?<![\w.+-])0039[ ./-]?\(?[03][0-9]\)?(?:[ ./-]?[0-9]){{4,9}}(?![.-]?\w)"
                    rf"|(?<![\w.+-]){_MOBILE}(?![.-]?\w)")
# basta la chiocciola tra un carattere di parola e un dominio: la parte prima puo essere lunga a piacere
_EMAIL = re.compile(r"(?<=\w)(?:@|%40|\\u0040|&#64;)(?=(?:[\w-]{1,63}\.){1,20}(xn--[A-Za-z0-9-]{2,59}|[^\W\d_]{2,24})"
                    r"(?![\w-]))", re.I)
_NOT_TLD = {"png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js", "ts", "json", "html"}
_HOST = re.compile(r"[\w.-]*")
_GIT = re.compile(r"(?<![\w.+-])git@[\w.-]+[:/]")  # `git@github.com:gruppo/progetto`


def _card_ok(value: str) -> bool:
    digits = re.sub(r"[^0-9]", "", value)
    return _CIRCUIT.fullmatch(digits) is not None and luhn_ok(digits)


_RECOGNIZERS = (("iban", _IBAN, lambda v: iban_ok(v.replace("-", ""))), ("tax_code", _TAX_CODE, tax_code_ok),
                ("card", _CARD, _card_ok), ("phone", _PHONE, None))


def _reserved(text: str, at: int) -> bool:
    """Vero se il dominio che comincia in `at` e riservato agli esempi. Si legge per intero."""
    host = _HOST.match(text, at).group().lower().rstrip(".")
    return any(host == d or host.endswith(f".{d}") for d in RESERVED_DOMAINS)


def find(text: str, *, reserved: bool = False) -> list[tuple[int, int, str]]:
    """(inizio, fine, tipo) dei dati personali di `text`, in ordine; di un'email si indica la
    chiocciola. Con `reserved` contano anche le email sui domini riservati agli esempi.
    Costo lineare: una passata per tipo sul testo intero, anche su una riga sola."""
    found: list[tuple[int, int, str]] = []
    left = text
    for kind, regex, valid in _RECOGNIZERS:
        def cover(match: re.Match) -> str:
            if valid is not None and not valid(match.group()):
                return match.group()
            found.append((match.start(), match.end(), kind))
            return _BLANK * len(match.group())
        left = regex.sub(cover, left)
    git = {match.start() + 3 for match in _GIT.finditer(text)}
    found += [(m.start(), m.end(), "email") for m in _EMAIL.finditer(text)
              if m.group(1).lower() not in _NOT_TLD and m.start() not in git
              and (reserved or not _reserved(text, m.end()))]
    return sorted(found)


def _hidden(name: str) -> str:
    """Un percorso da mostrare: per intero, o senza nome se contiene un dato personale."""
    return "(nome con un dato personale)" if find(name) else clip(name)


def _read(path: Path, info) -> tuple[str | None, str]:
    """(testo, "") oppure (None, perche il file non e stato controllato)."""
    data = _read_bounded(path, info, MAX_INPUT_BYTES)
    if data is None:
        return None, f"illeggibile o oltre {MAX_INPUT_BYTES} byte"
    text = decode(data)[0]
    if "\x00" in text:
        return None, "binario"
    return text, ""


def scan(root: Path, targets: list[str]) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, rilievi) dei file e delle cartelle `targets`: `fail` se c'e un dato personale,
    `not_run` se qualcosa non e stato controllato o non c'e nulla, `pass` altrimenti."""
    details = CappedDetails()
    skipped: list[Detail] = []
    files: dict[str, tuple[Path, object]] = {}
    truncated = False
    for target in targets:
        base_root, base = inputs.resolve(root, target, kind="any", label="Percorso",
                                         missing_code="PATH_NOT_FOUND")
        if base.is_dir():
            found, cut = bounded_walk(base_root, base, accept=lambda name: True,
                                      max_entries=MAX_ENTRIES, skipped=skipped)
            truncated |= cut
        else:
            info = base.lstat()
            found = [] if is_link_info(info) else [(base, info)]
        files.update((path.relative_to(base_root).as_posix(), (path, info))
                     for path, info in found)
    totals: Counter = Counter()

    def report(kind: str, count: int, where: str) -> None:
        totals[kind] += count
        details.add(Detail("PII_FOUND", "error", f"{KINDS[kind]}: {count} (valore non mostrato)",
                           where))

    scanned = 0
    for rel, (path, info) in files.items():
        shown = _hidden(rel)
        for kind, count in sorted(Counter(k for _, _, k in find(rel)).items()):
            report(kind, count, shown)
        text, reason = _read(path, info)
        if text is None:
            skipped.append(Detail("FILE_SKIPPED", "warning", f"File non controllato: {reason}", rel))
            continue
        scanned += 1
        starts = [m.end() for m in re.finditer("\n", text)]
        lines = Counter((bisect.bisect_right(starts, start) + 1, kind)
                        for start, _, kind in find(text))
        for (line, kind), count in sorted(lines.items()):
            report(kind, count, f"{shown}:{line}")
    for item in skipped:
        details.add(Detail(item.code, item.severity, item.message, _hidden(item.where or "")))
    if truncated:
        details.add(Detail("WALK_TRUNCATED", "warning",
                           f"Visita interrotta dopo {MAX_ENTRIES} voci: il resto non è controllato"))
    if not files and not skipped and not truncated:
        details.add(Detail("NO_FILES", "warning", "Nessun file da controllare"))
    status = ("fail" if totals else "pass" if scanned and not skipped and not truncated
              else "not_run")
    return status, {"files": scanned, "skipped": len(skipped), "found": dict(totals)}, details.result()
