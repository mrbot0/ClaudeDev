import pytest

SCRIPTS = ["skills/team-protocol/scripts/memory.py", "skills/coordination-board/scripts/claims.py",
           "skills/dev-tracking/scripts/progress.py", "skills/wave-execution/scripts/ledger.py",
           "skills/team-scheduler/scripts/scheduler.py", "skills/team-scheduler/scripts/model-select.py",
           "skills/user-checkpoint/scripts/approval.py",
           "skills/deterministic-checks/scripts/run-checks.py",
           "skills/orchestrate-flow/scripts/flow-profile.py",
           "skills/lead-planning/scripts/validate-assignment.py",
           "skills/wave-execution/scripts/task-brief.py",
           "skills/wave-execution/scripts/review-package.py",
           "skills/reviewer-routing/scripts/route-reviewers.py",
           "skills/contract-first/scripts/contracts-check.py",
           "skills/wave-exit-gate/scripts/wave-gate.py",
           "skills/orchestrate-flow/scripts/phase-gate.py",
           "skills/budget-control/scripts/budget.py",
           "skills/untrusted-content/scripts/injection-scan.py",
           "skills/web-research-policy/scripts/research-log.py",
           "skills/mcp-usage/scripts/mcp-health.py",
           "skills/context-intake/scripts/intake.py",
           "skills/document-ingestion/scripts/ingest.py",
           "skills/document-ingestion/scripts/hash.py",
           "skills/document-ingestion/scripts/completeness.py",
           "skills/document-synthesis/scripts/cite-check.py",
           "skills/document-synthesis/scripts/numbers-check.py",
           "skills/document-synthesis/scripts/contradiction-candidates.py",
           "skills/context-pack/scripts/repo-index.py",
           "skills/context-pack/scripts/pack-build.py",
           "skills/context-pack/scripts/slice.py",
           "skills/context-pack/scripts/delta.py",
           "skills/lessons-learned/scripts/lesson.py",
           "skills/decision-journal/scripts/decisions.py",
           "skills/decision-journal/scripts/relevance.py",
           "skills/decision-journal/scripts/summary-check.py",
           "skills/decision-journal/scripts/decision-conflicts.py",
           "skills/project-reporting/scripts/report-check.py",
           "skills/team-evaluation/scripts/metrics.py",
           "skills/team-evaluation/scripts/attribute-escapes.py",
           "skills/requirements-elicitation/scripts/req-doc.py",
           "skills/requirements-elicitation/scripts/req-id.py",
           "skills/requirements-elicitation/scripts/req-diff.py",
           "skills/architecture-design/scripts/arch-model-validate.py",
           "skills/architecture-design/scripts/trace-matrix.py",
           "skills/requirements-quality/scripts/req-lint.py",
           "skills/requirements-quality/scripts/req-coverage.py",
           "skills/requirements-quality/scripts/req-refs.py",
           "skills/architecture-design/scripts/adr.py",
           "skills/architecture-design/scripts/options-score.py",
           "skills/api-design/scripts/openapi-lint.py",
           "skills/api-design/scripts/api-breaking.py"]

READ_ONLY_COMMANDS = {
    "skills/team-protocol/scripts/memory.py": ["board-read", "--agent", "BackendEngineer"],
    "skills/coordination-board/scripts/claims.py": ["who-owns", "--file", "a.py"],
    "skills/dev-tracking/scripts/progress.py": ["now"],
    "skills/wave-execution/scripts/ledger.py": ["resume", "--wave", "W01"],
    "skills/team-scheduler/scripts/scheduler.py": ["status"],
    "skills/team-scheduler/scripts/model-select.py": ["explain", "--id", "MSEL-0001"],
    "skills/user-checkpoint/scripts/approval.py": ["pending"],
    "skills/deterministic-checks/scripts/run-checks.py": ["run", "--level", "1", "--files", "a.py"],
    "skills/orchestrate-flow/scripts/flow-profile.py": ["feature"],
    "skills/lead-planning/scripts/validate-assignment.py": ["validate", "piano.yaml", "--lead", "DevelopmentLead"],
    "skills/wave-execution/scripts/task-brief.py": ["docs/waves/wave-03-ordini.md", "W03-T02"],
    "skills/wave-execution/scripts/review-package.py": ["--base", "HEAD~1", "--head", "HEAD", "--task", "W03-T02"],
    "skills/reviewer-routing/scripts/route-reviewers.py": ["route", "--diff", "pacchetto.md"],
    "skills/contract-first/scripts/contracts-check.py": ["check", "--waves", "docs/waves/"],
    "skills/wave-exit-gate/scripts/wave-gate.py": ["check", "--wave", "W01"],
    "skills/orchestrate-flow/scripts/phase-gate.py": ["contesto"],
    "skills/budget-control/scripts/budget.py": ["check"],
    "skills/untrusted-content/scripts/injection-scan.py": ["scan", "a.md"],
    "skills/web-research-policy/scripts/research-log.py": [
        "close", "--id", "RS-0001", "--sources", "https://x", "--answer-file", "a.md"],
    "skills/mcp-usage/scripts/mcp-health.py": ["check", "--servers", "github"],
    "skills/context-intake/scripts/intake.py": ["missing"],
    "skills/document-ingestion/scripts/ingest.py": ["a.md"],
    "skills/document-ingestion/scripts/hash.py": ["a.md"],
    "skills/document-ingestion/scripts/completeness.py": ["--source", "SRC-0001"],
    "skills/document-synthesis/scripts/cite-check.py": ["pacchetto.md"],
    "skills/document-synthesis/scripts/numbers-check.py": ["pacchetto.md"],
    "skills/document-synthesis/scripts/contradiction-candidates.py": ["--sources", "SRC-0001"],
    "skills/context-pack/scripts/repo-index.py": ["build"],
    "skills/context-pack/scripts/pack-build.py": ["build", "--version", "1"],
    "skills/context-pack/scripts/slice.py": ["--agent", "BackendEngineer"],
    "skills/context-pack/scripts/delta.py": ["1", "2"],
    "skills/lessons-learned/scripts/lesson.py": ["promote-candidates"],
    "skills/decision-journal/scripts/decisions.py": ["collect", "--since", "2026-10-01"],
    "skills/decision-journal/scripts/relevance.py": ["--input", "decisioni.json"],
    "skills/decision-journal/scripts/summary-check.py": ["docs/riepilogo-progetto.md"],
    "skills/decision-journal/scripts/decision-conflicts.py": [],
    "skills/project-reporting/scripts/report-check.py": ["check", "m.md", "--kind", "status"],
    "skills/team-evaluation/scripts/metrics.py": [],
    "skills/team-evaluation/scripts/attribute-escapes.py": ["--defects", "d.json"],
    "skills/requirements-elicitation/scripts/req-doc.py": ["validate", "r.md"],
    "skills/requirements-elicitation/scripts/req-id.py": ["next", "BAD"],
    "skills/requirements-elicitation/scripts/req-diff.py": ["r1.md", "r2.md"],
    "skills/architecture-design/scripts/arch-model-validate.py": ["modello.mmd"],
    "skills/architecture-design/scripts/trace-matrix.py": ["--requirements", "r.md", "--model", "m.mmd"],
    "skills/requirements-quality/scripts/req-lint.py": ["r.md"],
    "skills/requirements-quality/scripts/req-coverage.py": ["r.md"],
    "skills/requirements-quality/scripts/req-refs.py": ["r.md"],
    "skills/architecture-design/scripts/adr.py": ["list"],
    "skills/architecture-design/scripts/options-score.py": ["--options", "a.yaml", "--weights", "p.yaml"],
    "skills/api-design/scripts/openapi-lint.py": ["c.yaml"],
    "skills/api-design/scripts/api-breaking.py": ["v1.yaml", "v2.yaml"],
}


@pytest.mark.parametrize("script", SCRIPTS)
def test_no_args_is_json_args_invalid(script, run_script, project_root):
    if not READ_ONLY_COMMANDS[script]:
        pytest.skip("script senza argomenti obbligatori")
    code, out = run_script(script)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
    assert set(out) >= {"tool", "version", "status", "summary", "details", "duration_ms"}


@pytest.mark.parametrize("script", SCRIPTS)
def test_missing_root_is_root_missing(script, run_script, tmp_path):
    code, out = run_script(script, *READ_ONLY_COMMANDS[script],
                           env={"AVT_PROJECT_ROOT": None,
                                "AVT_GENERAL_MEMORY": str(tmp_path / "general-memory")})
    assert code == 2
    assert out["status"] == "error"
    assert out["details"][0]["code"] == "ROOT_MISSING"
