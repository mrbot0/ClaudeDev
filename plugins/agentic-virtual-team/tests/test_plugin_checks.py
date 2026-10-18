import json

import plugin_checks as pc
from plugin_checks import (
    bad_script_lines,
    check_agent,
    check_hooks,
    check_pending,
    check_skill,
    script_commands,
)

GOOD_CMD = 'python "${CLAUDE_PLUGIN_ROOT}/skills/x/scripts/a.py" --root "${CLAUDE_PROJECT_DIR}" go'


def write_skill(root, name, fm=None, body=None, desc="Skill of the Agentic Virtual Team plugin."):
    front = {"name": name, "description": desc, "user-invocable": False}
    front.update(fm or {})
    lines = ["---"]
    for key, value in front.items():
        if isinstance(value, bool):
            value = "true" if value else "false"
        lines.append(f"{key}: {value}")
    lines.append("---")
    text = "\n".join(lines) + "\n"
    if body is None:
        body = f"# {name}\n\n## Quando usare questa skill\n\nQuando serve.\n"
    d = root / "skills" / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(text + body, encoding="utf-8")
    return d / "SKILL.md"


def write_agent(root, name="backend-engineer", fm=None, body=None):
    front = {
        "name": name,
        "description": "Backend agent of the Agentic Virtual Team.",
        "model": "sonnet",
        "skills": "[team-protocol]",
    }
    front.update(fm or {})
    lines = ["---"] + [f"{k}: {v}" for k, v in front.items()] + ["---"]
    if body is None:
        body = (
            "Sei `BackendEngineer`.\n\n## Scopo\nx\n\n## Workflow\nx\n\n"
            "## Criteri di fine\nx\n\n## Limiti\nx\n"
        )
    d = root / "agents"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{name}.md").write_text("\n".join(lines) + "\n" + body, encoding="utf-8")
    return d / f"{name}.md"


def setup(tmp_path):
    write_skill(tmp_path, "team-protocol")
    return tmp_path


def test_valid_agent_passes(tmp_path):
    setup(tmp_path)
    p = write_agent(tmp_path)
    assert check_agent(p, tmp_path) == []


def test_agent_model_must_match_registry(tmp_path):
    setup(tmp_path)
    p = write_agent(tmp_path, fm={"model": "opus"})
    problems = check_agent(p, tmp_path)
    assert len(problems) == 1 and "opus" in problems[0]


def test_agent_ignored_plugin_fields_rejected(tmp_path):
    setup(tmp_path)
    p = write_agent(tmp_path, fm={"mcpServers": "[x]"})
    assert any("mcpServers" in x for x in check_agent(p, tmp_path))


def test_agent_unknown_skill(tmp_path):
    setup(tmp_path)
    p = write_agent(tmp_path, fm={"skills": "[team-protocol, non-esiste]"})
    assert any("non-esiste" in x for x in check_agent(p, tmp_path))


def test_agent_missing_team_protocol(tmp_path):
    setup(tmp_path)
    write_skill(tmp_path, "other")
    p = write_agent(tmp_path, fm={"skills": "[other]"})
    assert any("team-protocol" in x for x in check_agent(p, tmp_path))


def test_agent_preloads_command(tmp_path):
    setup(tmp_path)
    write_skill(tmp_path, "cmd", fm={"disable-model-invocation": True})
    p = write_agent(tmp_path, fm={"skills": "[team-protocol, cmd]"})
    assert any("cmd" in x for x in check_agent(p, tmp_path))


def test_agent_body_with_script_path(tmp_path):
    setup(tmp_path)
    p = write_agent(tmp_path, body=(
        "Sei `BackendEngineer` scripts/progress.py\n## Scopo\n## Workflow\n"
        "## Criteri di fine\n## Limiti\n"))
    assert check_agent(p, tmp_path)


def test_agent_unknown_catalog_name(tmp_path):
    setup(tmp_path)
    p = write_agent(tmp_path, name="foo-bar")
    assert any("catalogo" in x for x in check_agent(p, tmp_path))


def test_agent_tool_in_both_lists(tmp_path):
    setup(tmp_path)
    p = write_agent(tmp_path, fm={"tools": "Read, Write", "disallowedTools": "Write"})
    assert any("Write" in x for x in check_agent(p, tmp_path))


def test_unquoted_script_path():
    text = 'python ${CLAUDE_PLUGIN_ROOT}/skills/x/scripts/a.py --root "${CLAUDE_PROJECT_DIR}" go'
    assert bad_script_lines(text) == [text]


def test_script_without_root():
    text = 'python "${CLAUDE_PLUGIN_ROOT}/skills/x/scripts/a.py" go'
    assert bad_script_lines(text) == [text]


def test_good_script_line_parsed():
    assert bad_script_lines(GOOD_CMD) == [] and script_commands(GOOD_CMD) == [("x", "a.py")]


def test_skill_script_pending_ok_missing_fails(tmp_path):
    body = f"# x\n\n## Quando usare questa skill\n\n{GOOD_CMD}\n"
    fm = {"allowed-tools": pc.ALLOWED_TOOLS}
    p = write_skill(tmp_path, "x", fm=fm, body=body)
    assert any("a.py" in m for m in check_skill(p, tmp_path, set(), set()))
    assert check_skill(p, tmp_path, {"skills/x/scripts/a.py"}, set()) == []
    s = tmp_path / "skills" / "x" / "scripts"
    s.mkdir()
    (s / "a.py").write_text("", encoding="utf-8")
    assert check_skill(p, tmp_path, set(), set()) == []


def test_skill_reference_missing(tmp_path):
    body = "# x\n\n## Quando usare questa skill\n\nVedi references/x.md\n"
    p = write_skill(tmp_path, "x", body=body)
    assert any("references/x.md" in m for m in check_skill(p, tmp_path, set(), set()))
    r = tmp_path / "skills" / "x" / "references"
    r.mkdir()
    (r / "x.md").write_text("", encoding="utf-8")
    assert check_skill(p, tmp_path, set(), set()) == []


def test_skill_allowed_tools_required(tmp_path):
    body = f"# x\n\n## Quando usare questa skill\n\n{GOOD_CMD}\n"
    p = write_skill(tmp_path, "x", body=body)
    assert any("allowed-tools" in m for m in check_skill(p, tmp_path, {"skills/x/scripts/a.py"}, set()))


def test_skill_too_long(tmp_path):
    body = "# team-protocol\n\n## Quando usare questa skill\n" + "riga\n" * 150
    p = write_skill(tmp_path, "team-protocol", body=body)
    assert any("righe" in m for m in check_skill(p, tmp_path, set(), set()))


def test_skill_dir_var_forbidden(tmp_path):
    body = "# x\n\n## Quando usare questa skill\n\n${CLAUDE_SKILL_DIR}\n"
    p = write_skill(tmp_path, "x", body=body)
    assert any("CLAUDE_SKILL_DIR" in m for m in check_skill(p, tmp_path, set(), set()))


def test_skill_command_must_be_invocable(tmp_path):
    p = write_skill(tmp_path, "x", fm={"user-invocable": True})
    assert check_skill(p, tmp_path, set(), set())
    assert check_skill(p, tmp_path, set(), {"x"}) == []


def test_pending_existing_script_flagged(tmp_path):
    s = tmp_path / "skills" / "x" / "scripts"
    s.mkdir(parents=True)
    (s / "a.py").write_text("", encoding="utf-8")
    assert check_pending({"skills/x/scripts/a.py"}, tmp_path)
    assert check_pending({"skills/x/scripts/b.py"}, tmp_path) == []
    assert check_pending({"bad/path.py"}, tmp_path)


def test_hooks_relative_path_rejected(tmp_path):
    (tmp_path / "hooks").mkdir()
    (tmp_path / "hooks" / "run.py").write_text("", encoding="utf-8")
    def hooks(args0, timeout=30):
        data = {"hooks": {"PostToolUse": [{"matcher": "Write|Edit", "hooks": [
            {"type": "command", "command": "python", "args": [args0], "timeout": timeout}]}]}}
        f = tmp_path / "hooks" / "hooks.json"
        f.write_text(json.dumps(data), encoding="utf-8")
        return f
    assert check_hooks(hooks("${CLAUDE_PLUGIN_ROOT}/hooks/run.py"), tmp_path) == []
    assert check_hooks(hooks("hooks/run.py"), tmp_path)
    assert check_hooks(hooks("${CLAUDE_PLUGIN_ROOT}/hooks/none.py"), tmp_path)
    assert check_hooks(hooks("${CLAUDE_PLUGIN_ROOT}/hooks/run.py", 90), tmp_path)


def test_python3_script_call_is_bad():
    text = "python3 /abs/skills/x/scripts/a.py --root x"
    assert bad_script_lines(text) == [text]
    text2 = 'python3 "${CLAUDE_PLUGIN_ROOT}/skills/x/scripts/a.py" --root "${CLAUDE_PROJECT_DIR}"'
    assert bad_script_lines(text2) == [text2]
