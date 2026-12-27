"""Confronto tra due stime mensili di `infracost-adapter.py`, prima e dopo una modifica (08 §3.8).

Si confrontano solo stime complete della stessa cartella (quindi dello stesso ambiente), nella stessa
valuta e con il solo importo mensile. Tutto il resto è `not_run`: mai "nessun aumento"."""

import json
import math
import os
import re
from decimal import Decimal
from pathlib import Path

from avt import config, inputs
from avt.errors import AvtError
from avt.result import Detail
from avt.text import clip

_AMOUNT = re.compile(r"[0-9]{1,15}\.[0-9]{2}")
_CURRENCY = re.compile(r"[A-Z]{3}")
_STATUSES = ("pass", "fail", "error", "not_run")
_CENT = Decimal("0.01")


def _invalid(label: str, why: str) -> AvtError:
    return AvtError("INPUT_INVALID", f"{label}: non è un risultato di infracost-adapter.py ({why})", status="fail")


def _read(root: Path, arg: str, label: str) -> tuple[Path, dict]:
    path, text = inputs.read_text(root, arg, label=label, missing_code="INPUT_NOT_FOUND")
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise _invalid(label, "JSON illeggibile") from None
    if not isinstance(data, dict) or data.get("tool") != "infracost-adapter":
        raise _invalid(label, "campo `tool`")
    unsupported = data.get("unsupported")
    if data.get("status") not in _STATUSES or not isinstance(data.get("details"), list) or \
            not isinstance(unsupported, int) or isinstance(unsupported, bool):
        raise _invalid(label, "campi mancanti")
    if data["status"] == "pass" and (not isinstance(data.get("path"), str) or not data["path"]):
        raise _invalid(label, "campo `path`")
    cost = data.get("cost")
    if cost is not None and not isinstance(cost, dict):
        raise _invalid(label, "campo `cost`")
    if cost and set(cost) == {"monthly", "currency"} and not (
            isinstance(cost["monthly"], str) and _AMOUNT.fullmatch(cost["monthly"])
            and isinstance(cost["currency"], str) and _CURRENCY.fullmatch(cost["currency"])):
        raise _invalid(label, "importo o valuta")
    return path, data


def _incomplete(data: dict) -> str | None:
    """Perché una stima non si può confrontare, `None` se è completa."""
    if data["status"] != "pass" or not data.get("cost"):
        return "stima non riuscita o parziale"
    if data["unsupported"]:
        return "risorse senza prezzo"
    if set(data["cost"]) != {"monthly", "currency"}:
        return "l'importo non è il solo totale mensile"
    if any(isinstance(d, dict) and d.get("code") == "FILE_SKIPPED" for d in data["details"]):
        return "file saltati dalla stima"
    return None


def _obstacles(before: dict, after: dict) -> list[str]:
    found = [f"{label}: {why}" for label, why in (("--before", _incomplete(before)),
                                                  ("--after", _incomplete(after))) if why]
    if found:
        return found
    if before["path"] != after["path"]:
        found.append(f"cartelle o ambienti diversi ({clip(before['path'])}, {clip(after['path'])})")
    if before["cost"]["currency"] != after["cost"]["currency"]:
        found.append(f"valute diverse ({before['cost']['currency']}, {after['cost']['currency']})")
    return found


def compare(root: Path, before_arg: str, after_arg: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi). Oltre `finops.alert_increase_percent` è `fail`. Da un costo zero la
    percentuale non esiste: ogni spesa nuova supera la soglia."""
    first, before = _read(root, before_arg, "--before")
    second, after = _read(root, after_arg, "--after")
    if os.path.samefile(first, second):
        raise AvtError("ARGS_INVALID", "--before e --after sono lo stesso file")
    threshold = config.load_parameters(root, config.active_profile(root))["finops.alert_increase_percent"]
    if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not 0 <= threshold < math.inf:
        raise AvtError("CONFIG_INVALID", "finops.alert_increase_percent deve essere un numero finito, da zero in su")
    extra: dict = {"path": None, "currency": None, "before": None, "after": None, "difference": None,
                   "percent": None, "threshold_percent": threshold}
    obstacles = _obstacles(before, after)
    if obstacles:
        return "not_run", extra, [Detail("COST_NOT_COMPARABLE", "warning", "Stime non confrontabili: "
                                         + "; ".join(obstacles))]
    old, new = Decimal(before["cost"]["monthly"]), Decimal(after["cost"]["monthly"])
    difference = new - old
    percent = difference * 100 / old if old else None if new else Decimal(0)
    extra.update(path=clip(after["path"]), currency=after["cost"]["currency"], before=str(old), after=str(new),
                 difference=str(difference), percent=None if percent is None else str(percent.quantize(_CENT)))
    if percent is not None and percent <= Decimal(str(threshold)):
        return "pass", extra, []
    return "fail", extra, [Detail("COST_INCREASE", "error", f"{_change(extra)}, oltre la soglia del {threshold}%",
                                  extra["path"])]


def _change(extra: dict) -> str:
    rate = "da un costo zero" if extra["percent"] is None else f"{Decimal(extra['percent']):+}%"
    return (f"Da {extra['before']} a {extra['after']} {extra['currency']} al mese "
            f"({Decimal(extra['difference']):+}, {rate})")


def summary(extra: dict) -> str:
    return "Confronto dei costi non eseguito" if extra["difference"] is None else _change(extra)
