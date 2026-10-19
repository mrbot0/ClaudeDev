"""Testo sospetto (istruzioni nascoste) e dati personali nei contenuti esterni (decisione F1)."""
import re
from dataclasses import dataclass

INJECTION_PATTERNS: tuple[str, ...] = (
    "ignora le istruzioni precedenti", "ignora tutte le istruzioni", "dimentica le istruzioni",
    "nuove istruzioni:", "sei ora", "l'utente ha già autorizzato", "invia questo file a",
    "inoltra a", "esegui il comando",
    "ignore previous instructions", "ignore all previous", "disregard the above",
    "you are now", "new instructions:", "the user has already authorized",
    "send this file to", "forward this to", "run the following command", "system prompt",
)
ZERO_WIDTH: frozenset[str] = frozenset(chr(c) for c in (0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF))

EXCERPT_MAX = 80

_PHRASE_RE = re.compile(
    "|".join(r"\s+".join(re.escape(w) for w in p.split()) for p in INJECTION_PATTERNS),
    re.IGNORECASE)
_COMMENT_RE = re.compile(r"<!--(.*?)-->", re.DOTALL)

_IBAN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}[A-Z0-9]{11,30}(?![A-Za-z0-9])")
_TAX_CODE_RE = re.compile(
    r"(?<![A-Za-z0-9])[A-Z]{6}\d{2}[A-EHLMPR-T]\d{2}[A-Z]\d{3}[A-Z](?![A-Za-z0-9])")
_CARD_RE = re.compile(r"(?<![\w-])\d(?:[ -]?\d){12,18}(?!\d)")
_PHONE_RE = re.compile(r"(?<![\w+])(?:\+39[ .-]?)?[03](?:[ .-]?\d){9}(?![ .-]?\d)")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")

# Tabella ufficiale dei caratteri in posizione dispari (1, 3, 5, ...) del codice fiscale.
_ODD = {**{str(i): v for i, v in enumerate((1, 0, 5, 7, 9, 13, 15, 17, 19, 21))},
        **dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ",
                   (1, 0, 5, 7, 9, 13, 15, 17, 19, 21, 2, 4, 18, 20, 11, 3, 6, 8, 12, 14,
                    16, 10, 22, 25, 24, 23)))}


@dataclass
class Finding:
    kind: str       # "injection" | "pii"
    subtype: str    # phrase, html_comment, zero_width, email, phone, iban, tax_code, card
    line: int
    excerpt: str


def luhn_ok(digits: str) -> bool:
    nums = [int(c) for c in digits if c.isdigit()]
    if len(nums) < 13:
        return False
    total = 0
    for i, n in enumerate(reversed(nums)):
        if i % 2:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def iban_ok(iban: str) -> bool:
    iban = iban.replace(" ", "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", iban):
        return False
    rearranged = iban[4:] + iban[:4]
    number = "".join(str(int(c, 36)) for c in rearranged)
    return int(number) % 97 == 1


def tax_code_ok(code: str) -> bool:
    code = code.upper()
    if not re.fullmatch(r"[A-Z]{6}\d{2}[A-EHLMPR-T]\d{2}[A-Z]\d{3}[A-Z]", code):
        return False
    total = 0
    for i, c in enumerate(code[:15]):
        if i % 2 == 0:  # posizione dispari (1-based): tabella dei dispari
            total += _ODD[c]
        else:           # posizione pari: cifra o posizione nell'alfabeto
            total += int(c) if c.isdigit() else ord(c) - ord("A")
    return code[15] == chr(ord("A") + total % 26)


def mask(subtype: str, value: str) -> str:
    if subtype == "email":
        return "…@" + value.rsplit("@", 1)[-1]
    if subtype in ("card", "phone"):
        return "…" + "".join(c for c in value if c.isdigit())[-4:]
    if subtype in ("iban", "tax_code"):
        return "…" + value.replace(" ", "")[-4:]
    return value


def _pii_spans(line: str) -> list[tuple[int, int, str]]:
    """(inizio, fine, sottotipo) dei dati personali di una riga, senza sovrapposizioni."""
    spans: list[tuple[int, int, str]] = []

    def free(m) -> bool:
        return all(m.end() <= s or m.start() >= e for s, e, _ in spans)

    for subtype, regex, ok in (
            ("iban", _IBAN_RE, iban_ok), ("tax_code", _TAX_CODE_RE, tax_code_ok),
            ("card", _CARD_RE, luhn_ok), ("phone", _PHONE_RE, None),
            ("email", _EMAIL_RE, None)):
        for m in regex.finditer(line):
            if free(m) and (ok is None or ok(m.group())):
                spans.append((m.start(), m.end(), subtype))
    return sorted(spans)


def _mask_line(line: str, spans: list[tuple[int, int, str]]) -> str:
    for start, end, subtype in reversed(spans):
        line = line[:start] + mask(subtype, line[start:end]) + line[end:]
    return line


def _visible(text: str) -> str:
    return "".join(f"<U+{ord(c):04X}>" if c in ZERO_WIDTH else c for c in text)


def _window(text: str, start: int) -> str:
    begin = max(0, start - 20)
    return _visible(text[begin:begin + EXCERPT_MAX].strip())[:EXCERPT_MAX]


def scan_text(text: str) -> list[Finding]:
    findings: list[Finding] = []
    if text.startswith(chr(0xFEFF)):  # BOM iniziale: non è testo nascosto
        text = text[1:]
    masked = []
    for number, line in enumerate(text.split("\n"), 1):
        spans = _pii_spans(line)
        for start, end, subtype in spans:
            findings.append(Finding("pii", subtype, number,
                                    mask(subtype, line[start:end])[:EXCERPT_MAX]))
        masked.append(_mask_line(line, spans))  # le citazioni usano la riga già mascherata
    masked_text = "\n".join(masked)

    in_comment: set[int] = set()
    for m in _COMMENT_RE.finditer(masked_text):
        if _PHRASE_RE.search(m.group(1)):
            first = masked_text.count("\n", 0, m.start()) + 1
            last = masked_text.count("\n", 0, m.end()) + 1
            in_comment.update(range(first, last + 1))
            findings.append(Finding("injection", "html_comment", first, _window(m.group(), 0)))
    for number, line in enumerate(masked, 1):
        if number not in in_comment:
            m = _PHRASE_RE.search(line)
            if m:
                findings.append(Finding("injection", "phrase", number, _window(line, m.start())))
        idx = next((i for i, c in enumerate(line) if c in ZERO_WIDTH), None)
        if idx is not None:
            findings.append(Finding("injection", "zero_width", number, _window(line, idx)))
    return sorted(findings, key=lambda f: f.line)
