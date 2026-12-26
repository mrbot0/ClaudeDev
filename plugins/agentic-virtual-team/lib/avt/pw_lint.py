"""Lint dei test Playwright (K13 del piano 1C-4).

`lint` legge i file `*.spec.*` / `*.test.*` sotto un percorso della radice e segnala attese
fisse, selettori fragili, test senza asserzioni e titoli senza ID del requisito. Le espressioni
regolari non hanno quantificatori annidati ambigui e le stringhe si leggono con un tetto di
caratteri: il costo resta lineare anche con una riga di qualche MB."""

import re
from bisect import bisect_left, bisect_right
from pathlib import Path

from avt import inputs
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.requirements import MAX_INPUT_BYTES
from avt.result import Detail
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

# ---------------------------------------------------------------- tetti

MAX_WALK_FILES = 10_000  # voci (file e cartelle) visitate nella cartella dei test
MAX_TOTAL_BYTES = 50 * 1024 * 1024  # byte letti in tutto dal lint
_STRING_MAX = 500  # caratteri letti di un titolo o di un selettore

SKIP_DIRS = {"node_modules", "__pycache__"}

_TEST_NAME = re.compile(r"\.(?:spec|test)\.[A-Za-z0-9]+$")


def _string(prefix: str) -> re.Pattern:
    """`prefix` seguito da una stringa JS fra apici, virgolette o backtick, letta al massimo per
    `_STRING_MAX` caratteri; l'ultima alternativa prende l'apertura di una stringa non chiusa
    entro il tetto. Le due alternative interne iniziano con caratteri diversi: niente
    backtracking esponenziale."""
    n = _STRING_MAX
    return re.compile(
        prefix + r"\s*\(\s*(?:"
        r"'((?:[^'\\\n]|\\.){0," + str(n) + r"})'"
        r"|\"((?:[^\"\\\n]|\\.){0," + str(n) + r"})\""
        r"|`((?:[^`\\]|\\.){0," + str(n) + r"})`"
        r"|(['\"`]))", re.DOTALL)


_TEST = _string(r"(?<![\w.$])test(?:\.(only|skip|fixme|fail|slow))?")
_LOCATOR = _string(r"(?<![\w$])locator")
_EXPECT = re.compile(r"(?<![\w$])expect(?:\.\w+)?\s*\(")
_BOUNDARY = re.compile(r"(?<![\w.$])test\.(?:describe|beforeEach|afterEach|beforeAll|afterAll)"
                       r"(?:\.\w+)?\s*\(")
_FIXED_WAIT = re.compile(r"waitForTimeout\s*\(")
_REQ_ID = re.compile(r"(?:REQ|NFR)-\d", re.ASCII)
_CLASS = re.compile(r"\.[A-Za-z_-][\w-]*")
_XPATH_START = ("//", "(//", "xpath=", "..")
_NO_ASSERT_KINDS = {"skip", "fixme"}


# ---------------------------------------------------------------- lint

def _test_files(root: Path, base: Path, out: CappedDetails) -> list[tuple[Path, int]]:
    """File di test sotto `base`, senza seguire collegamenti, entro `MAX_WALK_FILES` voci."""
    if base.is_file():
        return [(base, base.stat().st_size)]
    found, truncated = bounded_walk(
        root, base, accept=lambda name: _TEST_NAME.search(name) is not None,
        max_entries=MAX_WALK_FILES, skipped=out,
        skip_dir=lambda name: name in SKIP_DIRS or name.startswith("."))
    if truncated:
        raise AvtError("INPUT_TOO_LARGE",
                       f"Oltre {MAX_WALK_FILES} voci sotto {clip(rel_posix(root, base))}: "
                       "indica una cartella piu precisa", status="fail")
    return [(path, info.st_size) for path, info in found]


def _read(path: Path) -> bytes | None:
    """Byte del file, al massimo `MAX_INPUT_BYTES`; None se illeggibile o piu lungo."""
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_INPUT_BYTES + 1)
    except OSError:
        return None
    return None if len(data) > MAX_INPUT_BYTES else data


def _literal(match: re.Match, first_group: int) -> str | None:
    """Contenuto della stringa catturata a partire dal gruppo `first_group` (apici, virgolette,
    backtick); None se non si chiude entro il tetto."""
    for group in range(first_group, first_group + 3):
        value = match.group(group)
        if value is not None:
            return value
    return None


def _fragile(selector: str) -> str | None:
    lowered = selector.lower()
    if "nth-child" in lowered or "nth-of-type" in lowered or ":nth(" in lowered:
        return "posizione nel DOM (nth)"
    if selector.lstrip().startswith(_XPATH_START):
        return "XPath"
    if len(_CLASS.findall(selector)) > 3:
        return "catena di piu di 3 classi"
    return None


def _lint_text(text: str, where: str, out: CappedDetails) -> int:
    """Rilievi di un file; restituisce il numero di test trovati."""
    starts = [0]
    pos = text.find("\n")
    while pos >= 0:
        starts.append(pos + 1)
        pos = text.find("\n", pos + 1)

    def at(index: int) -> str:
        return f"{where}:{bisect_right(starts, index)}"

    for match in _FIXED_WAIT.finditer(text):
        out.add(Detail("FIXED_WAIT", "warning",
                       "waitForTimeout(): attesa fissa, usa un'asserzione con attesa automatica",
                       at(match.start())))
    for match in _LOCATOR.finditer(text):
        selector = _literal(match, 1)
        if selector is None:
            continue
        reason = _fragile(selector)
        if reason:
            out.add(Detail("FRAGILE_SELECTOR", "warning",
                           f"Selettore fragile ({reason}): {clip(selector, 120)}; preferisci "
                           "getByRole, getByLabel, getByText o data-testid",
                           at(match.start())))
    tests = list(_TEST.finditer(text))
    boundaries = [m.start() for m in _BOUNDARY.finditer(text)]
    for i, match in enumerate(tests):
        kind = match.group(1)
        title = _literal(match, 2)
        shown = clip(title if title is not None else text[match.end():match.end() + 80], 80)
        if title is None or not _REQ_ID.search(title):
            out.add(Detail("MISSING_REQ_ID", "warning",
                           f"Il titolo del test non contiene un ID REQ-/NFR-: '{shown}'",
                           at(match.start())))
        if kind in _NO_ASSERT_KINDS:
            continue
        end = tests[i + 1].start() if i + 1 < len(tests) else len(text)
        after = bisect_left(boundaries, match.end())  # describe o hook dopo il test
        if after < len(boundaries):
            end = min(end, boundaries[after])
        if not _EXPECT.search(text, match.end(), end):
            out.add(Detail("NO_ASSERTION", "error",
                           f"Il test '{shown}' non contiene nessun expect(",
                           at(match.start())))
    return len(tests)


def lint(root: Path, arg: str) -> tuple[dict, list[Detail]]:
    """Lint dei test Playwright sotto `arg` (cartella o file dentro la radice)."""
    root, base = inputs.resolve(root, arg, kind="any", label="Percorso dei test",
                                missing_code="PATH_NOT_FOUND")
    out = CappedDetails()
    files = _test_files(root, base, out)
    total_bytes = tests = linted = 0
    for path, size in files:
        where = clip(rel_posix(root, path))
        if size > MAX_INPUT_BYTES:
            out.add(Detail("FILE_SKIPPED", "warning",
                           f"Oltre {MAX_INPUT_BYTES} byte: non viene letto", where))
            continue
        data = _read(path)
        if data is None:
            out.add(Detail("FILE_SKIPPED", "warning",
                           "Illeggibile o cambiato durante la lettura", where))
            continue
        total_bytes += len(data)  # i byte letti davvero, non la dimensione dichiarata
        if total_bytes > MAX_TOTAL_BYTES:
            raise AvtError("INPUT_TOO_LARGE",
                           f"Oltre {MAX_TOTAL_BYTES} byte di test sotto {clip(arg)}: indica "
                           "una cartella piu precisa", status="fail")
        linted += 1
        tests += _lint_text(data.decode("utf-8", errors="replace"), where, out)
    if not linted:  # S14: niente controllato -> not_run (lo decide lo script)
        out.add(Detail("NO_TEST_FILES", "warning",
                       f"Nessun file *.spec.* o *.test.* letto sotto {clip(arg)}", clip(arg)))
    return {"files": linted, "tests": tests}, out.result()


def lint_path(root: Path, arg: str) -> list[Detail]:
    return lint(root, arg)[1]
