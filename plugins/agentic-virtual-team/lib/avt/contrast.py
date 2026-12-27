"""Rapporto di contrasto WCAG 2.2 tra due colori opachi (1.4.3 e 1.4.11; decisione N4).

Il rapporto si confronta con la soglia senza arrotondarlo e si mostra troncato: 4,499 resta sotto
4,5. Un colore in un altro formato, o con trasparenza, non da mai un esito."""

import re
from pathlib import Path

from avt import i18n, inputs
from avt.errors import AvtError
from avt.result import Detail
from avt.text import CappedDetails, MAX_DETAILS, clip

THRESHOLDS = {"text": 4.5, "large": 3.0, "component": 3.0}
_HEX = re.compile(r"#(?:[0-9a-f]{3}|[0-9a-f]{6})", re.I)
_RGB = re.compile(r"rgb\( ?([0-9]{1,3})(?: ?, ?([0-9]{1,3}) ?, ?| ([0-9]{1,3}) )([0-9]{1,3}) ?\)",
                  re.I)
_KEYS = {"name", "fg", "bg", "kind"}


def parse_color(text: str) -> tuple[int, int, int] | None:
    """Le tre componenti 0-255 di `#rgb`, `#rrggbb` o `rgb()` con interi; `None` per il resto."""
    text = text.strip()
    if len(text) > 40:
        return None
    if _HEX.fullmatch(text):
        digits = text[1:] if len(text) == 7 else "".join(c * 2 for c in text[1:])
        return tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4))
    found = _RGB.fullmatch(re.sub(r" +", " ", text))
    if not found:
        return None
    values = tuple(int(v) for v in found.groups() if v is not None)
    return values if max(values) <= 255 else None


def _luminance(color: tuple[int, int, int]) -> float:
    parts = [c / 255 for c in color]
    red, green, blue = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def ratio(fg: str, bg: str) -> float:
    """Il rapporto di contrasto, da 1 a 21, non arrotondato."""
    colors = []
    for text in (fg, bg):
        color = parse_color(text)
        if color is None:
            raise AvtError("COLOR_UNSUPPORTED", f"Colore non gestito: {clip(text)}. Valgono "
                           "#rgb, #rrggbb e rgb() con interi, senza trasparenza", status="not_run")
        colors.append(_luminance(color))
    return (max(colors) + 0.05) / (min(colors) + 0.05)


def load_pairs(root: Path, arg: str) -> list[dict]:
    """Le coppie di un file YAML o JSON: una lista di `{name?, fg, bg, kind?}`."""
    _, text = inputs.read_text(root, arg, label="file delle coppie",
                               missing_code="INPUT_NOT_FOUND", errors="strict")
    data, repeated = i18n.parse_yaml(text, clip(arg))

    def invalid(message: str) -> AvtError:
        return AvtError("INPUT_INVALID", f"{clip(arg)}: {message}", status="fail")

    if repeated:
        raise invalid(f"chiave ripetuta alla riga {repeated[0][1]}: {clip(repeated[0][0])}")
    if not isinstance(data, list) or not data:
        raise invalid("serve una lista non vuota di coppie {fg, bg}")
    for i, pair in enumerate(data):
        if not isinstance(pair, dict) or not set(pair) <= _KEYS:
            raise invalid(f"[{i}]: valgono solo le chiavi name, fg, bg e kind")
        if not isinstance(pair.get("fg"), str) or not isinstance(pair.get("bg"), str):
            raise invalid(f"[{i}]: fg e bg sono testi; in YAML un colore con # va tra virgolette")
        kind = pair.get("kind", "text")
        if not isinstance(kind, str) or kind not in THRESHOLDS:
            raise invalid(f"[{i}]: kind vale {', '.join(THRESHOLDS)}")
    return data


def check(pairs: list[dict], source: str = "") -> tuple[str, dict, list[Detail]]:
    """(stato, chiavi extra, rilievi) delle coppie. Una coppia non calcolabile non ha un esito."""
    details = CappedDetails()
    results: list[dict] = []
    low = unsupported = 0
    for i, pair in enumerate(pairs):
        kind = pair.get("kind", "text")
        where = f"{clip(source)}[{i}]" if source else None
        try:
            value = ratio(pair["fg"], pair["bg"])
        except AvtError as exc:
            unsupported += 1
            details.add(Detail(exc.code, "warning", exc.message, where))
            continue
        need = THRESHOLDS[kind]
        shown = int(value * 1000 + 1e-6) / 1000  # troncato: non si mostra mai 4,5 per 4,4999
        result = {"fg": clip(pair["fg"]), "bg": clip(pair["bg"]), "kind": kind, "ratio": shown,
                  "required": need, "passes": value >= need}
        if pair.get("name") is not None:
            result["name"] = clip(pair["name"])
        if len(results) < MAX_DETAILS:
            results.append(result)
        if value < need:
            low += 1
            details.add(Detail("CONTRAST_TOO_LOW", "error", f"{result['fg']} su {result['bg']}: "
                               f"{shown}:1, serve almeno {need:g}:1 ({kind})", where))
    status = "fail" if low else "not_run" if unsupported else "pass"
    return status, {"pairs": len(pairs), "low": low, "unsupported": unsupported,
                    "results": results}, details.result()
