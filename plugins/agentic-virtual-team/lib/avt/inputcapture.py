"""Da registrazioni JSONL a casi di prova senza segreti né dati personali (Q13 del piano 2E).

Ogni riga è `{"input": <testo o JSON>}`; ogni caso diventa un file. Si prepara tutto in memoria e si scrive
solo se, dopo la sostituzione, né `piiscan` né `redact` trovano più nulla. I valori veri non escono mai nei messaggi."""
import os
import re
from pathlib import Path

from avt import commits, inputs, normalize, piiscan
from avt.errors import AvtError
from avt.locking import atomic_write_text
from avt.redact import redact
from avt.result import Detail
from avt.text import CappedDetails, clip

MAX_CASES = 5000
MAX_KEYS = 100
MAX_KEY_CHARS = 60
OTHER_KEYS = "(altre chiavi)"
SECRET = "***"
_LOCAL_PART = re.compile(r"[\w.+%'’!#$*^`{|}~-]*\Z")
_HOST = re.compile(r"[\w.-]*")
_LOOKBACK = 320  # la parte prima della chiocciola è al massimo di 64 caratteri, qui anche codificati
# oltre ai nomi che conosce `redact`
_SECRET_NAME = re.compile(r"(?i)cookie|sess(?:ion)?[_-]?id|\Asid\Z|authorization|credential")
_PROBE = "a8f3e2b19c7d6e5f"
_LIST_NAME = re.compile(r"[\w.:$-]{1,64}")  # in una lista: un nome, non una frase
# il nome accanto al valore dentro un testo, anche tra virgolette o protette da `\\`
_NAMED_IN_TEXT = re.compile(r"""(?i)(?:cookie|sess(?:ion)?[_-]?id|\bsid|authorization|credential)"""
                            r"""(?:[\w-]{41}|[\w-]{0,40}[\\"']*\s*[:=]\s*[\\"']*[^\s"'*\\])""")
# parti dei nomi che `_is_secret_name` può riconoscere: evitano di provare ogni parola di un'uscita
_STEMS = re.compile(r"(?i)pass|pwd|secret|token|sig|key|pin|auth|cookie|sess|sid|credential|ordine")
_KEY_BLOCK = "PRIVATE KEY-----"
_WORD = re.compile(r"[\w.$-]+")
# dopo il nome, sulla stessa riga, comincia e finisce un valore semplice
_VALUE_HERE = re.compile(r"""[\\"']*[ \t]*[:=][ \t]*(?:\\?"[^"\n]*"|'[^'\n]*'|[^\s"'\[{|>\\&*])""")
_COVERED = re.compile(r"""[\\"']*[ \t]*[:=][ \t]*[\\"']*\*\*\*""")
MAX_NAMES = 200
MAX_SCAN = 1_000_000
MAX_VISIBLE = 100_000
NOT_SHOWN = "(può contenere un segreto: non mostrato)"
_NAME_FIELDS, _VALUE_FIELDS = ("name", "key", "header", "nome", "chiave"), ("value", "valore")
_LABELS = {"iban": "IBAN", "tax_code": "CF", "card": "CARTA", "phone": "TEL"}


class Anonymizer:
    """Lo stesso valore ha lo stesso segnaposto in tutta la registrazione."""

    def __init__(self) -> None:
        self.placeholders: dict[tuple[str, str], int] = {}
        self.per_kind: dict[str, int] = {}
        self.secrets = 0
        self.keys: dict[str, int] = {}  # nomi delle chiavi il cui valore è stato coperto
        self._sensitive: dict[str, bool] = {}

    def _number(self, kind: str, value: str) -> int:
        key = (kind, value)
        if key not in self.placeholders:
            self.per_kind[kind] = self.per_kind.get(kind, 0) + 1
            self.placeholders[key] = self.per_kind[kind]
        return self.placeholders[key]

    def _personal(self, text: str) -> str:
        out, at = [], 0
        for start, end, kind in piiscan.find(text):
            if kind == "email":  # `find` indica solo la chiocciola
                low = max(at, start - _LOOKBACK)
                start = low + _LOCAL_PART.search(text[low:start]).start()
                end = _HOST.match(text, end).end()
            if start < at:
                continue
            value, number = text[start:end], self._number(kind, text[start:end])
            out += [text[at:start], f"persona{number}@anonimo.example" if kind == "email"
                    else f"{_LABELS[kind]}-{number}"]
            at = start + len(value)
        return "".join(out) + text[at:]

    def text(self, value: str) -> str:
        clean = _stable(value)
        self.secrets += clean != value
        return self._personal(clean)

    def _cover(self, key: str) -> None:
        self.secrets += 1
        name = clip(self._personal(_stable(key)), MAX_KEY_CHARS)
        if name not in self.keys and len(self.keys) >= MAX_KEYS:
            name = OTHER_KEYS
        self.keys[name] = self.keys.get(name, 0) + 1

    def _is_secret_name(self, key: str) -> bool:
        """`redact` riconosce i segreti dal nome che li precede: qui il nome è la chiave."""
        if key not in self._sensitive:
            name = key[-100:]
            probe = f"{name}=Valore1\n{name}: {_PROBE}\n{name}: a={_PROBE}\n{name}: 12345"
            self._sensitive[key] = bool(_SECRET_NAME.search(name)) or redact(probe) != probe
        return self._sensitive[key]

    def children(self, node, secret: str | None = None):
        """(chiave o indice, valore, nome che lo rende un segreto o `None`) per ogni elemento di `node`."""
        if isinstance(node, dict):
            # `{"name": "Cookie", "value": "..."}`: la forma delle intestazioni HTTP registrate
            paired = next((v for k, v in node.items() if isinstance(v, str) and k.lower() in _NAME_FIELDS
                           and self._is_secret_name(v)), None)
            for key, value in node.items():
                cover = secret
                if cover is None and self._is_secret_name(key):
                    cover = key
                if cover is None and key.lower() in _VALUE_FIELDS:
                    cover = paired
                yield key, value, cover
        elif isinstance(node, list):
            if secret is None and any(isinstance(v, str) and _KEY_BLOCK in v for v in node):
                secret = "chiave privata"  # una riga per elemento
            before = None  # `["Cookie", "..."]`: il nome precede il valore, in coppia o in fila
            for i, value in enumerate(node):
                yield i, value, secret if before is None else before
                named = secret is None and before is None and _list_name(value) and self._is_secret_name(value)
                before = value if named else None

    def tree(self, node, secret: str | None = None):
        """`node` ripulito; `secret` è il nome della chiave che lo rende un segreto."""
        if isinstance(node, dict):
            out = {}
            for key, value, cover in self.children(node, secret):
                name = self.text(key)
                if name in out:
                    raise ValueError("due chiavi diventano uguali dopo la sostituzione")
                out[name] = self.tree(value, cover)
            return out
        if isinstance(node, list):
            return [self.tree(value, cover) for _, value, cover in self.children(node, secret)]
        if isinstance(node, str):
            if secret is not None and node:
                self._cover(secret)
                return SECRET
            return self.string(node)
        if isinstance(node, normalize.Number):
            if secret is not None:
                self._cover(secret)
                return normalize.Number("0")
            if piiscan.find(node.text.partition(".")[0]):  # il tipo resta un numero
                return normalize.Number(str(100_000 + self._number("numero", node.text)))
        return node

    def string(self, value: str) -> str:
        """Un testo che contiene JSON si ripulisce come JSON, altrimenti smetterebbe di esserlo."""
        node = _json_inside(value)
        if node is not None:
            before = normalize.dump(node)
            after = normalize.dump(self.tree(node))
            return value if after == before else after
        return self.text(value)

    def leftovers(self, node, name: str = ""):
        """`node` senza i segreti che il controllo finale trova ancora: `***` al posto del pezzo, o di tutto il testo."""
        if isinstance(node, dict):
            return {key: self.leftovers(value, key) for key, value in node.items()}
        if isinstance(node, list):
            out: list = []
            for item in node:
                out.append(self.leftovers(item, _name_before(out, name)))
            return out
        if not isinstance(node, str) or not _secret_left(node, name):
            return node
        inner = _json_inside(node)
        if inner is not None:
            return normalize.dump(self.leftovers(inner, name))
        if name:
            self._cover(name)
        else:
            self.secrets += 1
        clean = _stable(node)  # se basta, si copre solo il pezzo
        return SECRET if _secret_left(clean, name) else clean


def _list_name(value) -> bool:
    return isinstance(value, str) and _LIST_NAME.fullmatch(value) is not None


def _name_before(items: list, name: str) -> str:
    """Il nome del prossimo elemento di una lista: quello della lista, o il testo che lo precede."""
    return name or (items[-1] if items and _list_name(items[-1]) else "")


def visible(text: str) -> str:
    """`text`, un valore o una riga di uscita, senza ciò che il nome accanto dice segreto."""
    if len(text) > MAX_VISIBLE:
        return "(troppo lungo: non mostrato)"
    cleaner = Anonymizer()
    try:
        clean = cleaner.tree(normalize.parse_json(text))
        if cleaner.keys:
            text = normalize.dump(clean)
        if any(may_hide_secret(leaf) for leaf in _texts(clean)):
            return NOT_SHOWN
    except (ValueError, RecursionError):  # non è JSON, o non si può riscrivere
        pass
    text = redact(text)
    return NOT_SHOWN if _NAMED_IN_TEXT.search(text) else text


def _texts(node):
    """I testi in un albero JSON, anche dentro un testo che è JSON a sua volta."""
    if isinstance(node, (dict, list)):
        for child in node.values() if isinstance(node, dict) else node:
            yield from _texts(child)
    elif isinstance(node, str):
        inner = _json_inside(node)
        if inner is None:
            yield node
        else:
            yield from _texts(inner)


def may_hide_secret(text: str) -> bool:
    """`text`, che non è JSON, nomina un segreto il cui valore può stare altrove: su un'altra riga, in una lista, in
    una tabella. Falso se accanto a ogni nome c'è un valore semplice, e `redact` lo copre."""
    if _KEY_BLOCK in text:
        return True  # le righe del blocco, da sole, non hanno nulla che le faccia riconoscere
    if not _STEMS.search(text):
        return False
    words = {m.group() for m in _WORD.finditer(text) if _STEMS.search(m.group())}
    if len(words) > MAX_NAMES or len(text) > MAX_SCAN:
        return True
    cleaner = Anonymizer()
    names = {word for word in words if cleaner._is_secret_name(word)}
    if not names or ("\n" not in text.strip() and not any(c in text for c in ("{", "[", "<", '"', "('"))):
        return False  # una riga di sola prosa la pulisce già `visible`
    return any(m.group() in names and not rest.match(where, m.end())
               for where, rest in ((text, _VALUE_HERE), (redact(text), _COVERED)) for m in _WORD.finditer(where))


def _stable(value: str) -> str:
    """`redact` finché non trova più nulla: una sostituzione può scoprire un altro segreto."""
    for _ in range(5):
        clean = redact(value)
        if clean == value:
            break
        value = clean
    return value


def _not_ignored(root: Path, path: Path, shown: str) -> list[Detail]:
    """L'avviso se git metterebbe `path` in un commit. Senza git, o fuori da un repository, non c'è nulla da dire."""
    try:
        asked = commits.git(root, "check-ignore", "-q", "--", str(path))
        tracked = asked.returncode == 1 and commits.git(root, "ls-files", "--", str(path)).stdout.strip()
    except AvtError:
        return []
    if asked.returncode != 1:
        return []
    advice = ("è già tra i file che git segue, e `.gitignore` non basta: toglilo con `git rm -r --cached`, che lascia i "
              "file dove sono, poi aggiungilo a `.gitignore`") if tracked else (
        "git non lo ignora: un `git add -A` lo mette in un commit. Aggiungilo a `.gitignore` prima di continuare")
    return [Detail("FOLDER_NOT_IGNORED", "warning", advice, clip(shown))]


def _json_inside(value: str):
    """Il JSON contenuto in un testo, `None` se non c'è."""
    if value.lstrip()[:1] in ("{", "["):
        try:
            return normalize.parse_json(value)
        except ValueError:
            pass
    return None


def _secret_left(node, name: str = "") -> bool:
    """Controllo finale, indipendente dalla sostituzione: `redact` riconosce ancora un segreto, da solo o
    accanto al nome della chiave che lo contiene."""
    if isinstance(node, dict):
        return any(redact(key) != key or _secret_left(value, key) for key, value in node.items())
    if isinstance(node, list):
        return any(_secret_left(item, _name_before(node[max(i - 1, 0):i], name)) for i, item in enumerate(node))
    if not isinstance(node, str) or node in ("", SECRET):
        return False
    inner = _json_inside(node)
    if inner is not None:
        return _secret_left(inner, name)
    probe = node
    if name and "://" not in name:  # unito al valore, un indirizzo con una chiocciola sembra avere credenziali
        name = name[-100:]
        probe = f"{node}\n{name}: {node}\n{name}={node}"
    return redact(probe) != probe


def _records(text: str):
    """(numero di riga, valore di `input`, altri campi)."""
    for number, line in enumerate(text.split("\n"), 1):
        if not line.strip():
            continue
        try:
            record = normalize.parse_json(line)
        except ValueError:
            raise AvtError("INPUT_INVALID", f"Riga {number}: non è JSON, o ripete una chiave", status="fail") from None
        if not isinstance(record, dict) or "input" not in record:
            raise AvtError("INPUT_INVALID", f"Riga {number}: serve un oggetto con il campo `input`", status="fail")
        yield number, record["input"], set(record) - {"input"}


def _target(root: Path, out: str) -> Path:
    base, folder = inputs.locate(root, out, label="Cartella dei casi")
    if folder == base:
        raise AvtError("INPUT_OUTSIDE_ROOT", "Cartella dei casi: serve una cartella dentro la radice", status="fail")
    try:
        _, folder = inputs.resolve(root, out, kind="any", label="Cartella dei casi", missing_code="PATH_NOT_FOUND")
    except AvtError as exc:
        if exc.code != "PATH_NOT_FOUND":
            raise
        return folder
    if not folder.is_dir() or any(os.scandir(folder)):
        raise AvtError("OUTPUT_EXISTS", f"{clip(out)} esiste già e non è una cartella vuota", status="fail")
    return folder


def capture(root: Path, source: str, out: str) -> tuple[str, dict, list[Detail]]:
    """(stato, conti, rilievi). Scrive i casi in `out` solo con esito `pass`."""
    recording, text = inputs.read_text(root, source, label="Registrazione", missing_code="INPUT_NOT_FOUND",
                                       errors="strict")
    folder = _target(root, out)
    details = CappedDetails()
    details.extend([*_not_ignored(root, recording, source), *_not_ignored(root, folder / "case-0001.txt", out)])
    cleaner = Anonymizer()
    cases: dict[str, str] = {}  # contenuto -> estensione: due casi uguali non provano di più
    records, blocked, ignored = 0, 0, False
    for number, value, others in _records(text):
        records += 1
        ignored |= bool(others)
        if records > MAX_CASES:
            raise AvtError("INPUT_TOO_LARGE", f"Oltre {MAX_CASES} registrazioni: dividi il file", status="fail")
        try:
            plain = isinstance(value, str)
            clean = cleaner.leftovers(cleaner.string(value) if plain else cleaner.tree(value))
            content = clean if plain else normalize.dump(clean)
            content.encode("utf-8")
            left = _secret_left(clean)
        except (ValueError, RecursionError):  # anche un surrogato isolato (UnicodeEncodeError)
            raise AvtError("INPUT_INVALID", f"Riga {number}: contenuto che non si può ripulire e riscrivere",
                           status="fail") from None
        if left or piiscan.find(content):
            blocked += 1
            what = "segreti" if left else "dati personali"
            details.add(Detail("PII_NOT_REMOVED", "error", f"Restano {what} dopo la sostituzione: nessun caso "
                               "è stato scritto", f"riga {number}"))
        cases.setdefault(content, "txt" if plain else "json")
    extra = {"records": records, "cases": 0, "duplicates": records - len(cases), "secrets": cleaner.secrets,
             "secret_keys": dict(sorted(cleaner.keys.items())),
             "personal_data": dict(sorted(cleaner.per_kind.items()))}
    if blocked:
        return "fail", extra, details.result()
    if not cases:
        details.add(Detail("NO_FILES", "warning", "La registrazione non contiene casi"))
        return "not_run", extra, details.result()
    folder.mkdir(parents=True, exist_ok=True)
    for i, (content, extension) in enumerate(cases.items(), 1):
        atomic_write_text(folder / f"case-{i:04d}.{extension}", content)
    extra["cases"] = len(cases)
    details.add(Detail("NAMES_NOT_CHECKED", "warning", "Nomi di persona, indirizzi, date di nascita, testo "
                       "codificato (per esempio base64) e segreti senza un nome accanto non si riconoscono: leggi i casi prima di usarli"))
    if ignored:
        details.add(Detail("FIELDS_IGNORED", "info", "Letto solo il campo `input`: gli altri campi non sono nei casi"))
    return "pass", extra, details.result()
