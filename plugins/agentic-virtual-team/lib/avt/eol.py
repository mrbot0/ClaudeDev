"""`eol-check.py`: fine del supporto di una versione, da endoflife.date (P3).

Esce dal computer solo il nome del prodotto: la versione si confronta qui. Un prodotto, un ciclo o una
data che non si riconosce dà `EOL_UNKNOWN` (`not_run`), mai "supportata"."""

import calendar
import re
from datetime import date
from pathlib import Path

from avt import clock, config, registries
from avt.errors import AvtError
from avt.result import Detail
from avt.text import clip

_PRODUCT = re.compile(r"[a-z0-9]+(?:[.+-]+[a-z0-9]+)*")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")


def _unknown(message: str) -> AvtError:
    return AvtError("EOL_UNKNOWN", message, status="not_run")


def _after(day: date, months: int) -> date:
    years, month = divmod(day.month - 1 + months, 12)
    year = day.year + years
    return date(year, month + 1, min(day.day, calendar.monthrange(year, month + 1)[1]))


def _date(value) -> date | None:
    try:
        return date.fromisoformat(value) if isinstance(value, str) and len(value) == 10 else None
    except ValueError:
        return None


def _flag(value) -> bool | str | None:
    """Vero/falso o una data ISO; `None` per ogni altro valore."""
    return value if isinstance(value, bool) else str(day) if (day := _date(value)) else None


def _over(value, today: date, *, bare: bool) -> bool:
    """La data è passata; per un valore senza data, vale `bare` (per `support` è `false`)."""
    if isinstance(value, bool):
        return value is bare
    day = _date(value)
    return day is not None and day <= today


def _doubt(version: str, cycle: str, latest: str | None) -> str | None:
    """Perché `version` può non essere un rilascio stabile di quel ciclo."""
    if version == cycle:
        return None
    if not re.fullmatch(r"\d{1,18}(?:\.\d{1,18})*", version, re.A):
        return "ha un suffisso, può essere una versione di prova"
    if latest and re.fullmatch(r"\d{1,18}(?:\.\d{1,18})*", latest, re.A):
        if [int(n) for n in version.split(".")] > [int(n) for n in latest.split(".")]:
            return f"è oltre l'ultima pubblicata ({latest})"
    return None


def _name(item: dict) -> str:
    """Il nome del ciclo, che può essere un numero; vuoto per ogni altra forma."""
    value = item.get("cycle")
    return clip(value, 40).lower() if isinstance(value, (str, int, float)) else ""


def _cycle(cycles: list, version: str) -> dict | None:
    """Il ciclo più preciso che contiene `version`: `3.11` per 3.11.4, mai `3.1`."""
    best = None
    for item in cycles:
        name = _name(item)
        if name and (version == name or version.startswith(f"{name}.")):
            if best is None or len(name) > len(_name(best)):
                best = item
    return best


def check(root: Path, product: str, version: str, months: int | None = None
          ) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, dati). La soglia dell'avviso è `months` o `technology.eol_warning_months`."""
    if len(product) > 100 or not _PRODUCT.fullmatch(product):
        raise AvtError("ARGS_INVALID", f"Prodotto non valido: {clip(product) or '(vuoto)'}. Serve il "
                       "nome usato da endoflife.date, per esempio `python` o `nodejs`")
    if not _VERSION.fullmatch(version):
        raise AvtError("ARGS_INVALID", f"Versione non valida: {clip(version) or '(vuota)'}")
    if months is None:
        months = config.load_parameters(root, config.active_profile(root))[
            "technology.eol_warning_months"]
    url = f"https://endoflife.date/api/{product}.json"
    body, truncated = registries.ask(url, _unknown(f"endoflife.date non conosce {product}"))
    cycles = None if truncated else registries.read_json(body)
    if not isinstance(cycles, list) or not all(isinstance(c, dict) for c in cycles):
        raise registries.invalid("Risposta di endoflife.date troncata o non leggibile")

    plain = re.sub(r"^v(?=\d)", "", version.lower())
    cycle = _cycle(cycles, plain)
    if cycle is None:
        known = ", ".join(clip(c.get("cycle"), 20) for c in cycles[:10])
        raise _unknown(f"{product} {version}: nessun ciclo corrispondente. Primi cicli: "
                       f"{known or 'nessuno'}")
    name, raw = clip(cycle["cycle"], 40), cycle.get("eol")
    end = _date(raw)
    if end is None and not isinstance(raw, bool):
        raise _unknown(f"{product} {name}: data di fine supporto assente o illeggibile")

    if sum(_name(c) == _name(cycle) for c in cycles) > 1:
        raise _unknown(f"{product} {name}: il ciclo compare due volte")
    today = clock.now().date()
    released = _date(cycle.get("releaseDate"))
    if released and released > today:
        raise _unknown(f"{product} {name}: esce il {released}, non è ancora supportato")
    ended = raw is True or (end is not None and end <= today)
    label, details = f"{product} {name}", []
    if ended:
        details.append(Detail("EOL_PASSED", "error", f"{label}: supporto finito"
                              + (f" il {end}" if end else "")))
    elif end and end <= _after(today, months):
        details.append(Detail("EOL_WITHIN_MONTHS", "warning",
                              f"{label}: il supporto finisce il {end}, entro {months} mesi"))
    if not ended and _over(cycle.get("support"), today, bare=False):
        details.append(Detail("SUPPORT_ENDED", "warning", f"{label}: supporto attivo finito, restano "
                              "al più le correzioni di sicurezza"))
    if _over(cycle.get("discontinued"), today, bare=True):
        details.append(Detail("PRODUCT_DISCONTINUED", "warning", f"{label}: non più prodotto"))
    latest = clip(cycle["latest"], 40) if isinstance(cycle.get("latest"), str) else None
    doubt = _doubt(plain, name.lower(), latest)
    if doubt:
        details.append(Detail("VERSION_UNVERIFIED", "warning", f"{product} {clip(version)}: {doubt}. "
                              f"Le date valgono per il ciclo {name}"))
    return "fail" if ended else "pass", details, {
        "product": product, "cycle": name, "eol": str(end) if end else None,
        "ended": ended, "latest": latest,
        "lts": _flag(cycle.get("lts")), "active_support": _flag(cycle.get("support")),
        "extended_support": _flag(cycle.get("extendedSupport")), "warning_months": months,
        "checked": today.isoformat(), "source_url": f"https://endoflife.date/{product}"}
