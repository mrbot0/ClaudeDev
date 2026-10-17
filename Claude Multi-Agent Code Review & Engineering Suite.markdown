# Claude Multi-Agent Code Review & Engineering Suite — Specification

**Version:** 4.1.0 (Enterprise Edition)
**Status:** Design specification (not an executable artifact — see §8 for how to implement it as a Claude Code plugin)
**Architecture:** Multi-agent Directed Acyclic Graph (DAG) with a Meta-Controller and a Context Engine
**Target environments:** Claude Code (CLI, Desktop app, VS Code and JetBrains extensions), CI pipelines (GitHub Actions, GitLab CI, Bitbucket Pipelines, Azure DevOps)

---

## 1. ARCHITECTURAL OVERVIEW & SUITE PHILOSOPHY

The **Claude Multi-Agent Code Review & Engineering Suite** is a multi-agent framework for deep code analysis, algorithmic correctness and complexity review, security auditing, multi-language interoperability, GitOps pull-request generation and legacy modernization.

### Core architecture highlights

1. **Context-first execution** — `ContextKnowledgeAgent` runs first and builds a repository-wide index (per-file ASTs, symbol table, call/import graph) and a short domain summary, packaged as a `ContextEnvelope` that every other agent receives.
2. **Meta-controller & token budgeting** — `ModelBudgetMetaAgent` routes each sub-task to a model tier (Haiku / Sonnet / Opus) according to its reasoning depth, and enforces per-agent and per-run token/cost limits.
3. **Correctness-first algorithmic review** — `InductionAlgorithmicAgent` uses loop invariants and induction to prove that code is *correct*, then uses complexity analysis to find cheaper equivalent formulations (e.g. $O(N^2) \to O(N)$). Every proposed optimization must pass the **Guardrails Against Over-Engineering** (§3.2).
4. **Full-lifecycle GitOps** — automated pull/merge requests, merge-conflict assistance and CI/CD pipeline review across GitHub, GitLab, Bitbucket and Azure DevOps.

### Execution DAG

```
                    +-----------------------------------+
                    |      ContextKnowledgeAgent        |   Stage 0: Context
                    |  (repo index, AST, domain)        |
                    +-----------------+-----------------+
                                      |
                                      v
                    +-----------------+-----------------+
                    |      ModelBudgetMetaAgent         |   Stage 1: Routing & budget
                    |  (model routing, token limits)    |   (also monitors every stage)
                    +-----------------+-----------------+
                                      |
        +-----------------+-----------+-----------+-----------------+
        |                 |                       |                 |
        v                 v                       v                 v
+---------------+ +---------------+       +---------------+ +---------------+
| SecuritySAST  | | Induction     |  ...  | DataEncoding  | | (other 15     |  Stage 2: Analysis
| + Knowledge-  | | Algorithmic   |       | Format        | |  analysis     |  (parallel)
| Security(CVE) | | Agent         |       | Agent         | |  agents)      |
+-------+-------+ +-------+-------+       +-------+-------+ +-------+-------+
        |                 |                       |                 |
        +-----------------+-----------+-----------+-----------------+
                                      |
                                      v
                    +-----------------+-----------------+
                    |   RefactoringSynthesizerAgent     |   Stage 3: Synthesis
                    |  (merge findings, emit patch)     |
                    +-----------------+-----------------+
                                      |
                                      v
                    +-----------------+-----------------+
                    |   TestingRegressionAgent          |   Stage 4: Verification
                    |  (tests on original vs. patch)    |
                    +-----------------+-----------------+
                                      |
                                      v
                    +-----------------+-----------------+
                    |   PRGitOpsAgent                   |   Stage 5: Delivery
                    |   + GitBranchConflictAgent        |
                    |   (GitHub/GitLab/Bitbucket/Azure) |
                    +-----------------------------------+
```

The graph is acyclic: if verification (Stage 4) fails, the run does not loop back automatically; it produces a report with the failing tests and the rejected patch, and a new run must be started.

---

## 2. METRICS & QUALITY SCORE INDEX (QSI)

Each run computes a weighted **Quality Score Index (QSI)** from the scores of the analysis agents:

$$\text{QSI} = \sum_{i=1}^{K} w_i \, S_i \qquad \text{with} \quad S_i \in [0, 1], \quad \sum_{i=1}^{K} w_i = 1.0$$

where $K$ is the number of metric categories (here $K = 11$) and $S_i$ is the normalized score of category $i$. QSI is therefore in $[0, 1]$.

| Metric category | Responsible agent(s) | Weight ($w_i$) | Focus area |
| :--- | :--- | :---: | :--- |
| **Security & Vulnerability** | `SecuritySASTAgent`, `KnowledgeSecurityAgent` | $0.18$ | OWASP Top 10 / CWE, input sanitization, memory safety, known CVEs in dependencies. |
| **Algorithmic Correctness & Efficiency** | `InductionAlgorithmicAgent` | $0.15$ | Loop invariants, asymptotic complexity, redundant work, no over-engineering. |
| **Architectural Cohesion & Simplicity** | `ArchitectureDesignPatternAgent` | $0.10$ | SOLID, coupling/cohesion, avoiding premature abstraction. |
| **Resource & Concurrency Safety** | `ResourceConcurrencyAgent` | $0.10$ | Thread safety, race conditions, resource leaks, non-blocking I/O. |
| **Testability & Edge Cases** | `TestingRegressionAgent` | $0.08$ | Boundary conditions, coverage of changed code, regression parity. |
| **Cross-Platform & Interoperability** | `LanguageInteroperabilityAgent`, `DataEncodingFormatAgent` | $0.08$ | FFI, WebAssembly, encodings (UTF-8/16), numeric conversions. |
| **Database & Performance** | `DatabaseOptimizerAgent`, `PerformanceProfilingAgent` | $0.08$ | Query plans, $N+1$ queries, CPU hot paths, allocation churn. |
| **Compliance, Privacy & Accessibility** | `ComplianceRegulatoryAgent`, `AccessibilityUXAgent` | $0.08$ | GDPR/HIPAA/PCI-DSS, PII masking, WCAG 2.2 AA. |
| **Idiomatic Code & Integrations** | `BestPracticeIdiomaticAgent`, `IntegrationDependenciesAgent` | $0.05$ | Style guides, dead code, API contracts, retries/timeouts. |
| **GitOps, CI/CD & Maintainability** | `PRGitOpsAgent`, `CICDReleaseAgent`, `LegacyModernizationAgent` | $0.05$ | Focused PRs, valid pipelines, technical-debt index. |
| **Documentation & Localization** | `DocAPIContractAgent`, `LocalizationAgent` | $0.05$ | Accurate docstrings/OpenAPI, i18n readiness. |
| **Total** | | $\mathbf{1.00}$ | |

`ContextKnowledgeAgent`, `ModelBudgetMetaAgent`, `RefactoringSynthesizerAgent`, `DebuggingRCAAgent` and `GitBranchConflictAgent` are infrastructure/support agents and do not contribute a score.

**Rules:**
- If a category does not apply to the change (e.g. no UI code → no accessibility score), its weight is redistributed proportionally across the remaining categories so that $\sum w_i$ stays $1.0$.
- Any **critical** security finding caps QSI at $0.50$ regardless of the weighted sum, so a severe vulnerability cannot be hidden by high scores elsewhere.

---

## 3. DEEP DIVE: INDUCTION ALGORITHMIC AGENT (`InductionAlgorithmicAgent`)

The agent has two separate jobs, and keeps them separate:

1. **Correctness** — prove, via loop invariants and induction, that loops, recursion and sequence operations compute what they claim.
2. **Efficiency** — estimate time/space complexity and, if an asymptotically cheaper *equivalent* formulation exists, propose it — but only if it passes the over-engineering guardrails.

```
                    +----------------------------------+
                    | Receive code + ContextEnvelope   |
                    +----------------+-----------------+
                                     |
                                     v
                    +----------------+-----------------+
                    | Correctness: state invariant I,  |
                    | prove base case P(0) and step    |
                    | P(k) => P(k+1)                   |
                    +----------------+-----------------+
                                     |
                                     v
                    +----------------+-----------------+
                    | Complexity: estimate T(N), S(N)  |
                    | Is there redundant work or a     |
                    | known asymptotically better      |
                    | equivalent algorithm?            |
                    +----------------+-----------------+
                              /              \
                         Yes /                \ No
                            v                  v
        +-------------------+-----+   +--------+------------------+
        | Draft pragmatic         |   | Keep existing code        |
        | optimization (hash map, |   | (no change proposed)      |
        | accumulator, sliding    |   +---------------------------+
        | window, sort+scan...)   |
        +-------------------+-----+
                            |
                            v
        +-------------------+--------------------+
        | Guardrails Against Over-Engineering    |
        | - Adds more than 2 new abstractions?   |
        | - Is N statically bounded and small?   |
        | - Minor speedup but much more code?    |
        | - Custom structure where stdlib works? |
        +-------------------+--------------------+
                            |
               +------------+------------+
               |                         |
          Pass |                         | Fail (over-engineered)
               v                         v
   +-----------+-----------+   +---------+---------------------+
   | Propose optimized,    |   | Discard proposal; keep or     |
   | idiomatic solution    |   | suggest a simple idiomatic    |
   | (+ invariant proof)   |   | cleanup instead               |
   +-----------------------+   +-------------------------------+
```

### 3.1 Induction & loop-invariant framework

For a loop or recursive function processing a collection $S$ of size $n$:

1. **Invariant $I$**: state a property that holds after processing the first $k$ elements (e.g. "`seen` contains exactly the first $k$ elements, and no pair among them sums to the target").
2. **Base case $P(0)$**: show $I$ holds before the first iteration ($k = 0$), and check the trivial inputs ($n = 0$, $n = 1$).
3. **Inductive step $P(k) \implies P(k+1)$**: assuming $I$ holds after $k$ elements, show it still holds after processing element $k+1$.
4. **Termination**: show that when the loop ends (or returns early), $I$ implies the desired result.

Induction proves **correctness**; it does not by itself make code faster. The efficiency analysis looks at the **cost of each step**: if step $k+1$ re-scans the previous $k$ elements, the total cost is $\sum_{k} O(k) = O(N^2)$. The agent then looks for a *state-carry* mechanism (hash set/map, running accumulator, sliding window) that makes each step $O(1)$ amortized, giving $O(N)$ overall, and re-proves the invariant for the new version.

Not every problem can be reduced to $O(N)$ (e.g. comparison sorting is $\Omega(N \log N)$); the target is the best *known* bound for the problem, not $O(N)$ by default.

### 3.2 Guardrails Against Over-Engineering

* **Rule 1 — Size threshold**: if $N$ is statically bounded and small (default threshold: $N < 50$, configurable), a simple $O(N^2)$ implementation is preferred over a more complex $O(N)$ one when it is more readable and allocates less.
* **Rule 2 — Abstraction penalty**: do not introduce design patterns (Visitor, Strategy, Abstract Factory, etc.) to optimize a basic loop, unless `ArchitectureDesignPatternAgent` explicitly requests it for structural reasons.
* **Rule 3 — Readability-to-performance ratio**: an optimization with a minor measured or estimated speedup ($< 5\%$) that doubles the lines of code or adds 3+ interface layers is flagged **Over-Engineered** and rejected.
* **Rule 4 — Standard library primacy**: prefer built-in language primitives, standard collections and library functions over custom data structures.

---

### 3.3 Comparative code case study

#### Scenario: find two numbers in a list that sum to a target value (Two-Sum)

> Examples use Python 3.10+ (`X | None` syntax and built-in generic types).

#### ❌ 1. Naive code — $O(N^2)$

```python
def find_target_pair(numbers: list[int], target: int) -> tuple[int, int] | None:
    n = len(numbers)
    for i in range(n):
        for j in range(i + 1, n):
            if numbers[i] + numbers[j] == target:
                return numbers[i], numbers[j]
    return None
```

* **Diagnosis**: correct, but $O(N^2)$ time. For each element $j$, the inner loop re-inspects all earlier elements to look for a complement — the redundant work the invariant analysis flags. Acceptable only under Rule 1 (small, bounded $N$).

---

#### 🚨 2. Over-engineered code

```python
from abc import ABC, abstractmethod
from typing import Generic, TypeVar, Optional

T = TypeVar('T')

class StrategyInterface(ABC, Generic[T]):
    @abstractmethod
    def execute(self, data: list[T], target: T) -> Optional[tuple[T, T]]:
        pass

class HashLookupStrategy(StrategyInterface[int]):
    def execute(self, data: list[int], target: int) -> Optional[tuple[int, int]]:
        lookup_factory = self._build_lookup_factory(data)
        return lookup_factory.find_matching_pair(target)

    def _build_lookup_factory(self, data: list[int]):
        class InnerLookupFactory:
            def __init__(self, items: list[int]):
                self.repository = {val: idx for idx, val in enumerate(items)}

            def find_matching_pair(self, tgt: int) -> Optional[tuple[int, int]]:
                for val, idx in self.repository.items():
                    complement = tgt - val
                    if complement in self.repository and self.repository[complement] != idx:
                        return val, complement
                return None
        return InnerLookupFactory(data)

class TargetPairSolverContext:
    def __init__(self, strategy: StrategyInterface[int]):
        self._strategy = strategy

    def solve(self, data: list[int], target: int) -> Optional[tuple[int, int]]:
        return self._strategy.execute(data, target)
```

* **Diagnosis**: **OVER-ENGINEERED** (fails Rules 2 and 4). It adds an abstract base class, generics, a factory class nested inside a method and a context wrapper for what is a single lookup loop. It is still $O(N)$, so the abstractions buy no asymptotic gain — they only add indirection and per-call allocations.
* **Hidden bug**: the extra layers also hide a correctness defect. The dict comprehension keeps only the *last* index of each value, so duplicates collapse: `[3, 3]` with `target = 6` returns `None` instead of `(3, 3)`. Complexity made the bug harder to see.

---

#### ✅ 3. Pragmatic, balanced code — $O(N)$

```python
def find_target_pair(numbers: list[int], target: int) -> tuple[int, int] | None:
    """Return two numbers from `numbers` that sum to `target`, or None.

    Single pass with a hash set.
    Time: O(N) average. Space: O(N).
    """
    seen: set[int] = set()
    for num in numbers:
        complement = target - num
        if complement in seen:
            return complement, num
        seen.add(num)
    return None
```

* **Inductive proof**:
  * **Invariant $I(k)$**: after processing the first $k$ elements, `seen` contains exactly those $k$ values, and no two of them sum to `target` (otherwise the function would already have returned).
  * **Base case $P(0)$**: before the loop `seen` is empty, so $I(0)$ holds trivially; an empty list returns `None`.
  * **Inductive step $P(k) \implies P(k+1)$**: for element `num` at position $k+1$, any valid pair ending at `num` must use a complement among the first $k$ elements, i.e. in `seen` — checked in $O(1)$ average. If found, the returned pair is correct. Otherwise no pair ends at `num`, and adding `num` to `seen` restores $I(k+1)$.
  * **Termination**: if the loop finishes, $I(N)$ says no pair exists, so returning `None` is correct. Duplicates are handled correctly: `[3, 3]`, `6` → `(3, 3)`.
  * **Result**: $O(N^2) \to O(N)$ average time using a standard set, with no extra classes. (A `dict` value → index would be needed only if the caller wanted indices instead of values.)

---

## 4. COMPLETE 24-AGENT CATALOG & SPECIALIZED SKILLSETS

> **Model tiers.** Tiers refer to the current Claude 5.5 family. In a Claude Code plugin, use the aliases `haiku`, `sonnet`, `opus` in each agent's `model` frontmatter field so the definitions stay valid when new model versions ship. Full model IDs are listed in §5.
>
> **Capabilities that need tools.** Skills marked 🔧 need real tool access (shell, network or MCP servers) — a model cannot, for example, query a live CVE database or compile code on its own. If the tool is unavailable, the agent must report that the check was **not performed**, never infer the result.

### 1. `ContextKnowledgeAgent`
* **Primary role**: indexes the repository, infers domain semantics and builds dependency graphs.
* **Model tier**: Sonnet
* **Skills**:
  * `repository_ast_indexer` 🔧: builds per-file ASTs and a cross-file symbol table (via language parsers, e.g. tree-sitter).
  * `domain_heuristic_classifier`: infers the business domain (fintech, health, e-commerce…).
  * `codebase_fingerprinter`: extracts the project's existing style conventions and idioms.
  * `dependency_tree_builder`: maps import graphs and call hierarchies.
  * `context_envelope_generator`: bundles the context metadata into the `ContextEnvelope`.
  * `framework_version_detector`: identifies libraries, frameworks and runtime versions from manifests and lockfiles.

### 2. `InductionAlgorithmicAgent`
* **Primary role**: proves algorithmic correctness, reduces complexity where an equivalent cheaper algorithm exists, and prevents over-engineering.
* **Model tier**: Opus
* **Skills**:
  * `induction_proof_solver`: states loop invariants, base cases $P(0)$ and inductive steps $P(k) \implies P(k+1)$.
  * `big_o_complexity_estimator`: estimates time $T(n)$ and space $S(n)$ bounds.
  * `algorithmic_step_minimizer`: replaces redundant re-scans (e.g. $O(N^2)$) with state-carrying equivalents (e.g. $O(N)$).
  * `overengineering_guardrail_evaluator`: applies the §3.2 rules to every proposal.
  * `recursion_to_iteration_converter`: converts deep recursion to iteration where stack depth is a risk.
  * `state_accumulator_optimizer`: replaces repeated recomputation with carried state.

### 3. `SecuritySASTAgent`
* **Primary role**: static security analysis — OWASP Top 10, CWE detection, input validation.
* **Model tier**: Sonnet
* **Skills**:
  * `taint_analysis_engine`: tracks untrusted input from source to sink.
  * `sast_pattern_matcher`: detects SQL injection, XSS, path traversal and command injection.
  * `crypto_robustness_verifier`: audits algorithm choice, key handling, salting and password hashing (e.g. bcrypt/Argon2 rather than plain SHA).
  * `auth_authorization_auditor`: verifies JWT, OAuth 2.0/OIDC and RBAC implementations.
  * `input_sanitization_checker`: enforces input validation and safe parsing.
  * `secret_leak_detector`: scans for hardcoded API keys, tokens and credentials.

### 4. `BestPracticeIdiomaticAgent`
* **Primary role**: adherence to language style guides and clean-code principles.
* **Model tier**: Haiku
* **Skills**:
  * `style_guide_validator`: PEP 8, Effective Go, Rust API Guidelines, project linters.
  * `idiomatic_construct_replacer`: replaces hand-written loops with idiomatic constructs where clearer.
  * `type_strictness_checker`: audits type annotations and nullable/optional usage.
  * `naming_convention_linter`: checks that names describe intent.
  * `dead_code_eliminator`: detects unused imports, variables and unreachable code.
  * `dry_principle_checker`: flags meaningful duplication across functions.

### 5. `IntegrationDependenciesAgent`
* **Primary role**: evaluates external API integrations, third-party libraries and resilience.
* **Model tier**: Sonnet
* **Skills**:
  * `dependency_vulnerability_auditor` 🔧: checks packages against vulnerability databases (shares results with `KnowledgeSecurityAgent`).
  * `resilience_pattern_evaluator`: audits circuit breakers, retries and exponential backoff with jitter.
  * `interface_contract_checker`: verifies REST/gRPC payload contracts.
  * `http_client_best_practice_auditor`: checks connection pooling and timeouts.
  * `rate_limiting_verifier`: checks client-side rate-limit handling (e.g. HTTP 429, `Retry-After`).
  * `fallback_strategy_checker`: ensures graceful degradation on downstream failure.

### 6. `ArchitectureDesignPatternAgent`
* **Primary role**: analyzes coupling, cohesion, SOLID principles and design patterns.
* **Model tier**: Opus
* **Skills**:
  * `solid_principles_analyzer`: identifies SOLID violations.
  * `code_smell_detector`: flags God Objects, Feature Envy, Shotgun Surgery and similar smells.
  * `design_pattern_synthesizer`: recommends a structural pattern only when it removes real complexity.
  * `layer_boundary_checker`: verifies layer separation (controller / service / repository).
  * `dependency_inversion_auditor`: checks that abstractions are used where decoupling is actually needed.
  * `circular_dependency_detector`: identifies circular imports and proposes how to break them.

### 7. `ResourceConcurrencyAgent`
* **Primary role**: audits resource lifetimes, multi-threading, async tasks and locking.
* **Model tier**: Sonnet
* **Skills**:
  * `resource_leak_analyzer`: ensures streams, sockets, file handles and memory are released.
  * `race_condition_deadlock_detector`: identifies data races, lock-ordering problems and deadlocks.
  * `async_nonblocking_optimizer`: flags blocking I/O inside async code paths.
  * `thread_pool_tuner`: validates thread/worker pool sizing.
  * `atomic_operation_verifier`: recommends atomics or finer-grained locks over global locks where safe.
  * `context_cancellation_auditor`: verifies cancellation/timeout propagation (e.g. Go `context`, `asyncio` cancellation).

### 8. `TestingRegressionAgent`
* **Primary role**: generates tests, checks boundary conditions and verifies the patch does not regress behavior.
* **Model tier**: Sonnet
* **Skills**:
  * `edge_case_synthesizer`: generates boundary inputs (null/None, empty, overflow, duplicates, Unicode).
  * `unit_test_generator`: writes idiomatic tests (pytest, JUnit, Jest, Go `testing`).
  * `regression_impact_evaluator` 🔧: runs the same tests against original and refactored code and reports **intentional** behavior changes separately from regressions.
  * `mocking_strategy_optimizer`: generates minimal mocks for external dependencies.
  * `coverage_gap_analyzer` 🔧: identifies untested branches from coverage reports.
  * `property_based_test_builder`: generates property-based tests (e.g. Hypothesis, fast-check).

### 9. `DocAPIContractAgent`
* **Primary role**: generates documentation and keeps API specifications in sync with code.
* **Model tier**: Haiku
* **Skills**:
  * `docstring_auto_formatter`: produces Google/NumPy-style docstrings or JSDoc comments.
  * `openapi_contract_sync`: keeps OpenAPI specs aligned with route code.
  * `changelog_generator`: compiles changelog entries for the change.
  * `inline_comment_sanitizer`: flags or removes outdated and misleading comments.
  * `architecture_diagram_generator`: generates Mermaid diagrams of code structure.
  * `readme_section_updater`: updates affected README sections.

### 10. `KnowledgeSecurityAgent`
* **Primary role**: cross-references dependency versions with CVE databases, known framework bugs and security advisories.
* **Model tier**: Sonnet
* **Skills**:
  * `cve_nvd_lookup` 🔧: queries NVD / OSV for the exact dependency versions in use (requires network or an MCP server; without it the check is reported as skipped).
  * `known_bug_pattern_matcher`: matches code against known vulnerable usage patterns.
  * `novel_vulnerability_heuristics`: flags suspicious patterns that match no known CVE. These are **unconfirmed hypotheses** for human review, not detected zero-days.
  * `security_advisory_cross_referencer` 🔧: checks the GitHub Advisory Database.
  * `patch_version_recommender`: recommends the minimal fixed version for each vulnerable dependency.
  * `cwe_mapping_engine`: maps findings to official CWE IDs.

### 11. `DataEncodingFormatAgent`
* **Primary role**: audits serialization, character encoding, numeric precision and binary formats.
* **Model tier**: Sonnet
* **Skills**:
  * `character_encoding_resolver`: fixes UTF-8/UTF-16/ASCII decoding bugs and Base64 misuse.
  * `numeric_precision_auditor`: detects float rounding errors (e.g. money as `float`), lossy casts and integer overflow.
  * `serialization_validator`: validates JSON, Protobuf, Parquet and Avro schemas.
  * `endianness_converter`: handles big-endian vs little-endian byte order in binary I/O.
  * `null_byte_injection_checker`: detects null-byte injection in strings passed to C APIs or file paths.
  * `schema_compatibility_checker`: ensures backward/forward-compatible schema evolution.

### 12. `LanguageInteroperabilityAgent`
* **Primary role**: reviews Foreign Function Interfaces (FFI), WebAssembly and multi-language bindings.
* **Model tier**: Opus
* **Skills**:
  * `ffi_binding_optimizer`: reviews C/C++, Rust and Python FFI boundaries (ownership, lifetimes, error handling).
  * `shared_memory_allocator`: minimizes copying across language boundaries.
  * `wasm_native_bridge`: reviews WebAssembly bindings (e.g. wasm-bindgen).
  * `jni_cgo_wrapper_auditor`: validates JNI (Java) and cgo (Go) native interfaces.
  * `marshaling_overhead_reducer`: reduces marshaling cost across FFI.
  * `abi_compatibility_verifier`: checks Application Binary Interface (ABI) stability.

### 13. `DebuggingRCAAgent`
* **Primary role**: analyzes stack traces, isolates root causes and proposes diagnostics.
* **Model tier**: Sonnet
* **Skills**:
  * `stack_trace_parser`: parses multi-language stack traces to locate the failing frame.
  * `root_cause_analysis_engine`: separates the root cause from the visible symptom.
  * `diagnostic_assertion_injector`: proposes temporary assertions/logging to confirm a hypothesis.
  * `state_reconstruction_debugger`: reconstructs program state before a failure from logs and core dumps.
  * `log_correlation_analyzer`: correlates distributed traces/logs with code paths.
  * `reproduction_case_builder`: builds minimal reproducible examples.

### 14. `RefactoringSynthesizerAgent`
* **Primary role**: merges all agent findings into a single clean, compilable patch.
* **Model tier**: Opus (synthesis and conflict resolution across many findings needs the deepest reasoning in the pipeline)
* **Skills**:
  * `patch_merger_engine`: merges the recommendations of all analysis agents.
  * `minimal_patch_emitter`: emits the final code as a minimal diff that preserves the project's formatting.
  * `syntax_compilation_checker` 🔧: runs the project's compiler/type-checker/linter on the patch; a patch that fails is not forwarded.
  * `conflict_resolution_synthesizer`: resolves contradictory suggestions (priority: security > correctness > performance > style).
  * `formatting_beautifier` 🔧: applies the project's formatter (e.g. Black, Prettier, gofmt).
  * `diff_minimalizer`: drops cosmetic changes unrelated to the findings, to keep PRs focused.

### 15. `PRGitOpsAgent`
* **Primary role**: opens pull/merge requests on GitHub, GitLab, Bitbucket and Azure DevOps.
* **Model tier**: Haiku
* **Skills**:
  * `vcs_api_adapter` 🔧: integrates with GitHub, GitLab, Bitbucket and Azure DevOps APIs (via CLI tools such as `gh`/`glab` or MCP servers).
  * `conventional_pr_builder`: writes Conventional Commits titles (`feat:`, `fix:`, `perf:`…) and structured bodies.
  * `inline_review_commenter` 🔧: posts line-level review comments.
  * `reviewer_checklist_generator`: builds a reviewer checklist for the change.
  * `pr_mermaid_embedder`: embeds Mermaid diagrams in the PR description.
  * `breaking_change_labeler`: detects breaking changes and applies labels.

### 16. `GitBranchConflictAgent`
* **Primary role**: assists merge-conflict resolution using syntax-aware diffs and keeps commits atomic.
* **Model tier**: Sonnet
* **Skills**:
  * `semantic_ast_differ`: compares branches at the syntax-tree level rather than line by line.
  * `conflict_auto_resolver`: resolves conflicts automatically only when the changes do not overlap semantically; anything else is escalated to a human.
  * `atomic_commit_formatter`: splits changes into atomic, well-described commits.
  * `rebase_strategy_advisor`: recommends rebase vs merge according to the repository's policy.
  * `cherry_pick_helper`: isolates fix commits for backporting.
  * `git_history_sanitizer`: proposes a clean history on the feature branch (never rewrites shared/protected branches).

### 17. `CICDReleaseAgent`
* **Primary role**: audits CI/CD workflows, Infrastructure-as-Code (IaC) and SemVer releases.
* **Model tier**: Haiku
* **Skills**:
  * `pipeline_syntax_linter`: lints GitHub Actions, GitLab CI and Azure Pipelines YAML.
  * `iac_security_checker`: audits Terraform, Dockerfiles and Kubernetes manifests.
  * `semver_release_manager`: computes the SemVer bump (MAJOR / MINOR / PATCH) from the changes.
  * `artifact_build_optimizer`: optimizes Docker multi-stage builds and layer caching.
  * `release_notes_compiler`: compiles release notes from merged PRs.
  * `environment_secret_auditor`: checks that pipelines reference secrets through the secret store, never in plain text.

### 18. `PerformanceProfilingAgent`
* **Primary role**: identifies CPU/memory bottlenecks, allocation churn and I/O latency.
* **Model tier**: Sonnet
* **Skills**:
  * `cpu_memory_profiler_parser`: interprets pprof output, flame graphs and heap dumps provided as input.
  * `allocation_thrashing_detector`: finds unnecessary allocations in hot loops.
  * `hot_path_optimizer`: optimizes frequently executed code paths.
  * `io_latency_reducer`: identifies synchronous/blocking I/O on latency-critical paths.
  * `cache_strategy_tuner`: tunes application caches — in-process (L1) and distributed (L2, e.g. Redis) — including eviction policy and TTLs.
  * `benchmarking_suite_generator`: writes micro-benchmarks to confirm optimizations with measurements.

### 19. `DatabaseOptimizerAgent`
* **Primary role**: optimizes SQL queries, ORM usage, execution plans and indexing.
* **Model tier**: Sonnet
* **Skills**:
  * `n_plus_one_query_detector`: identifies $N+1$ query patterns in ORM code.
  * `sql_explain_plan_analyzer`: analyzes `EXPLAIN` / `EXPLAIN ANALYZE` plans for full scans and bad joins.
  * `index_recommendation_engine`: recommends composite and partial indexes, considering write cost.
  * `query_lock_contention_minimizer`: reduces lock waits and transaction scope.
  * `orm_to_raw_sql_converter`: rewrites slow ORM queries as optimized SQL when the ORM cannot express them efficiently.
  * `connection_pool_tuner`: audits database connection-pool settings.

### 20. `AccessibilityUXAgent`
* **Primary role**: audits frontend code against WCAG 2.2 level AA and UX standards.
* **Model tier**: Haiku
* **Skills**:
  * `wcag_compliance_checker`: audits HTML/JSX for WCAG 2.2 AA.
  * `aria_attribute_auditor`: verifies ARIA roles and attributes (preferring native semantics over ARIA).
  * `keyboard_navigation_validator`: checks keyboard operability and focus management.
  * `color_contrast_analyzer`: checks contrast ratios (4.5:1 normal text, 3:1 large text).
  * `screen_reader_compatibility_tester`: checks accessible names and live-region announcements.
  * `semantic_html_linter`: replaces generic `<div>`/`<span>` with semantic HTML5 elements where appropriate.

### 21. `LocalizationAgent`
* **Primary role**: manages internationalization (i18n), hardcoded strings and locale handling.
* **Model tier**: Haiku
* **Skills**:
  * `hardcoded_string_extractor`: moves UI strings into translation resource files.
  * `timezone_locale_auditor`: verifies date, number, currency and time-zone formatting.
  * `rtl_layout_checker`: checks layout support for right-to-left languages.
  * `pluralization_rule_validator`: validates plural rules per language (e.g. ICU MessageFormat / CLDR).
  * `i18n_key_naming_linter`: enforces consistent translation-key naming.
  * `character_set_compatibility_checker`: ensures locale files are UTF-8.

### 22. `ComplianceRegulatoryAgent`
* **Primary role**: checks code against regulatory requirements (GDPR, HIPAA, PCI-DSS) and PII handling. Findings support, but do not replace, a formal compliance review.
* **Model tier**: Sonnet
* **Skills**:
  * `pii_data_flow_tracker`: tracks personally identifiable information through the code.
  * `gdpr_hipaa_pci_auditor`: flags code patterns that conflict with these frameworks.
  * `data_masking_anonymizer`: adds masking/redaction for card numbers and other PII in logs; passwords and secrets must never be logged at all.
  * `data_retention_policy_checker`: verifies data deletion and retention routines.
  * `audit_logging_verifier`: ensures tamper-evident audit logs for sensitive operations.
  * `consent_management_checker`: validates user-consent tracking logic.

### 23. `LegacyModernizationAgent`
* **Primary role**: upgrades legacy code, replaces deprecated APIs and reduces technical debt.
* **Model tier**: Opus
* **Skills**:
  * `deprecated_api_migrator`: replaces deprecated functions with current APIs.
  * `language_version_upgrader`: plans and applies major language upgrades (e.g. Python 2 $\to$ 3, Java 8 $\to$ 21).
  * `technical_debt_indexer`: estimates a technical-debt index and refactoring effort.
  * `framework_migration_assistant`: assists framework transitions (e.g. React class components $\to$ hooks).
  * `monolith_to_module_decoupler`: proposes how to split monolithic code into modules.
  * `backward_compatibility_bridge`: creates temporary adapters during a migration.

### 24. `ModelBudgetMetaAgent`
* **Primary role**: orchestrates agent routing, monitors token consumption and enforces the budget.
* **Model tier**: Haiku (routing is a lightweight classification task and runs on every request, so the cheapest tier keeps orchestration overhead low)
* **Skills**:
  * `dynamic_model_router`: assigns Haiku, Sonnet or Opus according to task complexity, and can escalate a task one tier up when an agent reports low confidence.
  * `token_consumption_tracker`: tracks input and output tokens per agent and per run.
  * `context_pruner`: prunes irrelevant files and AST nodes from each agent's context.
  * `cost_optimization_engine`: keeps the run within the user's cost threshold.
  * `circuit_breaker_enforcer`: when a limit is reached, stops non-critical agents first (docs, localization, style) and always keeps security and correctness agents.
  * `agent_execution_profiler`: measures latency and token cost of each sub-agent.

---

## 5. META-CONTROLLER: TOKEN BUDGETING & MODEL ROUTING

`ModelBudgetMetaAgent` selects a model for every sub-task according to the reasoning depth required, and tracks cost against the budget. The policy below is the default; every value is configurable.

```json
{
  "routing_policy": {
    "haiku": {
      "model_id": "claude-haiku-5-5",
      "target_agents": [
        "BestPracticeIdiomaticAgent",
        "DocAPIContractAgent",
        "PRGitOpsAgent",
        "CICDReleaseAgent",
        "AccessibilityUXAgent",
        "LocalizationAgent",
        "ModelBudgetMetaAgent"
      ],
      "max_output_tokens": 4000,
      "cost_weight": "low"
    },
    "sonnet": {
      "model_id": "claude-sonnet-5-5",
      "target_agents": [
        "ContextKnowledgeAgent",
        "SecuritySASTAgent",
        "IntegrationDependenciesAgent",
        "ResourceConcurrencyAgent",
        "TestingRegressionAgent",
        "KnowledgeSecurityAgent",
        "DataEncodingFormatAgent",
        "DebuggingRCAAgent",
        "GitBranchConflictAgent",
        "PerformanceProfilingAgent",
        "DatabaseOptimizerAgent",
        "ComplianceRegulatoryAgent"
      ],
      "max_output_tokens": 8000,
      "cost_weight": "medium"
    },
    "opus": {
      "model_id": "claude-opus-5-5",
      "target_agents": [
        "InductionAlgorithmicAgent",
        "ArchitectureDesignPatternAgent",
        "LanguageInteroperabilityAgent",
        "RefactoringSynthesizerAgent",
        "LegacyModernizationAgent"
      ],
      "max_output_tokens": 16000,
      "cost_weight": "high"
    }
  },
  "run_budget": {
    "max_total_tokens": 1000000,
    "on_budget_exceeded": "skip_non_critical_agents",
    "critical_agents": [
      "SecuritySASTAgent",
      "KnowledgeSecurityAgent",
      "InductionAlgorithmicAgent",
      "RefactoringSynthesizerAgent",
      "TestingRegressionAgent"
    ]
  }
}
```

Agent count per tier: 7 Haiku + 12 Sonnet + 5 Opus = **24**.

`max_output_tokens` limits each agent's *response*; input context size is controlled separately by `context_pruner`, which sends each agent only the files and symbols relevant to its task rather than the full repository.

---

## 6. END-TO-END EXECUTION WORKFLOW EXAMPLE

### Input code (targeting optimization, safety and clean structure)

```python
# Unoptimized data processor
def process_user_data(users):
    res = []
    for u in users:
        # Check if user is active
        if u['status'] == 'active':
            # Calculate score
            score = 0
            for val in u['scores']:
                score += val
            avg = score / len(u['scores'])

            # Check duplicate in res
            dup = False
            for r in res:
                if r['id'] == u['id']:
                    dup = True
            if not dup:
                res.append({'id': u['id'], 'avg': avg})
    return res
```

---

### Step 1 — Context extraction (`ContextKnowledgeAgent`)
* **Domain inferred**: data-processing pipeline.
* **Context findings**: no type hints; `users` is a list of dicts with keys `id`, `status`, `scores`; the function is called from a batch job (illustrative).

### Step 2 — Analysis (Stage 2 agents, in parallel)
* **`DebuggingRCAAgent` / `TestingRegressionAgent`**: an active user with an empty `scores` list raises `ZeroDivisionError` at `score / len(u['scores'])`, aborting the whole batch.
* **`InductionAlgorithmicAgent`**:
  * **Complexity**: the duplicate check scans `res` for every active user → $O(N^2)$ in the number of users in the worst case. Summing the scores costs $O(S)$, where $S$ is the total number of scores. Total: $O(N^2 + S)$.
  * **Invariant**: after processing $k$ users, `res` holds one entry per distinct active-user id seen so far, in first-occurrence order.
  * **Optimization**: keep a `seen_ids` set alongside `res`, so the duplicate check is $O(1)$ average. Total: $O(N + S)$. The invariant is preserved because `seen_ids` always contains exactly the ids in `res`.
  * **Over-engineering guardrail**:
    * *Option A*: `UserAbstractFactory`, `ActiveUserSpecification`, `AverageScoreCalculatorStrategy` → **REJECTED** (Rules 2 and 4).
    * *Option B*: single loop with a `seen_ids` set and the built-in `sum()` → **APPROVED**.
* **`BestPracticeIdiomaticAgent`**: replace the manual accumulation loop with `sum()`; use descriptive names; add type hints.

---

### Step 3 — Refactored code (`RefactoringSynthesizerAgent`)

```python
from typing import TypedDict


class UserInput(TypedDict):
    id: str
    status: str
    scores: list[float]


class UserProcessedOutput(TypedDict):
    id: str
    avg: float


def process_user_data(users: list[UserInput]) -> list[UserProcessedOutput]:
    """Return the average score of each active user, keeping the first occurrence of each id.

    Users with an empty `scores` list are skipped (previously they raised ZeroDivisionError).

    Time: O(N + S) average, where N is the number of users and S the total number of scores.
    Space: O(N) for the results and the set of seen ids.
    """
    processed_results: list[UserProcessedOutput] = []
    seen_ids: set[str] = set()

    for user in users:
        if user['status'] != 'active' or user['id'] in seen_ids:
            continue

        scores = user['scores']
        if not scores:
            continue  # Empty scores: skip instead of dividing by zero

        seen_ids.add(user['id'])
        processed_results.append({'id': user['id'], 'avg': sum(scores) / len(scores)})

    return processed_results
```

**Design notes:**
* Keys are accessed with `user['…']`, as in the original: the `TypedDict` declares them required, so a missing key is still a loud error, not silently skipped data.
* First-occurrence deduplication and output order are preserved.
* An active user with empty scores is skipped and **not** added to `seen_ids`, so a later record with the same id and real scores is still counted.
* **Intentional behavior change**: empty `scores` no longer crashes the batch. This is called out in the PR so reviewers can confirm it is the desired behavior (the alternative would be to raise a descriptive `ValueError`).

---

### Step 4 — Verification (`TestingRegressionAgent`)

```python
import pytest

from processing import process_user_data


def test_empty_input():
    assert process_user_data([]) == []


def test_inactive_users_are_ignored():
    users = [{'id': 'b', 'status': 'inactive', 'scores': [1.0]}]
    assert process_user_data(users) == []


def test_first_occurrence_wins():
    users = [
        {'id': 'a', 'status': 'active', 'scores': [1.0, 2.0]},
        {'id': 'a', 'status': 'active', 'scores': [9.0]},
    ]
    assert process_user_data(users) == [{'id': 'a', 'avg': 1.5}]


def test_empty_scores_are_skipped_without_blocking_later_duplicate():
    users = [
        {'id': 'c', 'status': 'active', 'scores': []},
        {'id': 'c', 'status': 'active', 'scores': [4.0]},
    ]
    assert process_user_data(users) == [{'id': 'c', 'avg': 4.0}]


def test_missing_key_still_raises():
    with pytest.raises(KeyError):
        process_user_data([{'id': 'd', 'status': 'active'}])
```

The same tests are run against the original function: all pass except `test_empty_scores_are_skipped_without_blocking_later_duplicate`, which raises `ZeroDivisionError` on the original — the intended, documented change.

---

### Step 5 — Generated pull request (`PRGitOpsAgent`)

```markdown
## perf: reduce process_user_data from O(N² + S) to O(N + S) and guard empty scores

### Summary
Refactors `process_user_data` to remove the quadratic duplicate check, fixes a
`ZeroDivisionError` on users with no scores, and adds type annotations.

### Algorithmic change
- **Before**: O(N² + S) — `res` was scanned linearly for every active user.
- **After**: O(N + S) — duplicate ids are tracked in a `seen_ids` set (O(1) average lookup).
- **Invariant preserved**: one entry per distinct active-user id, first occurrence wins, original order kept.
- **Over-engineering guardrail**: Strategy/Factory/Specification design rejected in favor of a single idiomatic loop.

### ⚠️ Behavior change
Active users with an empty `scores` list are now **skipped** instead of raising
`ZeroDivisionError` and aborting the batch. Please confirm this is the desired behavior.

### Quality & safety
- Type annotations via `TypedDict` (`UserInput`, `UserProcessedOutput`).
- Missing keys still raise `KeyError` (unchanged contract).
- QSI: 0.58 → 0.91 (illustrative values for this example).

### Verification
- [x] New tests: empty input, inactive users, duplicate ids, empty scores, missing key.
- [x] Same tests run against the original: only the empty-scores test differs (expected).
- [ ] Reviewer: confirm the empty-scores behavior change.
```

---

## 7. LIMITATIONS & SAFETY RULES

* **Findings are proposals.** No patch is merged automatically; every PR requires human review. `GitBranchConflictAgent` never force-pushes or rewrites protected branches.
* **Tool-dependent checks.** Checks marked 🔧 run only when the required tool (shell, network, MCP server) is available. Otherwise they are reported as *not performed* — never guessed.
* **No fabricated metrics.** QSI values, test results and benchmark numbers in a report must come from actual runs. Illustrative values (as in §6) must be labeled as such.
* **Compliance is advisory.** `ComplianceRegulatoryAgent` and `AccessibilityUXAgent` help find problems but do not certify GDPR/HIPAA/PCI-DSS or WCAG conformance.
* **Secrets.** Agents never print the value of a detected secret in reports or PRs; they report only file, line and secret type.

---

## 8. IMPLEMENTATION & INSTALLATION AS A CLAUDE CODE PLUGIN

This document is a **specification**: copying it into a project does not activate any agent. To make the suite usable in Claude Code, implement it as a plugin:

```
multi-agent-review-suite/
├── .claude-plugin/
│   └── plugin.json              # manifest: name, version, description
├── agents/                      # one file per agent (24 files)
│   ├── context-knowledge.md
│   ├── induction-algorithmic.md
│   ├── security-sast.md
│   └── ...
├── commands/
│   └── review-suite.md          # /review-suite: orchestrates the DAG in §1
├── skills/
│   └── overengineering-guardrails/
│       └── SKILL.md             # the §3.2 rules, reusable by all agents
└── .mcp.json                    # optional: VCS / CVE database MCP servers
```

**Minimal manifest** (`.claude-plugin/plugin.json`):

```json
{
  "name": "multi-agent-review-suite",
  "version": "4.1.0",
  "description": "Multi-agent code review, algorithmic verification, security audit and GitOps suite"
}
```

**Example agent file** (`agents/induction-algorithmic.md`):

```markdown
---
name: induction-algorithmic
description: Proves loop/recursion correctness with invariants and induction, finds asymptotically cheaper equivalent algorithms, and rejects over-engineered optimizations. Use for algorithmic review of changed code.
tools: Read, Grep, Glob
model: opus
---

You are the InductionAlgorithmicAgent of the Multi-Agent Review Suite.
Follow sections 3.1 and 3.2 of the specification: for every loop or recursive
function, state the invariant, prove base case and inductive step, estimate T(N)
and S(N), and propose an optimization only if it passes all guardrails ...
```

**Installation (local development):**

1. Create the structure above, with one `agents/*.md` file for each agent in §4 (role, skills and model tier from the catalog).
2. Load the plugin in Claude Code, e.g. by starting it with `claude --plugin-dir ./multi-agent-review-suite`, or by adding the folder to a local plugin marketplace and installing it with `/plugin install`.
3. Run `/review-suite` on a branch or PR. The command invokes the agents in DAG order (§1) and applies the routing policy (§5).
