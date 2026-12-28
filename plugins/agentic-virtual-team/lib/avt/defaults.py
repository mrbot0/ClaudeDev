"""Valori iniziali: parametri (profilo cloud), sovrascritture local, modelli."""

from avt.agents import AGENTS, DEFAULT_MODELS, SECURITY

MODEL_WEIGHTS: dict[str, float] = {
    "files": 0.15,
    "cross_module": 0.15,
    "open_design": 0.20,
    "risk_tags": 0.15,
    "context_size": 0.10,
    "history": 0.15,
    "novelty": 0.10,
}

# Le annotazioni tra parentesi del lessico ("sicuro (senza misura)") non fanno
# parte della parola cercata.
AMBIGUOUS_LEXICON: list[str] = [
    "veloce", "rapido", "facile", "semplice", "intuitivo", "user-friendly",
    "adeguato", "appropriato", "efficiente", "flessibile", "robusto", "moderno",
    "sicuro", "scalabile", "ecc.", "e/o", "TBD", "da definire", "possibilmente",
    "se possibile", "dovrebbe", "potrebbe", "circa", "alcuni", "molti", "pochi",
    "normalmente", "di solito",
    "fast", "easy", "simple", "intuitive", "user friendly", "adequate",
    "appropriate", "efficient", "flexible", "robust", "etc.", "and/or",
    "should", "could", "some", "many", "few", "usually",
]

CONFIRM_PATTERNS: list[str] = [
    "elimina", "cancella", "rimuovi", "svuota", "invia", "pubblica", "condividi",
    "paga", "acquista", "ordina", "conferma ordine", "trasferisci", "accetta",
    "autorizza", "disattiva", "chiudi account", "modifica password",
    "delete", "remove", "empty", "send", "submit", "publish", "share", "pay",
    "buy", "order", "checkout", "transfer", "accept", "authorize", "deactivate",
    "close account", "change password",
]

DEFAULT_PARAMETERS: dict[str, object] = {
    "qsi.weights.security": 0.18,
    "qsi.weights.algorithmic": 0.15,
    "qsi.weights.architecture": 0.10,
    "qsi.weights.concurrency": 0.10,
    "qsi.weights.testability": 0.08,
    "qsi.weights.interoperability": 0.08,
    "qsi.weights.database_performance": 0.08,
    "qsi.weights.compliance_accessibility": 0.08,
    "qsi.weights.idiomatic_integrations": 0.05,
    "qsi.weights.gitops_maintainability": 0.05,
    "qsi.weights.docs_localization": 0.05,
    "qsi.critical_security_cap": 0.50,
    "guardrails.small_n_threshold": 50,
    "guardrails.min_speedup_percent": 5,
    "guardrails.max_new_abstractions": 2,
    "findings.near_line_distance": 3,
    "frontend.bundle_max_kb": 300,
    "gates.blocking_severity": "important",
    "scheduler.max_active": 10,
    "scheduler.max_developers": 5,
    "wave.max_tasks": 5,
    "wave.max_plan_to_code_ratio": 1.0,
    "fix_loop.max_rounds": 5,
    "fix_loop.escalate_from_round": 4,
    "budget.run_max_tokens": 1000000,
    "models.thresholds.sonnet": 0.30,
    "models.thresholds.opus": 0.65,
    **{f"models.weights.{k}": v for k, v in MODEL_WEIGHTS.items()},
    "requirements.ambiguous_lexicon": AMBIGUOUS_LEXICON,
    "requirements.max_questions_per_turn": 7,
    "requirements.duplicate_threshold": 0.80,
    "context.slice_max_tokens.default": 12000,
    "lessons.similarity_threshold": 0.80,
    "lessons.promotion_min_projects": 2,
    "lessons.min_confidence": 0.60,
    "knowledge.max_age_days": 30,
    "decision_journal.min_impact": "medium",
    "risk.escalation_score": 12,
    "playwright.flaky_repeats": 3,
    "playwright.flaky_pass_rate": 0.99,
    "claims.stale_after_minutes": 45,
    "progress.stale_after_minutes": 30,
    "browser.confirm_patterns": CONFIRM_PATTERNS,
    "calibration.min_observations": 20,
    "calibration.max_step_percent": 10,
    "calibration.ema_alpha": 0.3,
    "prototyping.max_files": 15,
    "technology.eol_warning_months": 12,
    "practice_brief.max_lines": 80,
    "porting.float_tolerance": 1e-9,
    "porting.inputs_per_module": 200,
    "deploy.max_error_rate_increase": 0.5,
    "deploy.max_latency_increase": 0.20,
    "finops.alert_increase_percent": 10,
    "studio.max_words_per_slide": 40,
    "studio.min_font_pt": 14,
    "charts.max_pie_slices": 6,
    "charts.max_series": 5,
    "flowcharts.max_steps": 12,
    "business.max_sizing_gap": 0.50,
    "business.horizon_months": 36,
    "business.sensitivity_delta": 0.20,
    "business.idea_weights.impact": 0.6,
    "business.idea_weights.effort": 0.4,
}

LOCAL_OVERRIDES: dict[str, object] = {
    "scheduler.max_active": 3,
    "scheduler.max_developers": 2,
    "context.slice_max_tokens.default": 6000,
    "wave.max_tasks": 3,
    "fix_loop.max_rounds": 7,
}

TASK_TYPE_SHIFT: dict[str, int] = {
    "mechanical_edit": -1,
    "implement_from_plan": -1,
    "implement_with_design": 0,
    "integration": 0,
    "debug": 0,
    "review": 0,
    "review_small_diff": -1,
    "re_review": -1,
    "design": 1,
    "final_review": 1,
    "summarize": -1,
    "classify": -1,
}

# Gamme esplicite della sezione 15.1 del file 00: (min, default, max).
_EXPLICIT_RANGES: dict[str, tuple[str, str, str]] = {
    "EngineeringManager": ("sonnet", "opus", "opus"),
    "ProductLead": ("haiku", "sonnet", "opus"),
    "ArchitectureLead": ("sonnet", "opus", "opus"),
    "DevelopmentLead": ("haiku", "sonnet", "opus"),
    "RequirementsElicitation": ("sonnet", "opus", "opus"),
    "RequirementsQuality": ("sonnet", "opus", "opus"),
    "ArchitectureModeling": ("sonnet", "opus", "opus"),
    "WavePlanner": ("sonnet", "opus", "opus"),
    "BackendEngineer": ("haiku", "sonnet", "opus"),
    "FrontendEngineer": ("haiku", "sonnet", "opus"),
    "SecurityEngineer": ("sonnet", "opus", "opus"),
    "CodePorting": ("sonnet", "opus", "opus"),
    "DocumentIngestion": ("haiku", "haiku", "sonnet"),
    "DocumentSynthesis": ("haiku", "sonnet", "opus"),
    "DependencyManager": ("haiku", "haiku", "sonnet"),
    "ProjectReporter": ("haiku", "haiku", "sonnet"),
    "SecuritySAST": ("sonnet", "sonnet", "opus"),
    "BrowserOperator": ("sonnet", "sonnet", "opus"),
    "BrowserContext": ("haiku", "haiku", "sonnet"),
    "APIEngineer": ("haiku", "sonnet", "opus"),
    "IaCArchitect": ("sonnet", "opus", "opus"),
    "FeatureResearch": ("sonnet", "opus", "opus"),
    "OversightMonitor": ("sonnet", "sonnet", "opus"),
    # schede degli agenti, file 01-09
    "KnowledgeCurator": ("haiku", "sonnet", "sonnet"),
    "DecisionScribe": ("haiku", "sonnet", "sonnet"),
    "TeamEvaluator": ("haiku", "haiku", "sonnet"),
    "UXDesign": ("sonnet", "sonnet", "opus"),
    "Prototyping": ("haiku", "sonnet", "sonnet"),
    "DomainModeling": ("sonnet", "opus", "opus"),
    "DevilsAdvocate": ("sonnet", "opus", "opus"),
    "CloudPlatformEngineer": ("sonnet", "sonnet", "opus"),
    "DevEnvironment": ("haiku", "haiku", "sonnet"),
    "AcceptanceTraceability": ("haiku", "sonnet", "sonnet"),
    "TestData": ("haiku", "haiku", "sonnet"),
    "DatabasePorting": ("sonnet", "sonnet", "opus"),
    "PortEquivalenceVerifier": ("sonnet", "sonnet", "opus"),
    "DeploymentOrchestrator": ("sonnet", "sonnet", "opus"),
    "InfrastructureProvisioning": ("sonnet", "sonnet", "opus"),
    "IncidentResponse": ("sonnet", "sonnet", "opus"),
    "CloudCostFinOps": ("haiku", "haiku", "sonnet"),
    "SupportTriage": ("haiku", "haiku", "sonnet"),
    "TechnicalWriter": ("haiku", "haiku", "sonnet"),
    "AIIntegration": ("sonnet", "opus", "opus"),
    "EmbeddedIoT": ("sonnet", "sonnet", "opus"),
    "WebPerformanceSEO": ("haiku", "haiku", "sonnet"),
    "ProductAnalytics": ("haiku", "haiku", "sonnet"),
    "MLEngineer": ("sonnet", "opus", "opus"),
    "MarketResearch": ("sonnet", "sonnet", "opus"),
    "CompetitiveAnalysis": ("sonnet", "sonnet", "opus"),
    "BusinessEconomics": ("sonnet", "opus", "opus"),
    "BrandMarketingStrategist": ("sonnet", "opus", "opus"),
    "DocumentStudio": ("sonnet", "opus", "opus"),
    "ModelBudgetMeta": ("haiku", "haiku", "sonnet"),
    # revisori: file 06, sezione 3.2
    "InductionAlgorithmic": ("sonnet", "opus", "opus"),
    "BestPracticeIdiomatic": ("haiku", "haiku", "sonnet"),
    "IntegrationDependencies": ("haiku", "sonnet", "opus"),
    "ArchitectureDesignPattern": ("sonnet", "opus", "opus"),
    "ResourceConcurrency": ("sonnet", "sonnet", "opus"),
    "TestingRegression": ("haiku", "sonnet", "opus"),
    "DocAPIContract": ("haiku", "haiku", "sonnet"),
    "KnowledgeSecurity": ("sonnet", "sonnet", "opus"),
    "DataEncodingFormat": ("haiku", "sonnet", "opus"),
    "LanguageInteroperability": ("sonnet", "opus", "opus"),
    "DebuggingRCA": ("sonnet", "sonnet", "opus"),
    "RefactoringSynthesizer": ("sonnet", "opus", "opus"),
    "PRGitOps": ("haiku", "haiku", "sonnet"),
    "GitBranchConflict": ("sonnet", "sonnet", "opus"),
    "CICDRelease": ("haiku", "haiku", "sonnet"),
    "PerformanceProfiling": ("sonnet", "sonnet", "opus"),
    "DatabaseOptimizer": ("sonnet", "sonnet", "opus"),
    "AccessibilityUX": ("haiku", "haiku", "sonnet"),
    "Localization": ("haiku", "haiku", "sonnet"),
    "ComplianceRegulatory": ("sonnet", "sonnet", "opus"),
    "LegacyModernization": ("sonnet", "opus", "opus"),
}


def _build_ranges() -> dict[str, tuple[str, str, str]]:
    ranges: dict[str, tuple[str, str, str]] = {}
    for name in AGENTS:
        if name in _EXPLICIT_RANGES:
            ranges[name] = _EXPLICIT_RANGES[name]
        elif name in SECURITY:
            ranges[name] = ("sonnet", DEFAULT_MODELS[name], "opus")
        else:
            ranges[name] = ("haiku", DEFAULT_MODELS[name], "opus")
    return ranges


DEFAULT_MODEL_RANGES: dict[str, tuple[str, str, str]] = _build_ranges()
