"""Configurazione dei server MCP: dove sono dichiarati e se sono utilizzabili (F3).

Si controlla la configurazione, mai la connessione: nessuna rete.
"""

import json
import os
from pathlib import Path

from avt import tools
from avt.errors import AvtError
from avt.result import Detail

PLUGIN_SCAN_DEPTH = 6
SKIP_DIRS = {"node_modules", ".git", "__pycache__"}


def _load_json(path: Path, strict: bool):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        if strict:
            raise AvtError("CONFIG_INVALID",
                           f"Configurazione MCP illeggibile o non valida: {path} ({exc})")
        return None


def _servers_in(data, strict_path: Path | None = None) -> dict:
    """Mappa nome → configurazione, dal formato `{"mcpServers": {...}}` o da quello piatto."""
    if not isinstance(data, dict):
        if strict_path:
            raise AvtError("CONFIG_INVALID", f"Configurazione MCP non valida: {strict_path}")
        return {}
    block = data.get("mcpServers", data if strict_path is None else {})
    if not isinstance(block, dict):
        if strict_path:
            raise AvtError("CONFIG_INVALID", f"mcpServers non è una mappa: {strict_path}")
        return {}
    return {k: v for k, v in block.items() if isinstance(v, dict)}


def _is_network(path) -> bool:
    return str(path).startswith(("\\", "//"))  # UNC, //host/share o radice senza unità


def _norm(path) -> str:
    """Percorso confrontabile; quelli di rete (UNC) non si risolvono: niente accessi alla rete."""
    if _is_network(path):
        return os.path.normcase(os.path.normpath(str(path)))
    try:
        return os.path.normcase(str(Path(path).resolve()))
    except OSError:
        return os.path.normcase(str(path))


def _plugin_files(home: Path):
    base = home / ".claude" / "plugins"
    if not base.is_dir():
        return
    for current, dirs, files in os.walk(base):
        depth = len(Path(current).relative_to(base).parts)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS) if depth < PLUGIN_SCAN_DEPTH else []
        if ".mcp.json" in files:
            yield Path(current) / ".mcp.json"


def load_servers(root: Path, home: Path) -> dict[str, dict]:
    """Server noti, nell'ordine: `.mcp.json` del progetto, voce del progetto in
    `~/.claude.json`, `mcpServers` di `~/.claude.json`, `.mcp.json` dei plugin.
    Il primo trovato vince; ogni configurazione porta `origin`."""
    found: dict[str, dict] = {}

    def add(servers: dict, origin: Path, plugin_root: Path | None = None) -> None:
        for name, cfg in servers.items():
            extra = {"plugin_root": str(plugin_root)} if plugin_root is not None else {}
            found.setdefault(name, {**cfg, "origin": str(origin), **extra})

    project_file = Path(root) / ".mcp.json"
    if project_file.is_file():
        add(_servers_in(_load_json(project_file, True), project_file), project_file)
    user_file = Path(home) / ".claude.json"
    if user_file.is_file():
        data = _load_json(user_file, True)
        if not isinstance(data, dict):
            raise AvtError("CONFIG_INVALID", f"Configurazione MCP non valida: {user_file}")
        projects = data.get("projects")
        wanted = _norm(root)
        if isinstance(projects, dict):
            for key, value in projects.items():
                if _norm(key) == wanted and isinstance(value, dict):
                    block = value.get("mcpServers")
                    if isinstance(block, dict):
                        add({k: v for k, v in block.items() if isinstance(v, dict)}, user_file)
        block = data.get("mcpServers")
        if isinstance(block, dict):
            add({k: v for k, v in block.items() if isinstance(v, dict)}, user_file)
    for plugin_file in _plugin_files(Path(home)):
        add(_servers_in(_load_json(plugin_file, False)), plugin_file, plugin_file.parent)
    return found


def check(root: Path, home: Path, names: list[str]) -> list[Detail]:
    """Un `Detail` per server: MCP_CONFIGURED (info), MCP_NOT_VERIFIED (warning),
    MCP_UNAVAILABLE (error). `where` è il nome del server."""
    servers = load_servers(root, home)
    details = []
    for name in names:
        cfg = servers.get(name)
        if cfg is None:
            details.append(Detail("MCP_UNAVAILABLE", "error",
                                  f"Server {name} non configurato in nessuna sorgente.", name))
            continue
        kind = str(cfg.get("type") or ("http" if cfg.get("url") and not cfg.get("command")
                                       else "stdio")).lower()
        if kind in {"http", "sse"}:
            details.append(Detail("MCP_NOT_VERIFIED", "warning",
                                  f"Server {name} ({kind}) configurato: connessione e "
                                  "autorizzazione non verificate, si provano con una chiamata.", name))
            continue
        command = cfg.get("command")
        if isinstance(command, str) and cfg.get("plugin_root"):  # come fa Claude Code per i plugin
            command = command.replace("${CLAUDE_PLUGIN_ROOT}", cfg["plugin_root"])
        if not isinstance(command, str) or not command.strip() or not tools.resolve(command, root):
            details.append(Detail("MCP_UNAVAILABLE", "error",
                                  f"Server {name}: comando non trovato ({command!r}).", name))
            continue
        details.append(Detail("MCP_CONFIGURED", "info",
                              f"Server {name} configurato ({cfg['origin']}).", name))
    return details
