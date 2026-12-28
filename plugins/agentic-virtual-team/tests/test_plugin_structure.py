import re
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
    # fase 2A
    "acceptance-traceability",
    "api-engineer",
    "cloud-platform-engineer",
    "data-engineer",
    "dependency-manager",
    "dev-environment",
    "dynamic-security-testing",
    "e2e-quality",
    "integration-engineer",
    "mobile-engineer",
    "security-engineer",
    "test-data",
    # fase 2B
    "accessibility-ux",
    "architecture-design-pattern",
    "cicd-release",
    "compliance-regulatory",
    "data-encoding-format",
    "database-optimizer",
    "debugging-rca",
    "doc-api-contract",
    "git-branch-conflict",
    "induction-algorithmic",
    "integration-dependencies",
    "knowledge-security",
    "language-interoperability",
    "legacy-modernization",
    "localization",
    "performance-profiling",
    "pr-git-ops",
    "resource-concurrency",
    # fase 2C
    "domain-modeling",
    "feature-research",
    "iac-architect",
    "knowledge-curator",
    "mail-archive-analyst",
    "oversight-monitor",
    "prototyping",
    "risk-register",
    "technology-advisor",
    "threat-modeling",
    "ux-design",
    # fase 2D
    "ci-pipeline-engineer",
    "cloud-cost-finops",
    "container-orchestration",
    "delivery-lead",
    "deployment-orchestrator",
    "incident-response",
    "infrastructure-provisioning",
    "observability-sre",
    "supply-chain-security",
    "support-triage",
    "technical-writer",
    # fase 2E
    "porting-lead",
    "code-porting",
    "platform-porting",
    "database-porting",
    "port-equivalence-verifier",
    # fase 2F
    "ai-integration",
    "bi-reporting",
    "desktop-engineer",
    "embedded-iot",
    "ml-engineer",
    "on-prem-infrastructure",
    "product-analytics",
    "web-performance-seo",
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
    # fase 2A
    "acceptance-traceability",
    "api-engineering",
    "cloud-platform",
    "data-engineering",
    "dependency-management",
    "dev-environment",
    "dynamic-security-testing",
    "e2e-integration-testing",
    "integration-engineering",
    "mobile-engineering",
    "security-engineering",
    "test-data",
    # fase 2B
    "branch-conflicts",
    "doc-api-sync",
    "pr-gitops",
    "review-accessibility",
    "review-algorithms",
    "review-architecture",
    "review-cicd",
    "review-compliance",
    "review-concurrency",
    "review-data-encoding",
    "review-database",
    "review-integrations",
    "review-interop",
    "review-known-vulnerabilities",
    "review-legacy",
    "review-localization",
    "review-performance",
    "root-cause-analysis",
    # fase 2C
    "domain-modeling",
    "external-knowledge",
    "feature-research",
    "frontend-libraries",
    "iac-architecture",
    "mail-analysis",
    "oversight",
    "prototyping",
    "risk-register",
    "technology-advisory",
    "threat-modeling",
    "ux-design",
    # fase 2D
    "ci-pipeline",
    "containers-k8s",
    "deployment-strategy",
    "finops",
    "incident-response",
    "infrastructure-as-code",
    "observability-sre",
    "release-gate",
    "supply-chain",
    "support-triage",
    "technical-writing",
    # fase 2E
    "code-porting",
    "database-porting",
    "platform-porting",
    "port-equivalence",
    "porting-plan",
    # fase 2F
    "ai-integration",
    "bi-reporting",
    "desktop-engineering",
    "embedded-iot",
    "ml-engineering",
    "on-prem-infrastructure",
    "product-analytics",
    "web-performance-seo",
]
FULL = ["new-project", "feature", "fix", "review", "release", "port", "ingest-docs", "mail", "status", "resume"]
STUBS = ["studio", "business", "browser", "calibrate", "local-mode"]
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


@pytest.mark.parametrize("path", sorted((PLUGIN_ROOT / "skills/orchestrate-flow/references/flows").glob("*.md")),
                         ids=lambda p: p.stem)
def test_flow_pages_mark_missing_agents(path):
    """Il manager salta solo gli agenti segnati "(non nel nucleo)": il segno deve dire il vero."""
    installed = {p.stem.replace("-", "") for p in AGENT_FILES}
    text = path.read_text(encoding="utf-8")
    wrong = [name for name, mark in re.findall(r"`([A-Z][A-Za-z]+)`(,? ?\(?non nel nucleo)?", text)
             if (name.lower() in installed) == bool(mark)]
    assert wrong == []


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


@pytest.mark.parametrize("name", [n for n in FULL if n not in ("status", "mail")])
def test_flow_commands_load_manager_skills(name):
    _, body = pc.parse_frontmatter(PLUGIN_ROOT / "skills" / name / "SKILL.md")
    for s in ("team-protocol", "orchestrate-flow", "team-scheduler"):
        assert f"agentic-virtual-team:{s}" in body


def test_pending_header_names_only_open_plans():
    first = (TESTS / "pending-scripts.yaml").read_text(encoding="utf-8").splitlines()[0]
    assert "1C-4" in first and "1C-3" not in first


def test_readme_1c3_examples_use_team_memory_paths():
    import re
    text = (PLUGIN_ROOT / "README.md").read_text(encoding="utf-8")
    section = text.split("### Script di prodotto, architettura e wave", 1)[1].split("\n## ", 1)[0]
    bare = re.findall(r"(?<![\w./-])progetto/\S+", section)
    assert bare == []
    assert ".team-memory/progetto/requisiti/requisiti.md" in section
    assert ".team-memory/progetto/architettura/modello.mmd" in section


def test_wave_planning_rows_list_loading_codes():
    text = (PLUGIN_ROOT / "skills/wave-planning/SKILL.md").read_text(encoding="utf-8")
    rows = [line for line in text.splitlines()
            if line.startswith(("| `wave-graph.py", "| `wave-size.py"))]
    assert len(rows) == 2
    for row in rows:
        assert "`WAVES_NOT_FOUND`" in row and "`WAVE_INVALID`" in row
        assert "`--waves` obbligatorio" in row


def test_api_design_says_strings_are_clipped():
    text = (PLUGIN_ROOT / "skills/api-design/SKILL.md").read_text(encoding="utf-8")
    assert "non limita la dimensione dell'uscita" in text and "200 caratteri" in text
