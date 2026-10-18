from pathlib import Path

import pytest

import plugin_checks as pc

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent

NUCLEUS_AGENTS: list[str] = [
    "engineering-manager",
    "product-lead",
    "architecture-lead",
    "development-lead",
    "quality-lead",
    "model-budget-meta",
    "context-knowledge",
    "document-ingestion",
    "document-synthesis",
    "lessons-learned",
    "decision-scribe",
    "project-reporter",
    "team-evaluator",
    "requirements-elicitation",
    "requirements-quality",
    "architecture-modeling",
    "api-design",
    "devils-advocate",
    "wave-planner",
    "backend-engineer",
    "frontend-engineer",
    "playwright-test",
    "best-practice-idiomatic",
    "testing-regression",
    "security-sast",
    "refactoring-synthesizer",
]
NUCLEUS_SKILLS: list[str] = [
    "deterministic-checks",
    "team-protocol",
    "untrusted-content",
    "web-research-policy",
    "mcp-usage",
    "coordination-board",
    "dev-tracking",
    "tdd-cycle",
    "overengineering-guardrails",
    "induction-method",
    "orchestrate-flow",
    "team-scheduler",
    "rulings",
    "lead-planning",
    "user-checkpoint",
    "requirements-gate",
    "contract-first",
    "wave-execution",
    "reviewer-routing",
    "wave-exit-gate",
    "budget-control",
    "context-intake",
    "context-pack",
    "document-ingestion",
    "document-synthesis",
    "lessons-learned",
    "decision-journal",
    "project-reporting",
    "team-evaluation",
    "requirements-elicitation",
    "requirements-quality",
    "architecture-design",
    "api-design",
    "devils-advocate",
    "wave-planning",
    "backend-engineering",
    "frontend-engineering",
    "playwright-testing",
    "review-protocol",
    "review-best-practices",
    "practice-brief",
    "regression-testing",
    "review-security-sast",
    "patch-synthesis",
]
FULL = ["new-project", "feature", "fix", "review", "ingest-docs", "status", "resume"]
STUBS = ["port", "release", "mail", "studio", "business", "browser", "calibrate", "local-mode"]
COMMANDS = FULL + STUBS

AGENT_FILES = sorted((PLUGIN_ROOT / "agents").glob("*.md"))
SKILL_FILES = sorted((PLUGIN_ROOT / "skills").glob("*/SKILL.md"))
PENDING = pc.load_pending(TESTS / "pending-scripts.yaml")


@pytest.mark.parametrize("path", AGENT_FILES, ids=[p.stem for p in AGENT_FILES])
def test_agent(path):
    assert pc.check_agent(path, PLUGIN_ROOT) == []


@pytest.mark.parametrize("path", SKILL_FILES, ids=[p.parent.name for p in SKILL_FILES])
def test_skill(path):
    assert pc.check_skill(path, PLUGIN_ROOT, PENDING, set(COMMANDS)) == []


def test_agents_match_expected():
    assert {p.stem for p in AGENT_FILES} == set(NUCLEUS_AGENTS)


def test_skills_match_expected():
    assert {p.parent.name for p in SKILL_FILES} == set(NUCLEUS_SKILLS) | set(COMMANDS)


def test_hooks():
    hooks = PLUGIN_ROOT / "hooks" / "hooks.json"
    if not hooks.is_file():
        pytest.skip("hooks/hooks.json non presente")
    assert pc.check_hooks(hooks, PLUGIN_ROOT) == []


def test_pending_plans():
    assert pc.check_pending_plans(TESTS / "pending-scripts.yaml") == []


def test_pending_plans_rejects_generic(tmp_path):
    f = tmp_path / "p.yaml"
    f.write_text("skills/a/scripts/b.py: 1C", encoding="utf-8")
    assert pc.check_pending_plans(f)


def test_pending():
    assert pc.check_pending(PENDING, PLUGIN_ROOT) == []


@pytest.mark.parametrize("name", STUBS)
def test_stub_commands(name):
    meta, body = pc.parse_frontmatter(PLUGIN_ROOT / "skills" / name / "SKILL.md")
    assert meta.get("disable-model-invocation") is True and "non è ancora disponibile" in body


@pytest.mark.parametrize("name", [n for n in FULL if n != "status"])
def test_flow_commands_load_manager_skills(name):
    _, body = pc.parse_frontmatter(PLUGIN_ROOT / "skills" / name / "SKILL.md")
    for s in ("team-protocol", "orchestrate-flow", "team-scheduler"):
        assert f"agentic-virtual-team:{s}" in body
