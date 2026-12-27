"""File YAML con più documenti, per pipeline e manifest: nodi (con le righe) e valori.

Stessi tetti di `options.parse` (di cui estende il lettore). In più una chiave ripetuta è un errore:
PyYAML tiene l'ultima in silenzio, e la prima potrebbe essere quella che la piattaforma legge."""
from collections.abc import Iterator
from pathlib import Path

import yaml

from avt import inputs, options
from avt.errors import AvtError
from avt.paths import rel_posix
from avt.redact import redact
from avt.text import clip
from avt.walk import bounded_walk

MAX_CHARS = 1024 * 1024  # una pipeline o un manifest scritti a mano: PyYAML è lento
MAX_WALK_ENTRIES = 20_000
MAX_FILES = 1000
MAX_TOTAL_BYTES = 10 * 1024 * 1024
SKIP_DIRS = {".git", ".terraform", ".team-memory", ".venv", "node_modules"}


class Reference(str):
    """Un `!reference` di GitLab: rimanda a un altro punto, forse di un altro file."""


class _Loader(options._Loader):
    pass


_Loader.add_constructor("!reference", lambda loader, node: Reference("!reference"))


def _fail(code: str, message: str) -> AvtError:
    return AvtError(code, message, status="fail")


def pairs(nodes: list[yaml.Node]) -> Iterator[yaml.MappingNode]:
    """Ogni mappa dei documenti, una volta sola anche se un alias la ripete."""
    seen: set[int] = set()
    stack = list(reversed(nodes))
    while stack:
        node = stack.pop()
        if id(node) in seen or isinstance(node, yaml.ScalarNode):
            continue
        seen.add(id(node))
        if isinstance(node, yaml.MappingNode):
            yield node
            stack += [child for pair in reversed(node.value) for child in reversed(pair)]
        else:
            stack += reversed(node.value)


def scalars(nodes: list[yaml.Node]) -> list[str]:
    """Ogni testo dei documenti, chiavi comprese, come sta nel file e qualunque sia la sua etichetta
    (`!!set`, `!!binary`): i valori costruiti possono averlo trasformato."""
    seen: set[int] = set()
    stack, out = list(nodes), []
    while stack:
        node = stack.pop()
        if id(node) in seen:
            continue
        seen.add(id(node))
        if isinstance(node, yaml.ScalarNode):
            out.append(node.value)
        else:
            stack += node.value if isinstance(node, yaml.SequenceNode) else [n for pair in node.value for n in pair]
    return out


def _contains_itself(nodes: list[yaml.Node]) -> bool:
    """Un alias dentro la propria àncora: YAML lo ammette, nessuna piattaforma lo usa."""
    active: set[int] = set()
    done: set[int] = set()
    stack = [(node, False) for node in nodes]
    while stack:
        node, leaving = stack.pop()
        if leaving:
            active.discard(id(node))
            done.add(id(node))
        elif id(node) in active:
            return True
        elif id(node) not in done and not isinstance(node, yaml.ScalarNode):
            active.add(id(node))
            stack.append((node, True))
            children = node.value if isinstance(node, yaml.SequenceNode) else [n for pair in node.value for n in pair]
            stack += [(child, False) for child in children]
    return False


def load(text: str, scan=None) -> tuple[list, object]:
    """(valori dei documenti, risultato di `scan(nodi)`). `scan` riceve i nodi prima che le chiavi di
    fusione (`<<`) li cambino. Documenti vuoti tolti. Errori: `INPUT_INVALID`, `INPUT_TOO_LARGE`; il
    messaggio non riporta il testo del file."""
    if len(text) > MAX_CHARS:
        raise _fail("INPUT_TOO_LARGE", f"Oltre {MAX_CHARS} caratteri: non viene letto")
    try:
        loader = _Loader(text)
        nodes = []
        while loader.check_node():
            nodes.append(loader.get_node())
        if _contains_itself(nodes):
            raise _fail("INPUT_INVALID", "Un alias contiene sé stesso")
        for node in pairs(nodes):
            seen = set()
            for key, _ in node.value:
                if not isinstance(key, yaml.ScalarNode) or key.tag.endswith(":merge"):
                    continue
                value = loader.construct_object(key)
                # il valore, non il testo: `1.1` e `1.10`, `yes` e `on`; e `1` e `'1'`, che per le piattaforme
                # sono lo stesso nome
                if value in seen or str(value) in seen:
                    raise _fail("INPUT_INVALID", f"Chiave ripetuta alla riga {key.start_mark.line + 1}: "
                                f"{clip(redact(key.value[:200]))}")
                seen |= {value, str(value)}
        found = scan(nodes) if scan else None
        values = [loader.construct_document(node) for node in nodes]
    except options.TooManyNodes:
        raise _fail("INPUT_TOO_LARGE", "Troppe voci (alias a cascata?)") from None
    except options.PARSE_ERRORS as exc:
        mark = getattr(exc, "problem_mark", None)
        raise _fail("INPUT_INVALID", "YAML non valido" + (f" alla riga {mark.line + 1}" if mark else "")) from None
    if options.count_nodes(values, options.MAX_NODES) > options.MAX_NODES:
        raise _fail("INPUT_TOO_LARGE", f"Oltre {options.MAX_NODES} nodi (alias a cascata?)")
    return [value for value in values if value is not None], found


def collect(root: Path, arg: str, accept, skipped, label: str = "--path") -> tuple[Path, dict[str, Path], bool]:
    """(radice, file, `arg` è un file). Di una cartella si prendono i file il cui percorso relativo passa
    `accept`; un file indicato per nome si prende sempre."""
    root, base = inputs.resolve(root, arg, kind="any", label=label, missing_code="INPUT_NOT_FOUND")
    if not base.is_dir():
        return root, {rel_posix(root, base): base}, True
    found, truncated = bounded_walk(root, base, accept=lambda name: True, max_entries=MAX_WALK_ENTRIES,
                                    skipped=skipped, skip_dir=lambda name: name in SKIP_DIRS)
    files, size = {}, 0
    for path, info in found:
        rel = rel_posix(root, path)
        if accept(rel):
            files[rel] = path
            size += info.st_size
    if truncated or len(files) > MAX_FILES or size > MAX_TOTAL_BYTES:
        raise _fail("INPUT_TOO_LARGE", f"{label}: oltre {MAX_WALK_ENTRIES} voci, {MAX_FILES} file o "
                    f"{MAX_TOTAL_BYTES} byte: indica una cartella più precisa")
    return root, files, False


def read(root: Path, rel: str) -> str:
    return inputs.read_text(root, rel, label="File", missing_code="INPUT_NOT_FOUND", errors="strict")[1]
