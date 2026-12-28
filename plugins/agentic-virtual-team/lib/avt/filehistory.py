"""La storia in git di un file che decide un esito: set dei casi, soglie di un modello.

`read` dice quante volte è cambiato, anche con un altro nome. Di un file nato copiandone un altro conta anche la storia
dell'altro: una soglia si può abbassare anche così. `before` dice se il contenuto di oggi era già in un commit a un certo
istante. Una data di commit si può riscrivere: chi la usa come prova lo deve dichiarare."""
import re
from dataclasses import dataclass
from hashlib import new as new_hash
from pathlib import Path

from avt import commits
from avt.errors import AvtError
from avt.paths import rel_posix


@dataclass(frozen=True)
class History:
    commit: str  # l'ultimo che ha toccato il file
    date: str  # la sua data, ISO 8601
    changes: int  # quanti commit lo hanno toccato, compreso il primo
    modified: bool  # il file su disco è diverso da quello di HEAD


def read(root: Path, path: Path, text: str) -> History | str:
    """La storia di `path`, che contiene `text`, oppure perché non c'è. Si confronta il contenuto, perché
    `git status` si può far tacere per un singolo file. In un clone parziale la storia manca: `HISTORY_INCOMPLETE`."""
    rel = f"./{rel_posix(root, path)}"
    saved = commits.git(root, "cat-file", "blob", f"HEAD:{rel}")
    if saved.returncode != 0:
        return "il file non è in un commit, o la cartella non è un repository git"
    shallow = commits.git(root, "rev-parse", "--is-shallow-repository")
    if shallow.stdout.strip() != "false":
        raise AvtError("HISTORY_INCOMPLETE", "Il repository è un clone parziale (--depth): non si vede quando e quante volte il file "
                       "è cambiato. Scarica la storia intera con git fetch --unshallow", status="not_run")
    lines = [line for line in _ask(root, "--literal-pathspecs", "log", "--follow", "--format=%H %cI", "HEAD", "--", rel).split("\n") if line]
    if not lines:
        return "nessun commit contiene il file"
    commit, _, date = lines[0].partition(" ")
    plain = saved.stdout.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    return History(commit, date, len(lines), plain != text)


def _ask(root: Path, *args: str) -> str:
    """In un clone senza i contenuti (--filter) git non può seguire un file: non è una storia vuota."""
    run = commits.git(root, *args)
    if run.returncode != 0:
        raise AvtError("HISTORY_INCOMPLETE", f"git non legge tutta la storia: {commits.shown(run.stderr.strip())}. Valuta in un clone "
                       "completo, senza --depth né --filter", status="not_run")
    return run.stdout


# ---------------------------------------------------------------- com'era a un certo istante

_LOG = ("-c", "log.showRoot=true", "log", "-z", "-m", "--raw",  # -m: anche ciò che nasce in un merge
        "--no-abbrev", "--format=%x01%H %cI")
_COMMIT = re.compile(r"\x01([0-9a-f]+) (\S+)")
_CHANGE = re.compile(r"\n?:[0-7]+ [0-7]+ [0-9a-f]+ ([0-9a-f]+) ([A-Z])[0-9]*")
_MAX_HEADS, _MAX_SAME = 500, 20  # riga di comando, numero di comandi


@dataclass(frozen=True)
class Before:
    commit: str = ""  # l'ultimo commit che ha portato questo contenuto entro l'istante; vuoto se non ce n'è uno valido
    date: str = ""
    changed: bool = False  # è dimostrato che allora il file aveva un altro contenuto


def before(root: Path, path: Path, moment: int) -> Before:
    """Se il contenuto di `path` era già fissato a `moment` (secondi). Rebase, squash e rinomina cambiano commit e percorso, non il
    contenuto: lo si cerca ovunque, reflog compreso. Non basta che ci fosse stato: se allora HEAD ne aveva già un altro,
    si è tornati indietro dopo."""
    prefix = commits.git(root, "rev-parse", "--show-prefix")
    if prefix.returncode != 0:
        return Before()
    name = prefix.stdout.rstrip("\r\n") + rel_posix(root, path)
    ids = _ids(root, path.read_bytes())
    followed = commits.git(root, *_LOG, "--follow", "HEAD", "--", f":(top,literal){name}")  # senza commit fallisce: vale il nome di oggi
    names = dict.fromkeys([name, *(n for *_, old in _changes(followed.stdout) for n in old)])
    everything = (*_LOG, "--no-renames", "--all", "--reflog", "--full-history", f"--min-age={moment}")
    versions = [c for c in _changes(_ask(root, *everything, "--", *(f":(top,literal){n}" for n in names))) if set(c[2]) != {"0"}]
    same = [c for c in versions if c[2] in ids]
    if not same:  # con un nome che git non collega a quello di oggi
        same = [c for c in _changes(_ask(root, *everything, *(f"--find-object={i}" for i in ids))) if c[2] in ids]
    if not same:
        now = _blob(root, "HEAD", name)
        return Before(changed=bool(versions) or now is not None and now not in ids)
    heads = _heads(root, moment)
    if heads:
        then = _blob(root, heads[0], name)
        if then is None:  # allora aveva un altro nome
            known = [_blob(root, heads[0], n) for n in dict.fromkeys([*names, *(n for *_, old in same for n in old)])]
            then = next((blob for blob in known if blob in ids), next(filter(None, known), None))
        if then is not None and then not in ids and any(_reached(root, commit, heads) for commit, *_ in same[:_MAX_SAME]):
            return Before(changed=True)
    return Before(same[0][0], same[0][1])


def _ids(root: Path, raw: bytes) -> set[str]:
    """Come git chiama questo contenuto, con qualunque fine riga e con o senza BOM."""
    asked = commits.git(root, "rev-parse", "--show-object-format")
    kind = "sha256" if asked.stdout.strip() == "sha256" else "sha1"
    plain = raw.removeprefix(b"\xef\xbb\xbf").replace(b"\r\n", b"\n")
    forms = {raw, *(bom + text for bom in (b"", b"\xef\xbb\xbf") for text in (plain, plain.replace(b"\n", b"\r\n")))}
    return {new_hash(kind, b"blob %d\0" % len(form) + form, usedforsecurity=False).hexdigest() for form in forms}


def _changes(output: str) -> list[tuple[str, str, str, list[str]]]:
    """(commit, data, contenuto, nomi) di ogni file cambiato, dal commit più recente, dall'uscita di `_LOG`."""
    out, head, tokens = [], ("", ""), iter(output.split("\0"))
    for token in tokens:
        if match := _COMMIT.fullmatch(token):
            head = match[1], match[2]
        elif match := _CHANGE.fullmatch(token):
            out.append((*head, match[1], [next(tokens, "") for _ in range(2 if match[2] in "RC" else 1)]))
    return out


def _blob(root: Path, commit: str, name: str) -> str | None:
    run = commits.git(root, "rev-parse", "--verify", "--quiet", f"{commit}:{name}")
    return run.stdout.strip() if run.returncode == 0 else None


def _heads(root: Path, moment: int) -> list[str]:
    """Dove è stato HEAD fino a `moment`, dal più recente. Un clone fatto dopo non lo sa: vale l'ultimo commit della sua storia."""
    found = {}
    for line in commits.git(root, "log", "-g", "--format=%H %gd", "--date=unix", "HEAD").stdout.splitlines():
        commit, _, when = line.partition(" HEAD@{")
        if when[:-1].isdigit() and int(when[:-1]) <= moment:
            found[commit] = None
    return list(found)[:_MAX_HEADS] or commits.git(root, "rev-list", "-1", f"--min-age={moment}", "HEAD").stdout.split()


def _reached(root: Path, commit: str, heads: list[str]) -> bool:
    run = commits.git(root, "rev-list", "-1", commit, "--not", *heads)
    return run.returncode == 0 and not run.stdout.strip()
