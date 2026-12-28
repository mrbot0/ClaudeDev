"""Configurazione dei server come codice: lint e prova di Ansible e PowerShell DSC (S16 del piano 2F).

Nessuna modalità che applica. `check` si collega ai server dichiarati in `onprem` di project.yaml e chiede che
cosa cambierebbe: `ansible-playbook --check`, `Test-DscConfiguration`. Il comando lo costruiamo noi, senza opzioni
del progetto. Anche in prova gira codice del progetto, qui e sui server (lookup, plugin, `check_mode: false`,
`TestScript`): quale, da fuori non si può dire. Perciò serve sempre un'`action` approvata con la riga esatta e
l'impronta della cartella e del comando; ciò che si legge nei file è un aiuto per chi approva, non una prova che
basti. A prova riuscita l'uscita contiene il comando per applicare, come testo: lo lancia chi ha il sì per farlo.

Le uscite dei due strumenti contengono valori e segreti: non se ne riporta mai il testo. Si leggono i conteggi, i
nomi dei server, e il nome di un compito solo se è scritto tale e quale nei file. La domanda si copia nella memoria
del progetto: un nome che può spezzare la riga si rifiuta, e un server si nomina solo se ne ha la forma."""
import hashlib
import ipaddress
import json
import os
import posixpath
import re
import shlex
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml

from avt import approvals, checks, flows, inputs, options, plainsecrets, tools, yamldocs
from avt.checks_target import looks_like_production, read_endpoint
from avt.errors import AvtError
from avt.migrations import production_envs
from avt.paths import rel_posix
from avt.redact import redact
from avt.result import Detail
from avt.terraform import _maybe_production
from avt.text import CappedDetails, clip
from avt.walk import bounded_walk

TIMEOUT_S = 900.0
TOOLS = ("ansible", "dsc")
_KEYS = {"ansible": {"folder", "playbook", "inventory"}, "dsc": {"folder"}}
MAX_WALK_ENTRIES = 50_000
MAX_FILES = 2000
MAX_TOTAL_BYTES = 10 * 1024 * 1024   # testo esaminato
MAX_HASHED_BYTES = 200 * 1024 * 1024  # contenuto della cartella nell'impronta
MAX_SHOWN_HOSTS = 20

_YAML = (".yml", ".yaml", ".json")
_SETTINGS = (".cfg", ".ini", ".conf", ".j2", ".env")
_POWERSHELL = (".ps1", ".psm1", ".psd1")
_VAULT = "$ANSIBLE_VAULT;"
_TRUE = {"true", "yes", "on", "y", "1"}
_NO_HOST_KEY = re.compile(r"^[ \t]*host_key_checking[ \t]*=[ \t]*(?:false|no|off|0)[ \t]*$"
                          r"|StrictHostKeyChecking[ =]no\b", re.I | re.M)
_ADDRESS = re.compile(r"\bansible_(?:ssh_)?host[ \t]*=[ \t]*(\S+)")
_HOST_FILE = re.compile(r"(?:.*/)?(?:host|group)_vars/.+")
_ADDRESS_KEYS = ("ansible_host", "ansible_ssh_host")

# un server: nome DNS o alias, con gli intervalli di Ansible; gli indirizzi IPv6 a parte
_HOST = re.compile(r"(?![.-])(?:[a-z0-9_.-]|\[[a-z0-9]+:[a-z0-9]+(?::\d+)?\])+")
_SECTION = re.compile(r"\[[\w.-]+(?::(vars|children|hosts))?\]\s*(?:[#;].*)?")
_ROW = re.compile(r"""(\S+)(?:\s+[\w.-]+=(?:"[^"]*"|'[^']*'|[^\s"'])*)*\s*(?:#.*)?""")
_ELSEWHERE = re.compile(r"\b(?:delegate_to|add_host|local_action)\b")  # compiti che vanno su altri server
# ciò che esce dalla cartella: nelle inclusioni si rifiuta, altrove si segnala
_INCLUSION = re.compile(r"(?:ansible\.(?:builtin|legacy)\.)?(?:(?:import|include)_\w+|include|roles)")
_FILE_KEY = re.compile(r"role|name|file|dir|\w+_from")  # le altre voci di un ruolo sono parametri
_GIT = r"(?<![\w.-])\.git(?![\w.-])"  # la cartella, non `.gitignore` né `progetto.git`
_PARENT = re.compile(r"""(?<![\w.])\.\.(?=[\\/\s"':,;)\]}]|$)|""" + _GIT, re.I)
_ABSOLUTE = re.compile(r"""(?:^|[\s"'=:,(\[{])(?:~?/[\w.~-]|~\\|[A-Za-z]:[\\/](?![\\/]))""")
_VARIABLE = re.compile(r"[A-Za-z_][\w.-]{0,79}")

# le sole variabili di Ansible che restano: dicono con quali credenziali, non che cosa fare
_KEPT = {"ANSIBLE_VAULT_PASSWORD_FILE", "ANSIBLE_VAULT_IDENTITY_LIST", "ANSIBLE_REMOTE_USER", "ANSIBLE_HOME",
         "ANSIBLE_PRIVATE_KEY_FILE", "ANSIBLE_BECOME_PASSWORD_FILE", "ANSIBLE_CONNECTION_PASSWORD_FILE"}
_FORCED = {"ANSIBLE_STDOUT_CALLBACK": "default", "ANSIBLE_CALLBACKS_ENABLED": "", "ANSIBLE_CHECK_MODE_MARKERS": "1",
           "ANSIBLE_NOCOLOR": "1", "ANSIBLE_DIFF_ALWAYS": "False", "ANSIBLE_DISPLAY_ARGS_TO_STDOUT": "False",
           "ANSIBLE_RETRY_FILES_ENABLED": "False", "ANSIBLE_LOG_PATH": os.devnull,
           "PYTHONDONTWRITEBYTECODE": "1"}  # `__pycache__` nella cartella cambierebbe l'impronta
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_DRY_RUN = re.compile(r"^DRY RUN \*+\s*$", re.M)
_RECAP = re.compile(r"(\S+)\s+: ok=(\d+)\s+changed=(\d+)\s+unreachable=(\d+)\s+failed=(\d+)"
                    r"(?:\s+skipped=(\d+))?(?:\s+rescued=(\d+))?(?:\s+ignored=(\d+))?\s*")
_BANNER = re.compile(r"(?:TASK|RUNNING HANDLER) \[(.*?)\](?: \[CHECK MODE\])? \*+\s*")
_FATAL = re.compile(r"(?:fatal|failed): \[([^\]\s]+)")
_RULE = re.compile(r"[A-Za-z][\w\[\]-]{0,99}")

# Testi fissi: il percorso arriva dall'ambiente, mai dentro il comando. Senza `-Settings`, Invoke-ScriptAnalyzer cerca
# `PSScriptAnalyzerSettings.psd1` accanto ai file, che può caricare regole proprie, cioè codice
# (https://learn.microsoft.com/powershell/utility-modules/psscriptanalyzer/using-scriptanalyzer, "Implicit search").
_DSC_CHECK = """$ErrorActionPreference = 'SilentlyContinue'; [Console]::OutputEncoding = [Text.Encoding]::UTF8
$found = @(Test-DscConfiguration -Path $env:AVT_DSC_PATH -ErrorVariable problems)
$rows = @($found | Where-Object { $_ } | ForEach-Object { @{ computer = [string]$_.PSComputerName
  ok = [bool]$_.InDesiredState; not = @($_.ResourcesNotInDesiredState | ForEach-Object { [string]$_.ResourceId }) } })
ConvertTo-Json -InputObject @{ results = $rows; errors = @($problems).Count } -Depth 5 -Compress"""
_DSC_LINT = """$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = [Text.Encoding]::UTF8
if (-not (Get-Module -ListAvailable PSScriptAnalyzer)) { '"assente"'; exit 0 }
$found = @(Invoke-ScriptAnalyzer -Path $env:AVT_DSC_PATH -Recurse -Severity ParseError,Error,Warning `
  -Settings @{ IncludeDefaultRules = $true })
$rows = @($found | ForEach-Object { @{ rule = [string]$_.RuleName; severity = [string]$_.Severity
  path = [string]$_.ScriptPath; line = [int]$_.Line } })
ConvertTo-Json -InputObject $rows -Depth 3 -Compress"""


_NOT_COMPLETE = Detail("CHECK_MODE_BYPASS", "warning", "Ciò che gira davvero anche in prova si riconosce solo in "
                       "parte: l'elenco dei rilievi non è completo")


class _Stop(Exception):
    """Lo strumento non dà una risposta utilizzabile: stato e rilievo già decisi."""

    def __init__(self, status: str, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.detail = Detail(code, "error" if status == "error" else "warning", message)


def _flat(text: str) -> str:
    """Su una riga sola: ciò che si approva è una riga, e nessun dato ne deve poter aggiungere un'altra."""
    return "".join(c if c.isprintable() else " " for c in text)


def _one_line(details: list[Detail]) -> list[Detail]:
    return [replace(d, message=_flat(d.message), where=d.where and _flat(d.where)) for d in details]


# ---------------------------------------------------------------- che cosa è dichiarato

@dataclass
class _Target:
    """La voce di un ambiente in `onprem.<strumento>`."""
    root: Path
    tool: str
    env: str
    folder: Path
    rel: str
    playbook: str = ""
    inventory: str = ""

    def names(self) -> str:
        return " ".join([self.tool, *([f"{self.rel}/{self.playbook}", f"{self.rel}/{self.inventory}"]
                                      if self.tool == "ansible" else [self.rel])])


def _entries(project: dict, tool: str) -> dict:
    """`onprem.<strumento>`, controllato per intero: una voce sbagliata non si ignora."""
    section = project.get("onprem")
    if section is None:
        return {}
    if not isinstance(section, dict) or not set(section) <= set(TOOLS):
        raise AvtError("CONFIG_INVALID", "onprem: ammessi solo ansible e dsc")
    entries = section.get(tool)
    if entries is None:
        return {}
    keys = _KEYS[tool]
    if not isinstance(entries, dict) or not all(
            isinstance(entry, dict) and set(entry) == keys and all(isinstance(v, str) and v for v in entry.values())
            for entry in entries.values()):
        raise AvtError("CONFIG_INVALID", f"onprem.{tool}: per ogni ambiente servono solo {', '.join(sorted(keys))}")
    if not all(isinstance(text, str) and text.isprintable()
               for env, entry in entries.items() for text in (env, *entry.values())):
        raise AvtError("CONFIG_INVALID", f"onprem.{tool}: un nome o un percorso ha a capo o caratteri non stampabili")
    return entries


def _undeclared(tool: str, env: str) -> Detail:
    return Detail("NO_CHECKS_CONFIGURED", "warning", f"onprem.{tool} non dichiara {clip(env)} in project.yaml")


def _target(root: Path, tool: str, env: str, entry: dict) -> _Target:
    label = f"onprem.{tool}.{clip(env)}"
    base, folder = inputs.resolve(root, entry["folder"], kind="dir", label=label, missing_code="PATH_NOT_FOUND")
    target = _Target(base, tool, env, folder, rel_posix(base, folder))
    if tool == "ansible":
        # una virgola farebbe dell'inventario un elenco di server, un trattino iniziale un'opzione
        if (not entry["playbook"].lower().endswith((".yml", ".yaml")) or "," in entry["inventory"]
                or entry["playbook"].startswith("-") or entry["inventory"].startswith("-")):
            raise AvtError("CONFIG_INVALID", f"{label}: `playbook` è un file .yml, `inventory` un file o una cartella; "
                           "niente opzioni né elenchi con la virgola")
        for name, kind in (("playbook", "file"), ("inventory", "any")):
            inner, path = inputs.resolve(folder, entry[name], kind=kind, label=f"{label}.{name}",
                                         missing_code="PATH_NOT_FOUND")
            setattr(target, name, rel_posix(inner, path))
    if any(_in_git(path) for path in (target.rel, target.playbook, target.inventory)):
        raise AvtError("CONFIG_INVALID", f"{label}: niente percorsi dentro `.git`, che non entra nell'impronta")
    return target


def _in_git(path: str) -> bool:
    return ".git" in path.casefold().split("/")


# ---------------------------------------------------------------- i file della cartella

@dataclass
class _Scan:
    """Ciò che si legge nei file, senza lanciare niente."""
    files: int = 0
    names: set[str] = field(default_factory=set)  # nomi dei compiti, com'è scritto nei file
    details: CappedDetails = field(default_factory=CappedDetails)
    incomplete: bool = False  # un file era da esaminare e non si è potuto
    hosts: set[str] = field(default_factory=set)  # nomi dell'inventario
    addresses: set[str] = field(default_factory=set)
    sure: bool = True  # sono tutti i server
    unread: list[str] = field(default_factory=list)  # file dell'inventario non letti come elenco di server
    escapes: CappedDetails = field(default_factory=CappedDetails)  # inclusioni che escono dalla cartella
    sealed: list[str] = field(default_factory=list)  # file cifrati per intero
    parents: list[str] = field(default_factory=list)  # il primo altro percorso con `..` di ogni file
    absolute: list[str] = field(default_factory=list)  # il primo percorso assoluto di ogni file

    def servers(self) -> tuple[set[str], bool]:
        names = self.hosts | self.addresses
        return names, bool(self.hosts) and self.sure and not self.incomplete and not any("[" in n for n in names)

    def notes(self) -> list[Detail]:
        """Ciò che la domanda deve dire oltre ai rilievi: file non letti e percorsi che escono dalla cartella."""
        def note(what: str, why: str, places: list[str]) -> Detail:
            more = f" e altri {len(places) - MAX_SHOWN_HOSTS}" if len(places) > MAX_SHOWN_HOSTS else ""
            return Detail("FILE_SKIPPED", "warning", f"{what} in {len(places)} file: {why}. Il primo di ogni file: "
                          + ", ".join(clip(where, 120) for where in places[:MAX_SHOWN_HOSTS]) + more, clip(places[0]))

        out = [Detail("FILE_SKIPPED", "warning", "File dell'inventario o delle variabili non letto: può "
                      "nominare altri server", clip(where)) for where in self.unread]
        if self.sealed:
            out.append(Detail("FILE_SKIPPED", "warning", f"File cifrati, {len(self.sealed)}: possono cambiare i server a "
                              "cui ci si collega. " + ", ".join(clip(w, 120) for w in self.sealed[:MAX_SHOWN_HOSTS])
                              + (" e altri" if len(self.sealed) > MAX_SHOWN_HOSTS else ""), clip(self.sealed[0])))
        if self.parents:
            out.append(note("Percorsi con `..` o dentro `.git`", "se uno porta fuori dalla cartella, o in `.git`, l'impronta non lo copre",
                            self.parents))
        if self.absolute:
            out.append(note("Percorsi assoluti", "di solito sono dei server, ma se uno è di questa macchina l'impronta "
                            "non lo copre", self.absolute))
        return out


def _decoded(root: Path, rel: str) -> str:
    """Il testo di un file; PowerShell scrive i MOF, e a volte gli script, in UTF-16."""
    text = inputs.read_text(root, rel, label="File", missing_code="INPUT_NOT_FOUND", errors="surrogateescape",
                            raw_newlines=True)[1]
    raw = text.encode("utf-8", "surrogateescape")
    text = raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8", "replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _nodes(text: str) -> list[yaml.Node]:
    """I nodi dei documenti, senza costruire i valori: le etichette di Ansible (`!vault`) non danno errore."""
    loader, nodes = yamldocs._Loader(text), []
    while loader.check_node():
        nodes.append(loader.get_node())
    if yamldocs._contains_itself(nodes):
        raise yaml.YAMLError("alias dentro sé stesso")
    return nodes


def _scan(target: _Target) -> _Scan:
    scan, root, prefix = _Scan(), target.root, target.rel + "/"
    installed: list[str] = []

    def skip_dir(name: str) -> bool:
        if name in ("ansible_collections", ".venv", ".ansible"):
            installed.append(name)
            return True
        return name == ".git"

    found, truncated = bounded_walk(root, target.folder, accept=lambda name: True, max_entries=MAX_WALK_ENTRIES,
                                    skipped=scan.details, skip_dir=skip_dir)
    wanted = []
    for path, info in found:
        rel = rel_posix(root, path)[len(prefix):]
        if not rel.isprintable():
            raise AvtError("INPUT_INVALID", f"{clip(target.rel)}: il nome di un file ha a capo o caratteri non "
                           f"stampabili: {clip(ascii(rel))}", status="fail")
        suffix = path.suffix.lower()
        if target.tool == "dsc":
            take = suffix in (".mof", *_POWERSHELL)
        else:
            take = (suffix in (*_YAML, *_SETTINGS) or bool(_HOST_FILE.fullmatch(rel))
                    or _inside(target, rel) is not None)
        if take:
            wanted.append((rel, info.st_size))
    if truncated or len(wanted) > MAX_FILES or sum(size for _, size in wanted) > MAX_TOTAL_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"onprem: oltre {MAX_WALK_ENTRIES} voci, {MAX_FILES} file o "
                       f"{MAX_TOTAL_BYTES} byte di configurazione nella cartella", status="fail")
    if installed:
        scan.sure = False
        scan.details.add(Detail("FILE_SKIPPED", "warning", "Collezioni o ambienti installati nella cartella: non "
                                "esaminati", clip(target.rel)))
    scan.files = len(wanted)
    for rel, _ in wanted:
        text = _decoded(root, prefix + rel)
        if target.tool == "dsc":
            _judge_dsc(scan, prefix + rel, text)
        else:
            _judge_ansible(scan, target, rel, text)
    return scan


def _inside(target: _Target, rel: str) -> str | None:
    """Il percorso dentro l'inventario (`""` se è un file solo), `None` se è altrove."""
    if rel == target.inventory:
        return ""
    return rel[len(target.inventory) + 1:] if rel.startswith(target.inventory + "/") else None


def _line(text: str, at: int) -> int:
    return text.count("\n", 0, at) + 1


def _judge_ansible(scan: _Scan, target: _Target, rel: str, text: str) -> None:
    where, is_yaml = f"{target.rel}/{rel}", rel.lower().endswith(_YAML)
    inside, variables = _inside(target, rel), bool(_HOST_FILE.fullmatch(rel))
    listing = inside is not None and not variables  # un elenco di server

    def add(code: str, severity: str, message: str, line: int) -> None:
        scan.details.add(Detail(code, severity, message, clip(f"{where}:{line}")))

    def unread() -> None:
        """Non è un elenco di server o di variabili che sappiamo leggere. Può essere una chiave o una password: si
        cercano solo i segreti che si riconoscono da soli, e non se ne riporta mai il testo."""
        if (listing or variables) and not ignored:
            scan.unread.append(where)
            scan.sure = False
        if not is_yaml:
            _secrets(add, ((f.line, f.name, f.sure) for f in plainsecrets.in_raw(text)))

    # nascosti, `.md` e `.txt` non li legge nemmeno Ansible; un file di chiavi o non di testo non è un elenco
    name = inside if inside is not None else rel
    ignored = (listing or variables) and (any(part.startswith(".") for part in name.split("/"))
                                          or name.lower().endswith((".md", ".txt")))
    prose = ignored or "-----BEGIN" in text or "\0" in text or "\ufffd" in text
    if text.startswith(_VAULT):  # cifrato per intero
        if listing:
            unread()
        elif not ignored:
            scan.sealed.append(where)
            scan.sure = False
        return
    if (listing or variables) and (prose or text.startswith("#!")):
        unread()
        if not is_yaml:
            return
        listing = False
    for match in _NO_HOST_KEY.finditer(text):
        add("LINT_ERROR", "error", "Il controllo della chiave dell'host è spento: chiunque può fingersi il server",
            _line(text, match.start()))
        break  # uno per file basta, e il conto delle righe resta lineare
    if _ELSEWHERE.search(text):
        scan.sure = False
    _outside(scan, where, text)
    nodes: list[yaml.Node] = []
    try:
        if len(text) > yamldocs.MAX_CHARS:
            scan.details.add(Detail("FILE_SKIPPED", "warning", f"Oltre {yamldocs.MAX_CHARS} caratteri: non esaminato",
                                    clip(where)))
            scan.incomplete = True
            return
        nodes = _nodes(text)
    except options.PARSE_ERRORS as exc:
        mark = getattr(exc, "problem_mark", None)
        if is_yaml:
            scan.sure = scan.sure and not listing
            add("LINT_ERROR", "error", "YAML non valido", mark.line + 1 if mark else 1)
            return
    if listing and not _yaml_servers(scan, where, nodes):
        if is_yaml:
            unread()
        elif _ini_servers(scan, where, text, alone=inside == ""):
            nodes = []  # una riga con `x="a: b"` sembra una mappa
        else:
            return unread()
    if not is_yaml and not any(isinstance(node, yaml.MappingNode) for node in nodes):  # INI o testo
        known = plainsecrets.declared(text)
        found = {(f.line + shift, f.name): f.sure for shift, items in (
            (1, plainsecrets.in_script(text, settings=True, known=known)), (0, plainsecrets.in_raw(text, known)))
            for f in items}
        _secrets(add, ((line, name, sure) for (line, name), sure in sorted(found.items())))
        return
    # play e compiti sono elenchi: `include` in un `.gitlab-ci.yml` o in un compose è un'altra cosa
    tasks = {id(m) for m in yamldocs.pairs([n for n in nodes if isinstance(n, yaml.SequenceNode)])}
    for mapping in yamldocs.pairs(nodes):
        for key, child in mapping.value:
            if not isinstance(key, yaml.ScalarNode):
                continue
            if key.value == "name" and isinstance(child, yaml.ScalarNode):
                scan.names.add(child.value)
            elif key.value == "check_mode" and str(getattr(child, "value", "")).lower() not in _TRUE:
                add("CHECK_MODE_BYPASS", "warning", "`check_mode` non è true: questi compiti girano davvero anche in "
                    "prova", key.start_mark.line + 1)
            elif key.value in _ADDRESS_KEYS:
                if listing and isinstance(child, yaml.ScalarNode) and child.tag != "!vault":
                    _server(scan, scan.addresses, child.value, f"{where}:{key.start_mark.line + 1}")
                else:
                    scan.sure = False
            elif _INCLUSION.fullmatch(key.value) and id(mapping) in tasks and any(
                    _leaves(rel, item) for item in _included(child)):
                scan.escapes.add(Detail("LINT_ERROR", "error", f"`{key.value}` porta fuori dalla cartella: ciò che sta "
                                        "lì non entra nell'impronta. Portalo dentro, o usalo come ruolo per nome",
                                        clip(f"{where}:{key.start_mark.line + 1}")))
            if isinstance(child, yaml.ScalarNode) and child.tag == "!vault":
                child.value = ""  # cifrato: non è un segreto in chiaro
    # `update_password: on_create` dice quando cambiare la password, non quale sia
    _secrets(add, ((f.line, f.name, f.sure) for f in plainsecrets.scan(text, nodes) if f.name != "update_password"))


def _included(node: yaml.Node) -> list[str]:
    """I percorsi di un'inclusione: il valore, o quelli delle sue voci che dicono un file o un ruolo."""
    out = []
    for item in node.value if isinstance(node, yaml.SequenceNode) else [node]:
        for value in ([child for key, child in item.value if isinstance(key, yaml.ScalarNode)
                       and _FILE_KEY.fullmatch(key.value)] if isinstance(item, yaml.MappingNode) else [item]):
            if isinstance(value, yaml.ScalarNode):
                out.append(value.value)
    return out


def _leaves(rel: str, text: str) -> bool:
    """Vero se `text`, scritto nel file `rel`, porta fuori dalla cartella. Con una variabile non si può dire: allora resta
    l'avviso di `_outside`."""
    if re.search(_GIT, text, re.I):
        return True
    if "{{" in text:
        return False
    for word in text.split():
        key, equal, path = word.partition("=")
        if not equal:
            path = key
        elif not _FILE_KEY.fullmatch(key):
            continue
        path = path.strip("'\"").replace("\\", "/")
        if path.startswith(("/", "~")) or re.match(r"[A-Za-z]:/", path):
            return True
        inner = posixpath.normpath(posixpath.join(posixpath.dirname(rel), path))
        if inner == ".." or inner.startswith("../"):
            return True
    return False


def _outside(scan: _Scan, where: str, text: str) -> None:
    """Il primo `..` e il primo percorso assoluto del file, commenti esclusi."""
    parent = absolute = None
    for number, row in enumerate(text.split("\n"), 1):
        if row.lstrip().startswith(("#", ";")):
            continue
        parent = parent or (number if _PARENT.search(row) else None)
        absolute = absolute or (number if _ABSOLUTE.search(row) else None)
        if parent and absolute:
            break
    if parent:
        scan.parents.append(f"{where}:{parent}")
    if absolute:
        scan.absolute.append(f"{where}:{absolute}")


def _secrets(add, found) -> None:
    for line, name, sure in found:
        # solo un nome di variabile: una riga letta male può avere il segreto al posto del nome
        add("PLAINTEXT_SECRET", "error" if sure else "warning",
            f"{redact(name) if _VARIABLE.fullmatch(name) else 'una voce'}: "
            + ("segreto scritto in chiaro: usa Ansible Vault o un deposito di segreti" if sure else
               "forse un segreto in chiaro: controllalo a mano"), line)


def _judge_dsc(scan: _Scan, where: str, text: str) -> None:
    mof = where.lower().endswith(".mof")
    for number, row in enumerate(text.splitlines(), 1):
        if mof:
            bad = re.search(r'\bPassword\s*=\s*"(?!-----BEGIN CMS-----)[^"]', row) and "password non cifrata nel MOF"
        elif re.search(r"\bPsDscAllowPlainTextPassword\s*=\s*\$true", row, re.I):
            bad = "PsDscAllowPlainTextPassword lascia le password in chiaro nel MOF"
        else:
            low = row.lower()
            literals = (re.findall(r"""(['"])([^'"\n]+)\1""", row)
                        if "convertto-securestring" in low and "-asplaintext" in low else ())
            bad = any(quote == "'" or "$" not in value for quote, value in literals) and "password scritta nello script"
        if bad:
            scan.details.add(Detail("PLAINTEXT_SECRET", "error", f"{bad}: cifra le credenziali con un certificato",
                                    clip(f"{where}:{number}")))


# ---------------------------------------------------------------- quali server

def _host(word: str) -> str | None:
    """Il server che `word` nomina, senza porta, o `None` se non ne ha la forma."""
    word = word.strip("'\"").lower()
    for text in (word, re.sub(r":\d+$", "", word)):
        try:
            return str(ipaddress.ip_address(text[1:-1] if text[:1] == "[" and text[-1:] == "]" else text))
        except ValueError:
            pass
    return text.removesuffix(".") if len(text) < 254 and _HOST.fullmatch(text) else None


def _server(scan: _Scan, kind: set[str], word: str, where: str) -> None:
    if not word.isprintable():
        raise AvtError("INPUT_INVALID", f"{clip(where)}: il nome o l'indirizzo di un server ha a capo o caratteri non "
                       "stampabili", status="fail")
    if name := _host(word):
        kind.add(name)
    else:
        scan.sure = False


def _yaml_servers(scan: _Scan, where: str, nodes: list[yaml.Node]) -> bool:
    """I server di un inventario YAML: gruppi con solo `hosts`, `vars` e `children`. Falso se ha un'altra forma."""
    def items(node) -> list:
        if isinstance(node, yaml.ScalarNode) and node.tag == "tag:yaml.org,2002:null":
            return []
        if not isinstance(node, yaml.MappingNode) or not all(isinstance(key, yaml.ScalarNode) for key, _ in node.value):
            raise ValueError
        return node.value

    hosts, seen, todo = {}, {}, list(nodes)  # per identità: lo stesso nodo può tornare da un alias
    try:
        while todo:
            groups = todo.pop()
            if id(groups) in seen:
                continue
            seen[id(groups)] = groups
            for _, group in items(groups):
                for key, part in items(group):
                    if key.value == "children":
                        todo.append(part)
                    elif key.value == "hosts":
                        hosts[id(part)] = items(part)
                    elif key.value != "vars":
                        return False
    except ValueError:
        return False
    for name in (name for part in hosts.values() for name, _ in part):
        _server(scan, scan.hosts, name.value, f"{where}:{name.start_mark.line + 1}")
    return len(nodes) == 1


def _ini_servers(scan: _Scan, where: str, text: str, alone: bool) -> bool:
    """I server di un inventario INI. Falso se non lo è: in una cartella serve almeno un `[gruppo]`, perché una parola
    sola può essere una password."""
    rows = [(number, row.strip().replace("\t", " ")) for number, row in enumerate(text.split("\n"), 1)]
    rows = [(number, row) for number, row in rows if row and row[0] not in "#;"]
    if not alone and not any(_SECTION.fullmatch(row) for _, row in rows):
        return False
    section = None
    for number, row in rows:
        if header := _SECTION.fullmatch(row):
            section = header[1]
            continue
        for address in _ADDRESS.findall(row):
            _server(scan, scan.addresses, address, f"{where}:{number}")
        if section not in ("vars", "children"):  # una riga che non si riconosce si passa intera: non è un server
            match = _ROW.fullmatch(row) if row.isprintable() else None
            _server(scan, scan.hosts, match[1] if match else row, f"{where}:{number}")
    return True


def _computers(target: _Target) -> set[str]:
    """I computer di una cartella di MOF: li nomina il file. `*.meta.mof` configura l'agente, non il server."""
    with os.scandir(target.folder) as entries:
        return {e.name.lower()[:-4] for e in entries
                if e.name.lower().endswith(".mof") and not e.name.lower().endswith(".meta.mof")}


def _hosts(target: _Target, scan: _Scan) -> tuple[set[str], bool]:
    """(server a cui ci si collega, sono tutti)."""
    return (_computers(target), True) if target.tool == "dsc" else scan.servers()


def _production(project: dict, entries: dict, target: _Target, names: set[str], sure: bool) -> str:
    """Che cosa dire a chi approva. Non decide niente: nel dubbio lo dichiara."""
    if _maybe_production(project, target.env):
        return "l'ambiente è di produzione, ne ha l'indirizzo o non se ne distingue"
    if any(map(looks_like_production, [*f"{target.rel}/{target.playbook}/{target.inventory}".split("/"), *names])):
        return "può essere: un percorso o un server ha un nome da produzione"
    known: set[str] = set()
    for env in production_envs(project):
        endpoint = read_endpoint(project["environments"][env])[0]
        known |= {endpoint[1]} if endpoint else set()
        if env in entries:
            other = _target(target.root, target.tool, env, entries[env])
            found, complete = _hosts(other, _scan(other))
            known |= found
            sure = sure and complete
    if names & known:
        return "può essere: almeno un server è anche di produzione"
    if not sure:
        return ("non si può escludere: i server di qui, o quelli di produzione, non si conoscono tutti senza lanciare "
                "Ansible")
    return "non risulta dai file: controlla l'elenco dei server"


def _fingerprint(target: _Target, command: list[str]) -> str:
    """SHA-256 del comando e di tutti i file della cartella (non `.git`): nome, contenuto e se è eseguibile, perché Ansible
    lancia un inventario eseguibile invece di leggerlo."""
    skipped = CappedDetails()
    found, truncated = bounded_walk(target.root, target.folder, accept=lambda name: True, max_entries=MAX_WALK_ENTRIES,
                                    skipped=skipped, skip_dir=lambda name: name == ".git")
    if skipped.total:
        first = skipped.ordered[0]
        raise AvtError("INPUT_INVALID", _flat(f"{first.where}: {first.message}") + "; l'impronta non può coprirlo"
                       + (f" (e altri {skipped.total - 1})" if skipped.total > 1 else ""), status="fail")
    if truncated or sum(info.st_size for _, info in found) > MAX_HASHED_BYTES:
        raise AvtError("INPUT_TOO_LARGE", f"{clip(target.rel)}: oltre {MAX_WALK_ENTRIES} voci o {MAX_HASHED_BYTES} "
                       "byte", status="fail")
    total = hashlib.sha256(json.dumps(command).encode())
    for path, info in sorted(found, key=lambda item: item[0]):
        try:
            with open(path, "rb") as handle:
                digest = hashlib.sha256()
                while chunk := handle.read(1024 * 1024):
                    digest.update(chunk)
        except OSError:
            raise AvtError("INPUT_UNREADABLE", f"{clip(rel_posix(target.root, path))}: illeggibile",
                           status="fail") from None
        name = path.relative_to(target.folder).as_posix().encode("utf-8", "surrogateescape")
        total.update(len(name).to_bytes(4, "big") + name + bytes([bool(info.st_mode & 0o111)]) + digest.digest())
    return total.hexdigest()


def _question(target: _Target, command: list[str], line: str, names: set[str], sure: bool, production: str,
              refused: str | None) -> Detail:
    """Il rilievo che dice all'utente che cosa sta per approvare, e la riga da approvare. `refused` è un sì che non basta."""
    why = (f"{refused} non vale per questa prova: la riga qui in fondo non è da sola su una riga della sua `question`, oppure dopo "
           "il sì sono cambiati la cartella o il programma. " if refused else "")
    shown = _listed(names) or "nessun nome"
    if not sure:
        shown = f"{shown} (l'elenco può non essere completo)"
    # lo script di DSC è nostro, fisso e su più righe
    program = shlex.join(command if target.tool == "ansible" else command[:-2]).replace("`", "'")
    outside = ("quelli che indicano `roles_path`, `library` e simili nell'`ansible.cfg` del progetto, ruoli e "
               "collezioni installati, `ansible.cfg` dell'utente o di sistema, il programma stesso"
               if target.tool == "ansible" else "i moduli DSC installati, il programma stesso")
    code = ("compiti con `check_mode: false`, lookup, plugin" if target.tool == "ansible" else
            "il `TestScript` delle risorse Script")
    return Detail("PLAN_NEEDS_APPROVAL", "error", f"{why}Serve il sì dell'utente. La prova si collega a questi server: "
                  f"{shown}. Programma: {redact(program)}. Può eseguire codice del progetto su questa macchina e sui "
                  f"server anche in prova ({code}). Produzione: {production}. L'impronta copre il comando e la "
                  f"cartella dichiarata senza `.git`; non copre i file fuori dalla cartella: {outside}. Serve "
                  f"un'action approvata con, da sola su una riga: `{redact(line)}`")


def _listed(names) -> str:
    names = sorted(names)
    more = f" e altri {len(names) - MAX_SHOWN_HOSTS}" if len(names) > MAX_SHOWN_HOSTS else ""
    return ", ".join(clip(redact(name), 60) for name in names[:MAX_SHOWN_HOSTS]) + more


# ---------------------------------------------------------------- strumenti

def _program(target: _Target, project: dict, name: str, hint: str) -> list[str]:
    """Il comando che parte davvero, con il percorso intero: è quello che si approva."""
    if not all(map(str.isprintable, tools.declared_command(name, project) or ())):
        raise AvtError("CONFIG_INVALID", f"tools.{name}: a capo o caratteri non stampabili")
    command = tools.plain_command(name, project, target.root)
    found = tools.resolve(command[0], target.folder)
    if found is None:
        raise _Stop("not_run", "TOOL_NOT_INSTALLED", f"{name} non installato{hint}")
    return [found, *command[1:]]


def _run(target: _Target, name: str, command: list[str], env: dict) -> tools.ToolRun:
    """Lancia `command` nella cartella. La sua uscita non entra mai in un messaggio."""
    timeout = checks.timeout_from_env(os.environ, TIMEOUT_S)
    run = tools.run(command, target.folder, timeout, env)
    if run.missing:
        raise _Stop("not_run", "TOOL_NOT_INSTALLED", f"{name} non installato")
    if run.timed_out:
        raise _Stop("error", "TOOL_TIMEOUT", f"{name} oltre {timeout:g} s")
    if run.returncode is None or run.truncated:
        raise _Stop("error", "TOOL_ERROR", f"{name}: uscita incompleta" if run.truncated else
                    f"{name}: avvio non riuscito")
    return run


def _by_hand(program: str, run: tools.ToolRun) -> _Stop:
    return _Stop("error", "TOOL_ERROR", f"{program} è uscito con codice {run.returncode} senza un esito leggibile. "
                 "L'uscita può contenere segreti e non viene riportata: lancialo a mano per leggerla")


def _ansible_env() -> dict:
    return {**{k: None for k in os.environ if k.upper().startswith("ANSIBLE_") and k.upper() not in _KEPT}, **_FORCED}


_NOT_ON_WINDOWS = ": Ansible si lancia da Linux, macOS o WSL, non da Windows"
_ONLY_WINDOWS = ": DSC 1.1 vuole Windows PowerShell"
_PS_ARGS = ["-NoProfile", "-NonInteractive", "-Command"]


def _command(target: _Target, project: dict) -> list[str]:
    """La riga di comando intera della prova."""
    if target.tool == "dsc":
        return [*_program(target, project, "powershell", _ONLY_WINDOWS), *_PS_ARGS, _DSC_CHECK]
    return [*_program(target, project, "ansible-playbook", _NOT_ON_WINDOWS), "--check", "-i", target.inventory,
            target.playbook]


def _ps(text: str) -> str:
    """Una stringa letterale di PowerShell, che chiude un testo anche con gli apici tipografici."""
    return "'" + re.sub("(['\u2018\u2019\u201a\u201b])", r"\1\1", text) + "'"


def _apply_command(target: _Target, command: list[str]) -> str:
    """Il comando della prova senza la modalità di prova, da incollare in una shell. Qui non parte mai: serve un
    altro sì. Se `redact` trova un segreto in un valore lo toglie, e il comando non funziona: meglio che stamparlo."""
    if target.tool == "dsc":
        program = " ".join([*(_ps(redact(word)) for word in command[:-len(_PS_ARGS) - 1]), *_PS_ARGS])
        return (f"$env:AVT_DSC_PATH = {_ps(redact(str(target.folder)))}; & {program} "
                + _ps("Start-DscConfiguration -Path $env:AVT_DSC_PATH -Wait -Verbose"))
    # `redact` toglie il valore di ogni variabile dal nome segreto, ma il percorso di un file non lo è
    kept = {k.upper(): v if (target.folder / os.path.expanduser(v)).is_file() else redact(v)
            for k, v in sorted(os.environ.items()) if k.upper() in _KEPT}
    settings = [f"{name}={shlex.quote(value)}" for name, value in {**kept, **_FORCED}.items()]
    return " ".join([f"cd {shlex.quote(redact(str(target.folder)))} &&", *settings,
                     shlex.join(redact(word) for word in command if word != "--check")])


def _check_ansible(target: _Target, command: list[str], scan: _Scan, details: CappedDetails
                   ) -> tuple[str, list[dict]]:
    run = _run(target, "ansible-playbook", command, _ansible_env())
    out = _ANSI.sub("", run.stdout)
    if not _DRY_RUN.search(out):  # la prova che `--check` è arrivato fino ad Ansible
        if run.returncode:
            raise _by_hand("ansible-playbook", run)
        raise _Stop("error", "TOOL_ERROR", "ansible-playbook non conferma di aver girato in prova (manca `DRY RUN`)")
    body, _, recap = out.rpartition("\nPLAY RECAP ")
    task, failed_at = "", {}
    unmatched = False
    for row in body.splitlines():
        if banner := _BANNER.fullmatch(row):
            task = banner[1]
        elif fatal := _FATAL.match(row):
            failed_at.setdefault(fatal[1], task)
        elif row.startswith("skipping: no hosts matched"):
            unmatched = True
    hosts, total, tried = [], Counter(), set()
    for row in recap.splitlines():
        match = _RECAP.fullmatch(row)
        if not match:
            continue
        counts = dict(zip(("ok", "changed", "unreachable", "failed", "skipped", "rescued", "ignored"),
                          (int(n or 0) for n in match.groups()[1:])))
        total.update(counts)
        tried.add(match[1].lower().removesuffix("."))
        name = clip(redact(_flat(match[1])), 200)
        hosts.append({"host": name, **{k: counts[k] for k in ("ok", "changed", "unreachable", "failed")}})
        if counts["unreachable"]:
            details.add(Detail("CHECK_MODE_FAILED", "error", "Server non raggiungibile", name))
        if counts["failed"]:
            first = failed_at.get(match[1], "")
            literal = first if first in scan.names else first.partition(" : ")[2]  # `ruolo : nome`
            shown = (f"«{clip(redact(literal), 150)}»" if literal in scan.names else
                     "ha un nome calcolato, non riportato")
            details.add(Detail("CHECK_MODE_FAILED", "error", f"Compiti falliti: {counts['failed']}; il primo {shown}",
                               name))
    if not details.error_total and run.returncode:
        raise _by_hand("ansible-playbook", run)
    if not hosts:
        raise _Stop("not_run", "NOT_ENOUGH_DATA", "Nessun server provato: `hosts` del playbook e inventario non "
                    "corrispondono")
    if unmatched:
        details.add(Detail("TASKS_NOT_CHECKED", "warning", "Una parte del playbook non ha trovato server in questo "
                           "inventario: non è stata provata"))
    if total["skipped"]:
        details.add(Detail("TASKS_NOT_CHECKED", "warning", f"{total['skipped']} compiti saltati: per una condizione, o "
                           "perché il modulo non sa dire in prova che cosa farebbe"))
    if total["ignored"]:
        details.add(Detail("TASKS_NOT_CHECKED", "warning", f"{total['ignored']} errori ignorati dal playbook"))
    if total["rescued"]:
        details.add(Detail("TASKS_NOT_CHECKED", "warning", f"{total['rescued']} compiti falliti e recuperati da un "
                           "blocco `rescue`: in prova è girata la strada di riserva"))
    if missing := scan.hosts - tried:
        details.add(Detail("TASKS_NOT_CHECKED", "warning", "Server dell'inventario senza esito nella prova (un "
                           f"intervallo si confronta a mano): {_listed(missing)}"))
    return "fail" if details.error_total else "pass", hosts


def _powershell(target: _Target, command: list[str]):
    """La risposta JSON di uno dei due script fissi."""
    run = _run(target, "powershell", command, {"AVT_DSC_PATH": str(target.folder)})
    try:
        return json.loads(run.stdout), run
    except (ValueError, RecursionError):
        raise _by_hand("powershell", run) from None


def _check_dsc(target: _Target, command: list[str], scan: _Scan, details: CappedDetails) -> tuple[str, list[dict]]:
    expected = _computers(target)
    answer, run = _powershell(target, command)
    rows, errors = (answer.get("results"), answer.get("errors")) if isinstance(answer, dict) else (None, None)
    if type(errors) is not int or errors < 0 or not isinstance(rows, list) or not all(
            isinstance(row, dict) and isinstance(row.get("computer"), str) and isinstance(row.get("ok"), bool)
            and isinstance(row.get("not"), list) for row in rows):
        raise _by_hand("powershell", run)
    hosts = []
    for row in rows:
        name = row["computer"].lower()
        if name in expected:
            hosts.append({"host": name, "in_desired_state": row["ok"],
                          "changed": [clip(redact(_flat(str(item))), 200) for item in row["not"][:100]]})
    for name in sorted(expected - {host["host"] for host in hosts}):
        details.add(Detail("CHECK_MODE_FAILED", "error", "Il server non ha risposto alla prova: non raggiungibile, o "
                           "configurazione non valida", clip(name)))
    if errors and not details.error_total:
        details.add(Detail("CHECK_MODE_FAILED", "error", f"Test-DscConfiguration ha dato {errors} errori: ciò che dice "
                           "dei server può non essere completo"))
    return "fail" if details.error_total else "pass", hosts


def check(root: Path, tool: str, env: str, approval: str | None) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) della prova. `extra.hosts` dice che cosa cambierebbe: non è un errore."""
    if not env.isprintable():
        raise AvtError("ARGS_INVALID", "--env: a capo o caratteri non stampabili")
    project = flows.load_project_or_empty(root)
    _maybe_production(project, env)  # rifiuta un ambiente sconosciuto
    entries = _entries(project, tool)
    extra = {"env": clip(env), "config_tool": tool, "hosts": []}
    if env not in entries:
        return "not_run", extra, [_undeclared(tool, env)]
    target = _target(root, tool, env, entries[env])
    if tool == "dsc" and not _computers(target):
        return "not_run", extra, [Detail("NO_FILES", "warning", "Nessun MOF nella cartella", clip(target.rel))]
    scan = _scan(target)
    if scan.escapes.total:  # non si chiede un sì che non coprirebbe il codice che parte
        return "fail", extra, _one_line(scan.escapes.result())
    names, sure = _hosts(target, scan)
    extra |= {"servers": [clip(redact(name), 200) for name in sorted(names)[:200]], "servers_complete": sure}
    details = CappedDetails()
    try:
        command = _command(target, project)
        fingerprint = _fingerprint(target, command)
        line = f"config check: {env} {target.names()} sha256:{fingerprint}"
        if approval is None or approvals.missing_lines(target.root, approval, [line]):
            production = _production(project, entries, target, names, sure)
            details.extend([_question(target, command, line, names, sure, production, approval), *scan.notes(),
                            *scan.details.result(), _NOT_COMPLETE])
            return "fail", extra, _one_line(details.result())
        details.extend([*(d for d in scan.details.result() if d.code == "CHECK_MODE_BYPASS"), _NOT_COMPLETE])
        status, hosts = (_check_dsc if tool == "dsc" else _check_ansible)(target, command, scan, details)
    except _Stop as stop:
        details.add(stop.detail)
        return stop.status, extra, _one_line(details.result())
    if _fingerprint(target, command) != fingerprint:
        status = "fail"
        details.add(Detail("CHECK_MODE_FAILED", "error", "La cartella è cambiata durante la prova: l'esito non vale "
                           "per ciò che c'è adesso. Se ci scrive la prova (cache, log), falla scrivere altrove",
                           clip(target.rel)))
    if status == "pass":
        extra["apply_command"] = _apply_command(target, command)
    return status, {**extra, "hosts": hosts[:200], "hosts_total": len(hosts)}, _one_line(details.result())


# ---------------------------------------------------------------- lint

def _number(value) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _found(details: CappedDetails, rule, severe: bool, path: str, line) -> None:
    """Un rilievo dello strumento: regola e posizione, mai la descrizione, che può citare il testo del file."""
    rule = rule if isinstance(rule, str) and _RULE.fullmatch(rule) else "regola senza nome"
    details.add(Detail("LINT_ERROR", "error" if severe else "warning", f"Regola {rule}",
                       clip(redact(path) + (f":{line}" if _number(line) else ""))))


def _lint_ansible(target: _Target, project: dict, details: CappedDetails) -> None:
    run = _run(target, "ansible-lint", [*_program(target, project, "ansible-lint", _NOT_ON_WINDOWS), "--offline",
                                        "--nocolor", "-q", "-f", "codeclimate", target.playbook], _ansible_env())
    try:
        issues = json.loads(run.stdout)
        rows = [(i["check_name"], i["severity"] != "minor", i["location"]) for i in issues]
        places = [(where["path"], where.get("lines", {}).get("begin")
                   or where.get("positions", {}).get("begin", {}).get("line")) for _, _, where in rows]
    except (ValueError, RecursionError, KeyError, TypeError, AttributeError):
        raise _by_hand("ansible-lint", run) from None
    if not isinstance(issues, list) or run.returncode not in (0, 2) or run.returncode and not issues or not all(
            isinstance(path, str) for path, _ in places):
        raise _by_hand("ansible-lint", run)
    for (rule, severe, _), (path, line) in zip(rows, places):
        _found(details, rule, severe, f"{target.rel}/{path}", line)


def _lint_dsc(target: _Target, project: dict, details: CappedDetails) -> None:
    rows, run = _powershell(target, [*_program(target, project, "powershell", _ONLY_WINDOWS), *_PS_ARGS, _DSC_LINT])
    if rows == "assente":
        raise _Stop("not_run", "TOOL_NOT_INSTALLED", "Modulo PSScriptAnalyzer non installato")
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("path"), str) for r in rows):
        raise _by_hand("PSScriptAnalyzer", run)
    for row in rows:
        path = Path(row["path"])
        inside = rel_posix(target.root, path) if path.is_relative_to(target.root) else path.name
        _found(details, row.get("rule"), row.get("severity") != "Warning", inside, row.get("line"))


def lint(root: Path, tool: str, env: str) -> tuple[str, dict, list[Detail]]:
    """(stato, extra, rilievi) dei file dichiarati per un ambiente: le nostre regole, poi quelle dello strumento.
    Non si collega a nessun server."""
    project = flows.load_project_or_empty(root)
    entries = _entries(project, tool)
    extra = {"env": clip(env), "config_tool": tool}
    if env not in entries:
        return "not_run", extra, [_undeclared(tool, env)]
    target = _target(root, tool, env, entries[env])
    scan = _scan(target)
    details, stopped = scan.details, None
    details.extend(scan.escapes.result())
    if not scan.files:
        return "not_run", extra, [Detail("NO_FILES", "warning", "Nessun file di configurazione nella cartella",
                                         clip(target.rel))]
    try:
        (_lint_dsc if tool == "dsc" else _lint_ansible)(target, project, details)
    except _Stop as stop:
        stopped = stop.status
        details.add(stop.detail)
    status = ("fail" if details.error_total and stopped != "error" else
              stopped or ("not_run" if scan.incomplete else "pass"))
    return status, {**extra, "files": scan.files}, _one_line(details.result())
