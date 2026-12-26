"""Controllo strutturale di agenti, skill, hook e script in sospeso del plugin."""

import json
import re
from pathlib import Path

import yaml

from avt.agents import AGENTS, DEFAULT_MODELS

AGENT_KEYS = {"name", "description", "tools", "disallowedTools", "model", "skills"}
SKILL_KEYS = {
    "name",
    "description",
    "allowed-tools",
    "user-invocable",
    "disable-model-invocation",
    "argument-hint",
}
KNOWN_TOOLS = {
    "Read", "Grep", "Glob", "Bash", "Write", "Edit",
    "Agent", "Skill", "WebSearch", "WebFetch",
}
AGENT_HEADINGS = ("## Scopo", "## Workflow", "## Criteri di fine", "## Limiti")
MAX_LINES = {"team-protocol": 149}
DEFAULT_MAX_LINES = 500
ALLOWED_TOOLS = 'Bash(python "${CLAUDE_PLUGIN_ROOT}/skills/*)'
PHRASE = "Agentic Virtual Team"
MAX_SKILLS_PER_AGENT = 32
MAX_DESCRIPTION = 1536
MAX_HOOK_TIMEOUT = 60

_KEBAB = r"[a-z0-9]+(?:-[a-z0-9]+)*"
_KEBAB_RE = re.compile(rf"^{_KEBAB}$")
_GOOD_CMD = re.compile(
    rf'python "\$\{{CLAUDE_PLUGIN_ROOT\}}/skills/({_KEBAB})/scripts/({_KEBAB}\.py)"'
    r' --root "\$\{CLAUDE_PROJECT_DIR\}"'
)
_ANY_CMD = re.compile(r"\bpython3?\b.*\.py\b")
_REFERENCE = re.compile(r"references/[A-Za-z0-9_./-]+\.md")
_PENDING_KEY = re.compile(rf"^skills/{_KEBAB}/scripts/{_KEBAB}\.py$")


def parse_frontmatter(path: Path) -> tuple[dict, str]:
    """YAML tra le prime due righe `---` e corpo; ValueError se manca o non e' una mappa."""
    text = Path(path).read_text(encoding="utf-8")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise ValueError("frontmatter mancante")
    end = next((i for i in range(1, len(lines)) if lines[i].strip() == "---"), None)
    if end is None:
        raise ValueError("frontmatter non chiuso")
    try:
        data = yaml.safe_load("\n".join(lines[1:end]))
    except yaml.YAMLError as exc:
        raise ValueError(f"frontmatter non valido: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError("il frontmatter non e' una mappa")
    return data, "\n".join(lines[end + 1:])


def catalog_name(agent_name: str) -> str | None:
    key = agent_name.replace("-", "").lower()
    for entry in AGENTS:
        if entry.lower() == key:
            return entry
    return None


def script_commands(text: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2)) for m in _GOOD_CMD.finditer(text)]


def bad_script_lines(text: str) -> list[str]:
    return [
        line for line in text.splitlines()
        if _ANY_CMD.search(line) and not _GOOD_CMD.search(line)
    ]


def _tool_names(value) -> list[str] | None:
    if not isinstance(value, str):
        return None
    return [t.strip() for t in value.split(",") if t.strip()]


def check_agent(path: Path, plugin_root: Path) -> list[str]:
    path, plugin_root = Path(path), Path(plugin_root)
    try:
        fm, body = parse_frontmatter(path)
    except ValueError as exc:
        return [f"{path.name}: {exc}"]
    p: list[str] = []
    pre = f"{path.name}:"
    for key in sorted(set(fm) - AGENT_KEYS):
        p.append(f"{pre} chiave del frontmatter non ammessa: {key}")
    name = fm.get("name")
    if name != path.stem:
        p.append(f"{pre} name '{name}' diverso dal nome del file '{path.stem}'")
    if not isinstance(name, str) or not _KEBAB_RE.match(name):
        p.append(f"{pre} name non in kebab-case")
    desc = fm.get("description")
    if not isinstance(desc, str) or not desc.strip():
        p.append(f"{pre} description mancante o vuota")
    elif PHRASE not in desc:
        p.append(f"{pre} la description non contiene '{PHRASE}'")
    cat = catalog_name(path.stem)
    if cat is None:
        p.append(f"{pre} nome non presente nel catalogo degli agenti")
    else:
        if f"`{cat}`" not in body:
            p.append(f"{pre} il corpo non contiene `{cat}`")
        expected = DEFAULT_MODELS[cat]
        if fm.get("model") != expected:
            p.append(f"{pre} model '{fm.get('model')}' diverso dal modello del catalogo '{expected}'")
    lists: dict[str, list[str]] = {}
    for key in ("tools", "disallowedTools"):
        if key in fm:
            names = _tool_names(fm[key])
            if names is None:
                p.append(f"{pre} {key} deve essere una stringa separata da virgole")
                continue
            lists[key] = names
            for t in names:
                if t not in KNOWN_TOOLS:
                    p.append(f"{pre} strumento sconosciuto in {key}: {t}")
    for t in sorted(set(lists.get("tools", [])) & set(lists.get("disallowedTools", []))):
        p.append(f"{pre} lo strumento {t} e' sia in tools sia in disallowedTools")
    skills = fm.get("skills")
    if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
        p.append(f"{pre} skills deve essere una lista di nomi")
    else:
        if len(skills) > MAX_SKILLS_PER_AGENT:
            p.append(f"{pre} troppe skill precaricate ({len(skills)} > {MAX_SKILLS_PER_AGENT})")
        if "team-protocol" not in skills:
            p.append(f"{pre} skills non contiene team-protocol")
        for s in skills:
            skill_file = plugin_root / "skills" / s / "SKILL.md"
            if not skill_file.is_file():
                p.append(f"{pre} la skill '{s}' non esiste")
                continue
            try:
                sfm, _ = parse_frontmatter(skill_file)
            except ValueError:
                p.append(f"{pre} la skill '{s}' ha un frontmatter non valido")
                continue
            if sfm.get("user-invocable") is not False:
                p.append(f"{pre} la skill '{s}' non ha user-invocable: false")
            if sfm.get("disable-model-invocation") is True:
                p.append(f"{pre} la skill '{s}' e' un comando (disable-model-invocation) e non va precaricata")
    for heading in AGENT_HEADINGS:
        if not re.search(rf"^{re.escape(heading)}\s*$", body, re.M):
            p.append(f"{pre} manca l'intestazione '{heading}'")
    if "scripts/" in body:
        p.append(f"{pre} il corpo contiene un percorso di script ('scripts/')")
    if "${" in body:
        p.append(f"{pre} il corpo contiene una variabile '${{'")
    return p


def check_skill(path: Path, plugin_root: Path, pending: set[str], commands: set[str]) -> list[str]:
    path, plugin_root = Path(path), Path(plugin_root)
    folder = path.parent.name
    try:
        fm, body = parse_frontmatter(path)
    except ValueError as exc:
        return [f"{folder}: {exc}"]
    text = path.read_text(encoding="utf-8")
    p: list[str] = []
    pre = f"{folder}:"
    for key in sorted(set(fm) - SKILL_KEYS):
        p.append(f"{pre} chiave del frontmatter non ammessa: {key}")
    if fm.get("name") != folder:
        p.append(f"{pre} name '{fm.get('name')}' diverso dal nome della cartella")
    desc = fm.get("description")
    if not isinstance(desc, str) or not desc.strip():
        p.append(f"{pre} description mancante o vuota")
    else:
        if PHRASE not in desc:
            p.append(f"{pre} la description non contiene '{PHRASE}'")
        if len(desc) > MAX_DESCRIPTION:
            p.append(f"{pre} description di {len(desc)} caratteri (massimo {MAX_DESCRIPTION})")
    limit = MAX_LINES.get(folder, DEFAULT_MAX_LINES)
    n = len(text.splitlines())
    if n > limit:
        p.append(f"{pre} {n} righe (massimo {limit})")
    if not re.search(rf"^# {re.escape(folder)}\s*$", body, re.M):
        p.append(f"{pre} manca il titolo '# {folder}'")
    if not re.search(r"^## Quando usare questa skill\s*$", body, re.M):
        p.append(f"{pre} manca l'intestazione '## Quando usare questa skill'")
    if "${CLAUDE_SKILL_DIR}" in text:
        p.append(f"{pre} usa ${{CLAUDE_SKILL_DIR}} (vietato)")
    for line in bad_script_lines(body):
        p.append(f"{pre} comando di script non nella forma prescritta: {line.strip()}")
    cmds = script_commands(body)
    for skill, script in cmds:
        rel = f"skills/{skill}/scripts/{script}"
        if not (plugin_root / rel).is_file() and rel not in pending:
            p.append(f"{pre} lo script {rel} non esiste e non e' in pending-scripts.yaml")
    if cmds and fm.get("allowed-tools") != ALLOWED_TOOLS:
        p.append(f"{pre} con comandi di script allowed-tools deve essere {ALLOWED_TOOLS}")
    for ref in sorted(set(_REFERENCE.findall(body))):
        if not (path.parent / ref).is_file():
            p.append(f"{pre} il riferimento {ref} non esiste")
    if folder not in commands and fm.get("user-invocable") is not False:
        p.append(f"{pre} non e' un comando: serve user-invocable: false")
    return p


def check_hooks(path: Path, plugin_root: Path) -> list[str]:
    path, plugin_root = Path(path), Path(plugin_root)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"hooks: JSON non leggibile: {exc}"]
    hooks = data.get("hooks") if isinstance(data, dict) else None
    if not isinstance(hooks, dict):
        return ["hooks: manca la chiave 'hooks' (mappa di eventi)"]
    p: list[str] = []
    prefix = "${CLAUDE_PLUGIN_ROOT}/"
    for event, groups in hooks.items():
        for group in groups if isinstance(groups, list) else []:
            for h in group.get("hooks", []) if isinstance(group, dict) else []:
                if not isinstance(h, dict) or h.get("type") != "command":
                    continue
                pre = f"hooks[{event}]:"
                if h.get("command") != "python":
                    p.append(f"{pre} command deve essere 'python'")
                args = h.get("args")
                a0 = args[0] if isinstance(args, list) and args else None
                if not isinstance(a0, str) or not a0.startswith(prefix):
                    p.append(f"{pre} args[0] deve iniziare con {prefix}")
                elif not (plugin_root / a0[len(prefix):]).is_file():
                    p.append(f"{pre} il file {a0} non esiste")
                timeout = h.get("timeout")
                if not isinstance(timeout, (int, float)) or timeout > MAX_HOOK_TIMEOUT:
                    p.append(f"{pre} timeout assente o oltre {MAX_HOOK_TIMEOUT} secondi")
    return p


def check_pending(pending: set[str], plugin_root: Path) -> list[str]:
    p: list[str] = []
    for key in sorted(pending):
        if not _PENDING_KEY.match(key):
            p.append(f"pending: voce non nella forma skills/<skill>/scripts/<script>.py: {key}")
        elif (Path(plugin_root) / key).exists():
            p.append(f"pending: lo script {key} esiste gia': togliere la voce dall'elenco")
    return p


def check_pending_plans(path: Path) -> list[str]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    ok = {"1C-2", "1C-3", "1C-4"}
    return [f"pending: piano non valido per {k}: {v}" for k, v in sorted((data or {}).items()) if v not in ok]


def load_pending(path: Path) -> set[str]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return set(data) if isinstance(data, dict) else set()
