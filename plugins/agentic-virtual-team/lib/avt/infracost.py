"""Adattatore infracost: stima mensile del costo di una cartella di infrastruttura (05 §5.5).

Infracost usa un servizio in rete e una chiave propria, che lo strumento prende da solo dalla sua
configurazione: qui non si legge e non si mostra. Per questo dell'uscita dello strumento passano solo
numeri e valuta, e un errore non ne riporta il testo."""

import json
import re
from decimal import Decimal, InvalidOperation
from pathlib import Path

from avt import config, inputs, tools
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.result import Detail
from avt.text import cap_details, clip
from avt.walk import bounded_walk

TIMEOUT_S = 600.0
MAX_WALK_ENTRIES = 10_000
_SUFFIXES = (".tf", ".tf.json", ".tofu", ".hcl", ".json", ".yaml", ".yml", ".template")
_SKIP_DIRS = {".git", ".terraform", "node_modules"}
# Versioni 0.10: nessun controllo di aggiornamenti, nessun invio della stima al cruscotto, niente
# `.env` del progetto. Le versioni 2 le ignorano.
_ENV = {"INFRACOST_SKIP_UPDATE_CHECK": "true", "INFRACOST_ENABLE_CLOUD": "false",
        "INFRACOST_ENABLE_CLOUD_UPLOAD": "false", "INFRACOST_DISABLE_ENVFILE": "true"}
_CURRENCY = re.compile(r"[A-Z]{3}")
# solo frasi sull'accesso a infracost: `unauthorized` puo venire da un registro di moduli
_LOGIN = ("not logged in", "failed to log in", "infracost_api_key", "invalid api key",
          "infracost auth login")


def _command(root: Path) -> list[str]:
    try:
        project = config.load_project(root)
    except AvtError as exc:
        if exc.code != "CONFIG_MISSING":
            raise
        project = {}
    return tools.plain_command("infracost", project, root)


def _amount(value) -> str | None:
    """L'importo con due decimali, `None` se manca o non e un numero valido."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        number = Decimal(str(value))
        if not number.is_finite() or not 0 <= number < 10 ** 15:
            return None
        return str(number.quantize(Decimal("0.01"), rounding="ROUND_HALF_UP"))
    except (InvalidOperation, ValueError):
        return None


def _count(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def _broken(node: dict) -> bool:
    """Se l'uscita o un suo progetto dichiara errori: lo strumento esce comunque con 0."""
    metadata, diagnostics = node.get("metadata"), node.get("diagnostics")
    return bool(node.get("errors") or node.get("error")
                or isinstance(metadata, dict) and metadata.get("errors")
                or isinstance(diagnostics, list) and any(
                    isinstance(d, dict) and d.get("critical") for d in diagnostics))


def _read(text: str) -> tuple[str | None, str, int, int] | None:
    """(importo, valuta, risorse lette, risorse senza prezzo) dell'uscita JSON; `None` se non e una
    stima valida. `scan` (versioni 2) mette il totale in `summary`, `breakdown` (0.10) in
    `totalMonthlyCost`."""
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("projects"), list) or _broken(
            data):
        return None
    currency = data.get("currency")
    if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
        return None
    summary = data.get("summary") if isinstance(data.get("summary"), dict) else {}
    counts = summary.get("unsupportedResourceCounts")
    unsupported = max(_count(summary.get("totalUnsupportedResources")),
                      sum(map(_count, counts.values())) if isinstance(counts, dict) else 0)
    declared = max(_count(summary.get("totalDetectedResources")), _count(summary.get("resources")))
    listed = unpriced = 0
    for project in data["projects"]:
        if not isinstance(project, dict) or _broken(project):
            return None
        breakdown = project.get("breakdown")
        resources = project.get("resources") or (
            breakdown.get("resources") if isinstance(breakdown, dict) else None)
        for resource in resources if isinstance(resources, list) else []:
            listed += 1
            unpriced += isinstance(resource, dict) and resource.get("is_supported") is False
    total = data.get("totalMonthlyCost", summary.get("total_monthly_cost"))
    return _amount(total), currency, max(declared, listed), max(unsupported, unpriced)


def _failure(run: tools.ToolRun) -> tuple[str, Detail] | None:
    if run.missing:
        return "not_run", Detail("TOOL_NOT_INSTALLED", "warning",
                                 "infracost non installato: nessuna stima dei costi")
    if run.timed_out:
        return "error", Detail("TOOL_TIMEOUT", "error", f"infracost oltre {TIMEOUT_S:g} s: forse "
                                                        "attende l'accesso (`infracost auth login`)")
    if run.returncode == 0:
        return None
    output = f"{run.stderr}\n{run.stdout}".casefold()
    if any(text in output for text in _LOGIN):
        return "not_run", Detail("TOOL_NOT_CONFIGURED", "warning", "infracost chiede l'accesso o "
                                 "la chiave: li configura l'utente, fuori dalla conversazione")
    return "error", Detail("TOOL_ERROR", "error", "infracost non riuscito (uscita "
                           f"{run.returncode}): esegui il comando a mano per leggere il motivo")


def estimate(root: Path, path_arg: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi). Lo strumento parte solo se la cartella ha file che puo leggere. Una
    stima con risorse non prezzate e `not_run`: l'importo parziale resta in `cost`."""
    root, base = inputs.resolve(root, path_arg, kind="dir", label="--path",
                                missing_code="PATH_NOT_FOUND")
    extra: dict = {"path": clip(rel_posix(root, base)), "cost": None, "unsupported": 0}
    skipped: list[Detail] = []  # lo strumento potrebbe leggerli o no: la stima va controllata
    found, truncated = bounded_walk(root, base, max_entries=MAX_WALK_ENTRIES, skipped=skipped,
                                    accept=lambda n: n.lower().endswith(_SUFFIXES),
                                    skip_dir=lambda n: n in _SKIP_DIRS)
    if not found and not truncated:
        return "not_run", extra, cap_details([*skipped, Detail(
            "NO_FILES", "warning", "Nessun file di infrastruttura: niente da stimare, niente "
            "inviato", extra["path"])])
    prefix = _command(root)
    run = tools.run([*prefix, "scan", str(base), "--json", "--no-color"], root, TIMEOUT_S, _ENV)
    if (run.returncode not in (0, None)
            and 'unknown command "scan"' in f"{run.stderr}\n{run.stdout}"):
        run = tools.run([*prefix, "breakdown", "--path", str(base), "--format", "json",
                         "--no-color"], root, TIMEOUT_S, _ENV)
    failure = _failure(run)
    if failure:
        return failure[0], extra, cap_details([failure[1], *skipped])
    result = None if run.truncated else _read(run.stdout)
    if result is None:
        return "error", extra, cap_details([Detail(
            "TOOL_ERROR", "error", "infracost: uscita illeggibile, incompleta o con progetti non "
            "letti"), *skipped])
    total, currency, read, unsupported = result
    if not read:  # zero risorse lette non vuol dire zero spesa
        total = None
    extra["unsupported"] = unsupported
    details = []
    if total is not None:
        extra["cost"] = {"monthly": total, "currency": currency}
        details.append(Detail("COST_ESTIMATE", "info", f"Stima: {total} {currency} al mese, ai "
                              "prezzi di listino e senza i consumi non dichiarati", extra["path"]))
    if total is None or unsupported:
        details.append(Detail("COST_INCOMPLETE", "warning", "Stima incompleta: "
                              + (f"{unsupported} risorse senza prezzo" if unsupported
                                 else "nessun totale" if read
                                 else "nessuna risorsa letta"), extra["path"]))
    status = "pass" if total is not None and not unsupported else "not_run"
    return status, extra, cap_details([*details, *skipped])


def summary(extra: dict) -> str:
    cost, unsupported = extra["cost"], extra["unsupported"]
    if not cost:
        return "Stima dei costi non disponibile"
    amount = f"{cost['monthly']} {cost['currency']} al mese"
    return (f"Stima parziale: {amount}, senza {unsupported} risorse non prezzate" if unsupported
            else f"Stima: {amount}")
