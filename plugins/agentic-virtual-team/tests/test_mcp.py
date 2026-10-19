import json
import sys

SCRIPT = "skills/mcp-usage/scripts/mcp-health.py"


def _env(tmp_path):
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    return home, {"AVT_HOME": str(home)}


def test_mcp_sources(project_root, tmp_path, run_script):
    home, env = _env(tmp_path)
    (project_root / ".mcp.json").write_text(json.dumps({"mcpServers": {
        "playwright": {"command": sys.executable, "args": ["x"]},
        "rotto": {"type": "stdio", "command": "comando-inesistente-xyz"}}}), encoding="utf-8")
    (home / ".claude.json").write_text(json.dumps({"projects": {
        str(project_root).replace("\\", "/"): {"mcpServers": {"proj": {"command": sys.executable}}}},
        "mcpServers": {"context7": {"type": "http", "url": "https://x.example/mcp"}}}),
        encoding="utf-8")
    code, out = run_script("skills/mcp-usage/scripts/mcp-health.py", "--root", str(project_root),
                           "check", "--servers", "playwright,context7,proj", env=env)
    assert code == 0 and out["status"] == "pass"
    assert out["servers"] == {"playwright": "configured", "context7": "not_verified",
                              "proj": "configured"}
    assert [d["code"] for d in out["details"] if d["severity"] == "warning"] == ["MCP_NOT_VERIFIED"]

    code, out = run_script(SCRIPT, "--root", str(project_root), "check",
                           "--servers", "github,rotto,playwright", env=env)
    assert code == 1 and out["status"] == "fail"
    assert out["servers"] == {"github": "unavailable", "rotto": "unavailable",
                              "playwright": "configured"}
    assert [d["code"] for d in out["details"] if d["code"] == "MCP_UNAVAILABLE"] == \
        ["MCP_UNAVAILABLE"] * 2


def test_plugin_mcp_json(project_root, tmp_path, run_script):
    home, env = _env(tmp_path)
    plug = home / ".claude" / "plugins" / "cache" / "p" / "1.0"
    plug.mkdir(parents=True)
    (plug / ".mcp.json").write_text(json.dumps({"figma": {"type": "http", "url": "https://f"}}),
                                    encoding="utf-8")
    code, out = run_script(SCRIPT, "--root", str(project_root), "check",
                           "--servers", "figma", env=env)
    assert code == 0 and out["servers"] == {"figma": "not_verified"}


def test_mcp_bad_json(project_root, tmp_path, run_script):
    _, env = _env(tmp_path)
    (project_root / ".mcp.json").write_text("{non json", encoding="utf-8")
    code, out = run_script(SCRIPT, "--root", str(project_root), "check",
                           "--servers", "github", env=env)
    assert code == 2 and out["details"][0]["code"] == "CONFIG_INVALID"


def test_first_source_wins(project_root, tmp_path):
    from avt import mcp
    home, _ = _env(tmp_path)
    (project_root / ".mcp.json").write_text(
        json.dumps({"mcpServers": {"s": {"command": "uno"}}}), encoding="utf-8")
    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"s": {"command": "due"}}}), encoding="utf-8")
    servers = mcp.load_servers(project_root, home)
    assert servers["s"]["command"] == "uno" and servers["s"]["origin"].endswith(".mcp.json")


def test_network_project_keys_are_not_resolved(project_root, tmp_path, monkeypatch):
    from pathlib import Path
    from avt import mcp
    home, _ = _env(tmp_path)
    (home / ".claude.json").write_text(json.dumps({"projects": {
        r"\\host\share\progetto": {"mcpServers": {"rete": {"command": "x"}}},
        "//host/share/altro": {"mcpServers": {"rete2": {"command": "x"}}},
        str(project_root): {"mcpServers": {"proj": {"command": "y"}}}}}), encoding="utf-8")
    real = Path.resolve

    def guard(self, *args, **kwargs):
        assert not str(self).startswith(("\\\\", "//")), f"resolve su {self}"
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", guard)
    servers = mcp.load_servers(project_root, home)
    assert set(servers) == {"proj"}


def test_plugin_root_is_substituted_in_command(project_root, tmp_path, run_script):
    import os
    home, env = _env(tmp_path)
    plug = home / ".claude" / "plugins" / "cache" / "p" / "1.0"
    (plug / "bin").mkdir(parents=True)
    name = "srv.cmd" if sys.platform == "win32" else "srv"
    exe = plug / "bin" / name
    exe.write_text("@echo off\n" if sys.platform == "win32" else "#!/bin/sh\n", encoding="utf-8")
    os.chmod(exe, 0o755)
    (plug / ".mcp.json").write_text(json.dumps({"mcpServers": {
        "locale": {"command": "${CLAUDE_PLUGIN_ROOT}/bin/" + name},
        "assente": {"command": "${CLAUDE_PLUGIN_ROOT}/bin/manca"}}}), encoding="utf-8")
    code, out = run_script(SCRIPT, "--root", str(project_root), "check",
                           "--servers", "locale,assente", env=env)
    assert out["servers"] == {"locale": "configured", "assente": "unavailable"}
