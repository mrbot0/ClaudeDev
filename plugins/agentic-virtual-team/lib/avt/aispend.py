"""Registro della spesa delle valutazioni AI: `avt/ai-spesa.jsonl` nella cartella comune di git, in sola aggiunta.

Sta lì perché il conto è uno solo per tutti i rami e i worktree: un file versionato tornerebbe indietro a ogni cambio di
ramo, e il tetto con lui. Un altro clone ha un conto suo.

Ogni chiamata ha una riga prima e una dopo, su disco prima di proseguire. Una chiamata iniziata e mai chiusa
(programma ucciso, costo ignoto) vale il suo costo massimo: può essere stata pagata. Leggere, controllare il tetto e
scrivere la riga di inizio avvengono sotto lo stesso lock, quindi due esecuzioni insieme non lo superano.

Un registro che non si legge per intero non vale zero: ferma tutto, e lo sistema l'utente. Contiene solo numeri, nomi
e identificativi, mai testi dei casi o delle risposte."""
import contextlib
import json
import os
import re
import uuid
from decimal import Decimal
from pathlib import Path

from avt import clock, commits
from avt.errors import AvtError
from avt.links import is_link
from avt.locking import file_lock
from avt.paths import rel_posix

NAME = "ai-spesa.jsonl"
MAX_BYTES = 100_000_000
_START = ("event", "time", "call", "set", "case", "model", "currency", "limit")
_END = ("event", "time", "call", "cost")
_AMOUNT = re.compile(r"[0-9]{1,30}(?:\.[0-9]{1,400})?")
_CURRENCY = re.compile(r"[A-Z]{3}")


def _unusable(message: str) -> AvtError:
    return AvtError("SPEND_LOG_UNUSABLE", f"registro della spesa: {message}. Nessuna chiamata parte, perché non si sa quanto è già "
                    "stato speso. Lo sistema l'utente: non cancellarlo e non correggerlo da solo", status="not_run")


def _folder(root: Path) -> Path:
    """La cartella comune di git: la stessa per tutti i worktree. Senza repository non c'è un posto sicuro per il conto."""
    try:
        return Path(root, commits.ask(root, "rev-parse", "--git-common-dir").rstrip("\r\n")).resolve()
    except AvtError as exc:
        raise AvtError(exc.code, f"{exc.message.rstrip('.')}. Il conto della spesa sta nella cartella di git: senza un repository nessuna chiamata "
                       "parte", status="not_run") from None


def _amount(value) -> Decimal | None:
    return Decimal(value) if isinstance(value, str) and _AMOUNT.fullmatch(value) else None


class Spending:
    """La spesa di tutte le valutazioni del progetto, nella valuta `currency`."""

    def __init__(self, root: Path, currency: str) -> None:
        self.currency = currency
        self.path = _folder(root) / "avt" / NAME

    def shown(self, root: Path) -> str:
        """Dove sta il registro: da un worktree o da una sottocartella è fuori dal progetto, e il percorso è intero."""
        root = Path(root).resolve()
        return rel_posix(root, self.path) if self.path.is_relative_to(root) else self.path.as_posix()

    def total(self) -> Decimal:
        """Quanto risulta speso: i costi delle chiamate chiuse e il costo massimo di quelle rimaste aperte."""
        try:
            if is_link(self.path):
                raise _unusable("è un collegamento")
            with open(self.path, "rb") as handle:
                raw = handle.read(MAX_BYTES + 1)
        except FileNotFoundError:
            return Decimal(0)
        except OSError:
            raise _unusable("non si legge") from None
        if len(raw) > MAX_BYTES:
            raise _unusable(f"supera {MAX_BYTES} byte")
        if not raw.endswith(b"\n"):
            raise _unusable("è vuoto, o l'ultima riga è a metà")
        opened: dict[str, Decimal] = {}
        closed, spent = set(), Decimal(0)
        for number, line in enumerate(raw[:-1].split(b"\n"), 1):
            try:
                row = json.loads(line.decode("utf-8"))
            except (ValueError, RecursionError):
                row = None
            if not isinstance(row, dict) or not all(isinstance(v, str) for v in row.values()):
                raise _unusable(f"la riga {number} non si legge")
            call = row.get("call")
            if row.get("event") == "start" and set(row) == set(_START):
                limit = _amount(row["limit"])
                if limit and call not in opened and call not in closed:
                    if row["currency"] != self.currency:
                        known = row["currency"] if _CURRENCY.fullmatch(row["currency"]) else "un'altra valuta"
                        raise _unusable(f"è in {known} (riga {number}), ai.prices in {self.currency}. L'utente sceglie: tenere {known} e scrivere "
                                        f"prezzi e tetti in {known}; oppure rinominare il registro e togliere da ai.max_total_cost ciò che "
                                        "è già stato speso, convertito")
                    opened[call] = limit
                    continue
            elif row.get("event") == "end" and set(row) == set(_END) and call in opened:
                cost = _amount(row["cost"])
                if cost is not None:
                    del opened[call]
                    closed.add(call)
                    spent += cost
                    continue
            raise _unusable(f"la riga {number} non è una riga valida")
        return spent + sum(opened.values(), Decimal(0))

    def open(self, name: str, case: str, model: str, limit: Decimal, cap: Decimal) -> str | None:
        """Tiene da parte `limit` e restituisce l'identificativo della chiamata; `None` se supererebbe `cap`."""
        with self._locked():
            if self.total() + limit > cap:
                return None
            call = uuid.uuid4().hex
            self._append(_START, "start", call, name, case, model, self.currency, format(limit, "f"))
        return call

    def close(self, call: str, cost: Decimal) -> None:
        """Scrive quanto è costata davvero."""
        with self._locked():
            self._append(_END, "end", call, format(cost, "f"))

    @contextlib.contextmanager
    def _locked(self):
        try:
            with file_lock(self.path):
                yield
        except OSError:
            raise _unusable("non si scrive") from None

    def _append(self, keys: tuple[str, ...], event: str, *values: str) -> None:
        row = dict(zip(keys, (event, clock.iso(clock.now()), *values), strict=True))
        with open(self.path, "ab") as handle:
            handle.write((json.dumps(row) + "\n").encode("ascii"))
            handle.flush()
            os.fsync(handle.fileno())
