"""`pipeline-lint.py`, `pipeline-dryrun.py` e `secret-refs.py` (P7), con strumenti finti."""
import json
import time
from pathlib import Path

import pytest
from fakes import FakeRunner

from avt import pipelines, plainsecrets, tools, yamldocs
from avt.errors import AvtError

SKILL = Path(__file__).resolve().parents[1] / "skills/ci-pipeline"
LINT = "skills/ci-pipeline/scripts/pipeline-lint.py"
DRYRUN = "skills/ci-pipeline/scripts/pipeline-dryrun.py"
REFS = "skills/ci-pipeline/scripts/secret-refs.py"
GH, GL = ".github/workflows/ci.yml", ".gitlab-ci.yml"
AZ, BB = "azure-pipelines.yml", "bitbucket-pipelines.yml"


def put(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return rel


def refs(root, rel, text, **options):
    put(root, rel, text)
    status, details, extra = pipelines.secret_refs(root, rel, **options)
    return status, [d.code for d in details], details, extra


def codes(root, rel, text, **options):
    return refs(root, rel, text, **options)[:2]


def project(root, text):
    put(root, ".team-memory/config/project.yaml", "schema_version: 1\n" + text)


def declare(root, rel, production=(), other=()):
    project(root, "checks: {pipelines: {'%s': {production: %s, other: %s}}}\n"
            % (rel, json.dumps(list(production)), json.dumps(list(other))))


def gh(job, **extra):
    return "on: push\njobs:\n" + job


def web(line, more=""):
    return gh(f"  web:\n    runs-on: x\n{more}    steps:\n      - run: {json.dumps(line)}\n")


GH_PROD = "  deploy:\n    runs-on: x\n    steps:\n      - run: helm upgrade app . -f values-prod.yaml\n"
GL_BODY = "go:\n  stage: deploy\n  environment: {name: production}\n  script: [./go.sh]\n"
GL_ASK = "  rules: [{if: $CI_COMMIT_BRANCH == 'main', when: manual}]\n"
GL_PROD = GL_BODY + GL_ASK
AZ_OK = "- job: ok\n  pool: server\n  steps:\n  - task: ManualValidation@1\n    inputs: {onTimeout: reject}\n"
AZ_GO = "- job: go\n  dependsOn: ok\n  steps: [{script: ./go.sh}]\n"
AZ_ENV = ("- deployment: go\n  environment: production\n  strategy:\n    runOnce:\n      deploy:\n"
          "        steps: [{script: ./go.sh}]\n")
BB_GO = "{name: go, deployment: production, trigger: manual, script: [./go.sh]}"


def bb(*steps, group="branches: {main: [%s]}"):
    return "pipelines: {" + group % ", ".join(steps) + "}\n"


# ---------------------------------------------------------------- lavori da classificare
SLIPPED = [  # casi della revisione, e lavori senza parole sospette: nessuno deve passare in silenzio
    (GH, web("docker compose -f docker-compose.prod.yml up -d --build")),
    (GH, web("npm run build && npx vercel --prod")),
    (GH, web("npx vercel --prod", "    environment: staging\n")),
    (GH, web("export ENV=production\n./deploy.sh", "    environment: staging\n")),
    (GH, gh("  test-and-deploy:\n    runs-on: x\n    steps: [{run: npm test}, {run: ./go.sh}]\n")),
    (GH, web("./rilancia.sh")), (GH, web("aws lambda update-function-code --function-name api")),
    (GL, "t:\n  script: [make]\n"), (AZ, "steps: [{script: make}]\n"), (BB, bb("{step: {script: [make]}}")),
    (GH, web("npx sls run --stage $STAGE")), (GH, web("./go.sh ${{ vars.TARGET }}")),
    (GH, web("./go.sh $env:TARGET")), (GH, web("./go.sh $run")),
    (GH, web("./go.sh", "    env: {PROD_HOST: x}\n")), (GL, "go:\n  script: [./go.sh $STAGE]\n  stage: test\n"),
    (GL, "go:\n  extends: .a\n.a:\n  extends: .manca\n  script: [make]\n"), (GH, "env: {TARGET: production}\n" + web("./go.sh")),
    (GH, web("./go.sh ${{ matrix.t }}", "    strategy: {matrix: {t: [staging, production]}}\n")),
    (GH, web("helm upgrade api ./chart --set test.enabled=false")), (GH, web("kubectl --context live get pod")),
    (GH, web("aws ecs update-service --cluster prod --health-check-grace-period 60")),
    (".github/actions/ship/action.yml", "runs: {using: composite, steps: [{run: ./go.sh production, shell: bash}]}\n"),
    (GH, gh("  web:\n    runs-on: x\n    steps: [{uses: ./.github/actions/invio}]\n")),
    (GH, gh("  web:\n    uses: ./.github/workflows/x.yml\n")),
    (GL, "go:\n  script: [!reference [.x, script]]\n"), (GL, "before_script: [./go.sh production]\ngo:\n  script: [make]\n"),
    (GL, "default: {before_script: [./go.sh production]}\ngo:\n  script: [make]\n"),
    (GL, "variables: {STAGE: production}\ngo:\n  script: [./go.sh $STAGE]\n"),
    (GL, "go:\n  script: [./go.sh]\n  parallel: {matrix: [{E: [staging, production]}]}\n"),
    (GL, "workflow: {rules: [{if: $CI_COMMIT_TAG, variables: {ENV: production}}]}\ngo:\n  script: [./go.sh]\n"),
    (GL, "go:\n  script: [./go.sh]\n  rules: [{if: $CI_COMMIT_TAG, variables: {ENV: production}}]\n"),
    (GL, "include: [{component: x/y@1}]\n"), (GL, "go:\n  extends: .manca\n  script: [make]\n"),
    (GL, "go:\n  trigger: {include: b.yml}\n"), (GL, ".p: &p [./go.sh production]\ngo:\n  script: [make, *p]\n"),
    (GL, ".p: {script: [./go.sh production]}\ngo:\n  extends: .p\n"),
    (AZ, "jobs:\n- template: x.yml\n"), (AZ, "steps:\n- template: x.yml\n"), (AZ, "extends: {template: x.yml}\n"),
    (AZ, "stages:\n- template: x.yml\n"), (AZ, "variables: [{template: v.yml}]\nsteps: [{script: make}]\n"),
    (AZ, "variables: {STAGE: production}\nsteps: [{script: ./go.sh $(STAGE)}]\n"),
    (AZ, "steps: [{script: ./go.sh $(STAGE)}]\n"), (AZ, "steps: [{task: AzureWebApp@1, inputs: {appName: acme}}]\n"),
    (AZ, "stages:\n- stage: a\n  variables: {T: production}\n  jobs: [{job: b, steps: [{script: ./go.sh}]}]\n"),
    (AZ, "jobs:\n- ${{ if eq(parameters.x, 'y') }}:\n  - job: b\n    steps: [{script: ./go.sh prod}]\n"),
    (BB, bb("{step: {script: [{pipe: 'a/b:2.1.0', variables: {CLUSTER_NAME: prod}}]}}")),
    (BB, bb("{step: {type: pipeline, custom: vai}}")), (BB, bb("{step: {script: [make], after-script: [./go.sh prod]}}")),
    (BB, bb("{variables: [{name: V}]}", "{step: {script: [./go.sh $V]}}", group="custom: {r: [%s]}")),
    (BB, "pipelines: {default: {import: 'x:y:z'}}\n"), (BB, "pipelines: {custom: {r: {import: 'x:y:z'}}}\n"),
    (BB, bb("{stage: {name: prod, steps: [{step: {script: [./go.sh]}}]}}"))]


@pytest.mark.parametrize("rel,text", SLIPPED)
def test_a_possible_release_must_be_classified(project_root, rel, text):
    declare(project_root, rel)
    status, found, details, extra = refs(project_root, rel, text)
    assert (status, found) == ("not_run", ["JOB_NOT_CLASSIFIED"]), details
    names = list(extra["jobs"][rel])
    assert set(extra["jobs"][rel].values()) == {"?"} and all(name in details[0].message for name in names)
    declare(project_root, rel, other=names)  # chi legge il file ha deciso
    assert codes(project_root, rel, text) == ("pass", [])
    declare(project_root, rel, production=names)
    status, found = codes(project_root, rel, text)
    assert status != "pass" and set(found) <= {"PROD_WITHOUT_APPROVAL_GATE", "APPROVAL_NOT_VERIFIABLE"}


GH_ACTION = ".github/workflows/action.yml"
AZ_LINT, GL_LINT = "- job: lint\n  steps: [{script: make}]\n", "lint:\n  script: [make]\n"
BB_LINT = "{step: {name: lint, script: [make]}}"


@pytest.mark.parametrize("rel,text,lint,unseen", [  # dove dovrebbe esserci un lavoro e non si legge
    (AZ, "jobs:\n" + AZ_LINT + "- ${{ parameters.go }}\n", "lint", ["${{ parameters.go }}"]),
    (AZ, "jobs:\n" + AZ_LINT + "- 7\n-\n", "lint", ["voce non leggibile", "voce non leggibile#2"]),
    (AZ, "jobs:\n" + AZ_LINT + "- ${{ if x }}: ${{ parameters.go }}\n", "lint", ["${{ parameters.go }}"]),
    (AZ, "jobs:\n" + AZ_LINT + "steps: [{script: x}]\n", "lint", ["steps"]),
    (AZ, "jobs:\n" + AZ_LINT + "${{ if x }}:\n  stages: []\n", "lint", ["${{ if x }}"]),
    (AZ, "stages:\n- ${{ parameters.go }}\n- stage: a\n  jobs: [{job: lint, steps: [{script: x}]}]\n", "a/lint",
     ["${{ parameters.go }}"]),
    (AZ, "stages:\n- {stage: b, jobs: '${{ parameters.go }}'}\n- stage: a\n  jobs: [{job: lint, steps: [{script: x}]}]\n",
     "a/lint", ["b/${{ parameters.go }}"]),
    (AZ, "stages:\n- stage: b\n- stage: a\n  jobs: [{job: lint, steps: [{script: x}]}]\n", "a/lint", ["b"]),
    (AZ, "stages: ${{ parameters.go }}\njobs:\n" + AZ_LINT, "lint", ["${{ parameters.go }}"]),
    (GL, GL_LINT + "go: !reference [.p]\n.p: {script: [x]}\n", "lint", ["go"]), (GL, GL_LINT + "go:\n", "lint", ["go"]),
    (GL, GL_LINT + "go: [x]\n", "lint", ["go"]), (GL, GL_LINT + "spec:\n  script: [x]\n", "lint", ["spec"]),
    (GH, web("make").replace("web:", "lint:") + "  go: x\n  via:\n", "lint", ["go", "via"]),
    (BB, bb(BB_LINT, "x"), "branches/main/lint", ["branches/main/2.1"]),
    (BB, bb(BB_LINT, "{step: x}", "{parallel: {steps: x}}"), "branches/main/lint", ["branches/main/2.1", "branches/main/3.1"]),
    (BB, bb(BB_LINT, "{stage: {steps: [{parallel: [{step: %s}]}]}}" % BB_GO), "branches/main/lint", ["branches/main/2.1"]),
    (BB, bb(BB_LINT, "{parallel: {steps: [{stage: {steps: [{step: %s}]}}]}}" % BB_GO), "branches/main/lint",
     ["branches/main/2.1"]),
    (BB, bb(BB_LINT, "{stage: {name: s}}"), "branches/main/lint", ["branches/main/2.1"])])
def test_what_cannot_be_read_is_listed(project_root, rel, text, lint, unseen):
    declare(project_root, rel, other=[lint])
    status, found, details, extra = refs(project_root, rel, text)
    assert (status, found) == ("not_run", ["JOB_NOT_CLASSIFIED"]), details
    assert extra["jobs"][rel] == {lint: "other", **dict.fromkeys(unseen, "?")}
    declare(project_root, rel, production=unseen, other=[lint])
    assert codes(project_root, rel, text)[0] != "pass"


@pytest.mark.parametrize("rel,text", [(GH, "on: push\njobs: x\n"), (GH, "on: push\njobs: [{a: b}]\n"),
                                      (AZ, "jobs: ${{ parameters.go }}\n"), (AZ, "${{ if x }}: {jobs: []}\n"),
                                      (GL, "spec: {script: [./go.sh]}\n")])
def test_unreadable_file_is_not_a_pass(project_root, rel, text):
    declare(project_root, rel)
    assert codes(project_root, rel, text) == ("not_run", ["JOB_NOT_CLASSIFIED"])


def test_every_file_of_the_workflows_folder_is_a_flow(project_root):
    declare(project_root, GH_ACTION, other=["web"])
    text = web("./go.sh", "    environment: production\n")
    assert codes(project_root, GH_ACTION, text) == ("fail", ["JOB_MISCLASSIFIED"])


def test_gitlab_header(project_root):
    declare(project_root, GL, other=["lint"])
    assert codes(project_root, GL, "spec: {inputs: {a: {}}}\n---\n" + GL_LINT) == ("pass", [])
    declare(project_root, GL, other=["lint"])
    text = "spec: {inputs: {a: {}}}\ngo: {script: [x]}\n---\n" + GL_LINT  # non è la sola chiave
    assert codes(project_root, GL, text) == ("not_run", ["JOB_NOT_CLASSIFIED"])


@pytest.mark.parametrize("rel,text,name", [
    (GH, web("./go.sh", "    environment: ${{ matrix.t }}\n"), "web"),
    (GH, web("./go.sh", "    environment: {name: 'app-${{ inputs.t }}'}\n"), "web"),
    (GL, "go:\n  environment: $STAGE\n  script: [x]\n", "go"),
    (GL, "go:\n  environment: !reference [.p, environment]\n  script: [x]\n", "go"),
    (AZ, "jobs:\n" + AZ_ENV.replace("production", "$(t)"), "go")])
def test_calculated_environment_in_other_is_declared(project_root, rel, text, name):
    declare(project_root, rel, other=[name])
    assert codes(project_root, rel, text) == ("not_run", ["PIPELINE_NOT_EVALUATED"])


@pytest.mark.parametrize("line", [
    "python manage.py check --deploy --settings=app.settings.production", "npm ci --production", "npm publish",
    "kubectl rollout status deployment/api --context prod", "helm diff upgrade api . -f values-prod.yaml",
    "RAILS_ENV=production bundle exec rake assets:precompile", "dotnet publish -c Release -o out",
    "curl -fsS https://prod.example.com/health", "kubectl diff -f k8s/prod", "terraform workspace select prod",
    "echo \"Deploy to production avviato\"", "terraform validate envs/prod", "kustomize build overlays/prod",
    "helm template . -f values-prod.yaml", "rsync -a out/ public/", "git diff --name-only origin/production",
    "npm test -- deploy.production.spec.ts", "NODE_ENV=production npm run build && ./deploy.sh staging"])
def test_a_common_command_never_fails(project_root, line):
    assert codes(project_root, GH, web(line)) == ("not_run", ["JOB_NOT_CLASSIFIED"])
    declare(project_root, GH, other=["web"])
    assert codes(project_root, GH, web(line)) == ("pass", [])


def test_a_job_added_later_is_seen(project_root):
    text = web("make")
    declare(project_root, GH, other=["web"])
    assert codes(project_root, GH, text) == ("pass", [])
    status, found, details, extra = refs(project_root, GH, text + "  nuovo:\n    runs-on: x\n    steps: [{run: ./x.sh}]\n")
    assert (status, found) == ("not_run", ["JOB_NOT_CLASSIFIED"])
    assert "nuovo" in details[0].message and "web" not in details[0].message
    assert extra["jobs"] == {GH: {"web": "other", "nuovo": "?"}}


@pytest.mark.parametrize("rel,text", [(GL, ".x: {script: [./go.sh production]}\n"), (AZ, "pool: x\n"),
                                      (BB, "pipelines: {}\n"), (GH, "on: push\n")])
def test_a_file_without_jobs_is_not_evaluated(project_root, rel, text):
    declare(project_root, rel)
    assert codes(project_root, rel, text) == ("not_run", ["PIPELINE_NOT_EVALUATED"])


def test_declaration_errors(project_root):
    text = web("make")
    for lists in ({"production": ["manca"]}, {"other": ["manca"]}, {"production": ["web"], "other": ["web"]}):
        declare(project_root, GH, **lists)
        status, found = codes(project_root, GH, text)
        assert status == "error" and "CONFIG_INVALID" in found
    # un errore di configurazione non nasconde un segreto
    declare(project_root, GH, production=["manca"])
    status, found = codes(project_root, GH, web("make --password Zx81hunter2"))
    assert status == "fail" and set(found) == {"CONFIG_INVALID", "PLAINTEXT_SECRET", "JOB_NOT_CLASSIFIED"}
    for value in ("x", "[a]", "{a: b}", "{a: {produzione: [b]}}", "{a: {other: b}}", "{a: {other: [1]}}"):
        project(project_root, f"checks: {{pipelines: {value}}}\n")
        with pytest.raises(AvtError) as error:
            codes(project_root, GH, text)
        assert error.value.code == "CONFIG_INVALID"


@pytest.mark.parametrize("rel,text,name", [
    (GH, web("./go.sh", "    environment: production\n"), "web"), (GL, GL_PROD, "go"),
    (AZ, "jobs:\n" + AZ_ENV, "go"), (BB, bb("{step: %s}" % BB_GO), "branches/main/go")])
def test_production_environment_cannot_be_declared_other(project_root, rel, text, name):
    declare(project_root, rel, other=[name])
    assert codes(project_root, rel, text) == ("fail", ["JOB_MISCLASSIFIED"])


@pytest.mark.parametrize("env,expected", [
    ("review/$CI_COMMIT_REF_SLUG", ("pass", [])), ("preview/$A", ("pass", [])),
    ("$A/review/x", ("not_run", ["PIPELINE_NOT_EVALUATED"])), ("reviews$A", ("not_run", ["PIPELINE_NOT_EVALUATED"])),
    ("review/production-$A", ("fail", ["JOB_MISCLASSIFIED"]))])
def test_computed_environment_in_other(project_root, env, expected):
    declare(project_root, GL, other=["anteprima"])
    assert codes(project_root, GL, f"anteprima:\n  script: [./go.sh]\n  environment: {env}\n") == expected


def test_jobs_with_the_same_name_are_told_apart(project_root):
    step = "{step: {name: a, script: [./go.sh prod]}}"
    declare(project_root, BB, other=["branches/main/a", "branches/main/a#3"])
    status, found, details, _ = refs(project_root, BB, bb(step, step, step))
    assert (status, found) == ("not_run", ["JOB_NOT_CLASSIFIED"]) and "/a#2" in details[0].message
    # un nome scritto uguale a quello dato al secondo non lo copre
    declare(project_root, BB, other=["branches/main/a", "branches/main/a#2"])
    fake = step.replace("name: a", "name: 'a#2'")
    status, found, details, _ = refs(project_root, BB, bb(fake, step, step))
    assert (status, found) == ("not_run", ["JOB_NOT_CLASSIFIED"]) and "/a#3" in details[0].message


# ---------------------------------------------------------------- approvazione: una forma per piattaforma
FAIL, DOUBT = ("fail", ["PROD_WITHOUT_APPROVAL_GATE"]), ("not_run", ["APPROVAL_NOT_VERIFIABLE"])


def judged(root, rel, text, *production):
    declare(root, rel, production)
    jobs = refs(root, rel, text)[3]["jobs"][rel]
    declare(root, rel, production, [name for name in jobs if name not in production])
    return codes(root, rel, text)


@pytest.mark.parametrize("extra,expected", [
    ("", FAIL), ("    environment: production\n", DOUBT), ("    environment: {name: prod-eu, url: x}\n", DOUBT),
    ("    environment: ${{ inputs.env }}\n", DOUBT), ("    needs: ok\n", DOUBT), ("    needs: altro\n", FAIL)])
def test_github(project_root, extra, expected):
    text = web("./go.sh", extra) + ("  ok:\n    runs-on: x\n    environment: approval\n    steps: [{run: x}]\n"
                                    "  altro:\n    runs-on: x\n    needs: ok\n    steps: [{run: x}]\n")
    assert judged(project_root, GH, text, "web") == expected


def test_github_flows_and_actions_decide_elsewhere(project_root):
    assert judged(project_root, GH, gh("  web:\n    uses: a/b/.github/workflows/x.yml@v1\n"), "web") == DOUBT
    action = ".github/actions/ship/action.yml"
    assert judged(project_root, action, "runs: {using: composite, steps: [{run: x}]}\n", "runs") == DOUBT


def test_production_environment_is_judged_even_if_not_declared(project_root):
    def found(rel, text):
        declare(project_root, rel)
        status, seen = codes(project_root, rel, text)
        assert "JOB_NOT_CLASSIFIED" in seen
        return status, [c for c in seen if c != "JOB_NOT_CLASSIFIED"]
    assert found(GL, GL_BODY) == FAIL
    assert found(GL, GL_PROD) == ("not_run", [])
    assert found(BB, bb("{stage: {deployment: production, steps: [{step: {script: [x]}}]}}")) == FAIL
    assert found(GL, ".b: {environment: {name: production}}\ngo:\n  extends: .b\n  script: [x]\n"
                     "  environment: {url: x}\n") == FAIL


@pytest.mark.parametrize("extra,expected", [
    (GL_ASK, ("pass", [])), ("", FAIL), ("  when: delayed\n", FAIL), ("  rules: [{if: $A}]\n", FAIL),
    ("  when: manual\n", ("pass", [])), ("  when: manual\n  extends: .b\n", DOUBT),
    ("  when: manual\n  allow_failure: false\n", ("pass", [])), ("  when: manual\n  allow_failure: true\n", DOUBT),
    ("  when: manual\n  allow_failure: {exit_codes: 1}\n", DOUBT), ("  when: manual\n  allow_failure: false\n  only: [main]\n", DOUBT),
    (GL_ASK + "  allow_failure: false\n", DOUBT), ("  when: manual\n  only: [main]\n", DOUBT),
    ("  when: manual\n  except: [main]\n", DOUBT), ("  when: manual\n  rules: [{if: $A}]\n", DOUBT),
    ("  when: manual\n  rules: []\n", DOUBT), ("  when: manual\n  rules: !reference [.m, rules]\n", DOUBT),
    ("  rules: [{if: $A, when: manual}, {when: never}]\n", DOUBT),
    ("  rules: [{if: $A, when: manual}, {if: $B}]\n", DOUBT), ("  rules: [{when: manual}]\n", DOUBT),
    ("  rules: [{if: $A, when: manual, allow_failure: true}]\n", DOUBT), (GL_ASK + "  allow_failure: true\n", DOUBT),
    (GL_ASK + "  when: always\n", DOUBT), (GL_ASK + "  extends: .b\n", DOUBT), (GL_ASK + "  only: [main]\n", DOUBT),
    ("  rules:\n  - !reference [.m, rules]\n", DOUBT), ("  extends: .manual\n", DOUBT), ("  extends: .manca\n", DOUBT), ("  extends: .c\n", DOUBT),
    ("  extends: .b\n", FAIL), ("  needs: [ok]\n", DOUBT), ("  needs: [{job: ok, optional: true}]\n", DOUBT),
    ("  needs: []\n", FAIL)])
def test_gitlab(project_root, extra, expected):
    ok = "ok:\n  stage: test\n  script: [x]\n  when: manual\n.b: {tags: [a]}\n.manual: {when: manual}\n.c: {extends: .manca}\n"
    assert judged(project_root, GL, ok + GL_BODY + extra, "go") == expected


def test_gitlab_stop_jobs_start_alone(project_root):
    stop = "giu:\n  environment: {name: production, action: stop}\n  script: [x]\n  when: manual\n"
    assert judged(project_root, GL, stop, "giu") == DOUBT
    assert judged(project_root, GL, stop.replace("  when: manual\n", ""), "giu") == FAIL
    named = GL_PROD.replace("{name: production}", "{name: production, on_stop: giu}") + stop.replace(", action: stop", "")
    assert judged(project_root, GL, named, "go", "giu") == DOUBT


def test_gitlab_other_files_and_shared_approvals(project_root):
    assert judged(project_root, GL, "include: [{local: a.yml}]\n" + GL_PROD, "go") == DOUBT
    assert judged(project_root, GL, "include: [{local: a.yml}]\n" + GL_BODY + "  when: manual\n", "go") == DOUBT
    # il sì a un lavoro di una fase prima, che ferma quelle dopo, può non riguardare questo
    ask = "ok:\n  stage: test\n  script: [x]\n  when: manual\n  allow_failure: false\n"
    assert judged(project_root, GL, ask + GL_BODY, "go") == DOUBT
    assert judged(project_root, GL, "ok:\n  script: [x]\n" + GL_ASK + GL_BODY, "go") == DOUBT
    assert judged(project_root, GL, "spec: {inputs: {a: {default: b}}}\n---\n" + GL_BODY, "go") == FAIL


@pytest.mark.parametrize("old,new,expected", [
    ("", "", ("pass", [])), ("  dependsOn: ok\n", "", DOUBT), ("reject", "resume", DOUBT),
    ("    inputs: {onTimeout: reject}\n", "", DOUBT), ("pool: server", "pool: {name: a}", DOUBT),
    ("  pool: server\n", "  pool: server\n  condition: eq(1, 2)\n", DOUBT),
    ("    inputs", "    condition: eq(1, 2)\n    inputs", DOUBT), ("    inputs", "    enabled: false\n    inputs", DOUBT),
    ("  dependsOn: ok\n", "  dependsOn: ok\n  condition: always()\n", DOUBT),
    ("  dependsOn: ok\n", "  dependsOn: ok\n  condition: eq(1, 1)\n", DOUBT),
    ("  dependsOn: ok\n", "  dependsOn: ok\n  ${{ if x }}: {condition: always()}\n", DOUBT),
    ("- job: go", "- job: s\n  dependsOn: ok\n  steps: [{script: x}]\n- job: go", DOUBT),  # vale anche per un altro
    ("- job: go", "- ${{ if x }}: [{job: s, steps: [{script: x}]}]\n- job: go", DOUBT),
    ("jobs:\n", "extends: {template: x.yml}\njobs:\n", DOUBT)])
def test_azure(project_root, old, new, expected):
    text = "jobs:\n" + AZ_OK + AZ_GO
    assert old in text
    assert judged(project_root, AZ, text.replace(old, new, 1), "go") == expected


def test_azure_without_validation(project_root):
    assert judged(project_root, AZ, "jobs:\n" + AZ_GO, "go") == FAIL
    assert judged(project_root, AZ, "steps: [{script: ./go.sh}]\n", "steps") == FAIL
    assert judged(project_root, AZ, "jobs:\n" + AZ_ENV, "go") == DOUBT
    assert judged(project_root, AZ, "jobs:\n" + AZ_ENV.replace("deployment", "job"), "go") == FAIL
    assert judged(project_root, AZ, "jobs:\n" + AZ_OK + AZ_ENV.replace("  env", "  dependsOn: ok\n  env"), "go") == (
        "pass", [])


def test_azure_stages(project_root):
    def stage(name, jobs, extra=""):
        return f"- stage: {name}\n{extra}  jobs:\n" + "".join(f"  {x}\n" for x in jobs.splitlines())
    assert judged(project_root, AZ, "stages:\n" + stage("r", AZ_OK + AZ_GO), "r/go") == ("pass", [])
    assert judged(project_root, AZ, "stages:\n" + stage("ok", AZ_OK) + stage("r", AZ_GO), "r/go") == DOUBT
    assert judged(project_root, AZ, "stages:\n" + stage("r", AZ_GO, "  trigger: manual\n"), "r/go") == DOUBT
    mixed = "stages:\n- ${{ if x }}: [{stage: a, jobs: []}]\n" + stage("r", AZ_OK + AZ_GO)
    assert judged(project_root, AZ, mixed, "r/go") == DOUBT


@pytest.mark.parametrize("steps,expected", [
    (["{step: %s}" % BB_GO], ("pass", [])), (["{step: %s}" % BB_GO.replace("trigger: manual, ", "")], FAIL),
    (["{step: %s}" % BB_GO.replace("name: go", "name: go, condition: {changesets: {includePaths: [a]}}")], DOUBT),
    (["{step: %s}" % BB_GO.replace("name: go", "name: go, type: pipeline")], DOUBT),
    (["{stage: {name: s, trigger: manual, steps: [{step: {name: go, script: [x]}}]}}"], DOUBT),
    (["{stage: {name: s, deployment: production, steps: [{step: {name: go, script: [x]}}]}}"], FAIL),
    (["{parallel: {steps: [{step: {name: go, script: [x]}}]}}"], FAIL),
    (["{stage: {name: s, steps: [{step: %s}]}}" % BB_GO], DOUBT),
    (["{parallel: [{step: {name: go, script: [x]}}]}"], FAIL),
    (["{step: {name: ok, trigger: manual, script: [x]}}", "{step: {name: go, script: [x]}}"], DOUBT)])
def test_bitbucket(project_root, steps, expected):
    assert judged(project_root, BB, bb(*steps), "branches/main/go") == expected


def test_bitbucket_custom_can_start_from_a_schedule(project_root):
    text = bb("{step: {name: go, script: [x]}}", group="custom: {r: [%s]}")
    assert judged(project_root, BB, text, "custom/r/go") == DOUBT
    anchor = "definitions: {steps: [{step: &d {name: go, script: [x]}}]}\n" + bb("{step: {<<: *d, deployment: production}}")
    assert judged(project_root, BB, anchor, "branches/main/go") == FAIL


def test_extends_cost_and_cycles(project_root):
    text = "a:\n  extends: [%s]\nb:\n  extends: [%s]\n" % (", ".join("b" * 20), ", ".join("a" * 20))
    assert codes(project_root, GL, text)[0] == "not_run"
    many = ".b:\n  script:\n" + "".join(f"    - make a{i}\n" for i in range(4000)) + "".join(
        f"j{i}:\n  extends: .b\n" for i in range(4000))
    start = time.monotonic()
    assert codes(project_root, GL, many)[0] == "not_run"
    assert time.monotonic() - start < 10
    keys = ".b:\n  variables:\n" + "".join(f"    A{i}: x\n" for i in range(2000)) + "".join(
        f"j{i}:\n  extends: .b\n  variables: {{B: y}}\n" for i in range(2000))
    assert codes(project_root, GL, keys) == ("fail", ["INPUT_TOO_LARGE"])
    assert codes(project_root, AZ, "jobs: &a\n- ${{ if x }}: *a\n") == ("fail", ["INPUT_INVALID"])


def test_azure_jobs_with_the_same_name_cost(project_root):
    text = "jobs:\n" + "- {job: a, dependsOn: a, steps: [{script: x}]}\n" * 4000
    start = time.monotonic()
    assert codes(project_root, AZ, text)[0] == "not_run"
    assert time.monotonic() - start < 10


# ---------------------------------------------------------------- segreti in chiaro
SECRET = "Zx81hunter2"


@pytest.mark.parametrize("line", [
    f"DB_PASSWORD: {SECRET}", f"api_key: '{SECRET}'", f"run: export API_TOKEN={SECRET}",
    f"run: docker login -u me -p {SECRET} ghcr.io", f"run: curl -u me:{SECRET} https://x",
    f"run: 'curl -H \"Authorization: Bearer {SECRET}\" https://x'",
    f"run: tool --password {SECRET}", f"run: helm upgrade a . --set db.password={SECRET}",
    f"run: 'curl -d \"{{\\\"password\\\":\\\"{SECRET}\\\"}}\" https://x'",
    f"run: echo ${{DB_PASSWORD:-{SECRET}}}", f"run: psql postgres://me:{SECRET}@db/x",
    f"x: 1  # vecchia: postgres://me:{SECRET}@db/x", "x: AKIAABCDEFGHIJKLMNOP",
    f"DB_PASSWORD: \"${{{{ secrets.A || '{SECRET}' }}}}\"", "run: mysql -uroot -pZx81hunter2 db",
    *(f"{name}: {SECRET}" for name in (
        "DB_PASS", "PGPASSWORD", "MYSQL_PWD", "SECRET_KEY_BASE", "STRIPE_KEY", "ENCRYPTION_KEY", "JWT_KEY", "APIKEY",
        "CREDENTIALS", "SNYK_TOKEN_VALUE", "API_KEY_2", "DB_PASSWORD_PROD", "sshKey", "AWS_SECRET_ACCESS_KEY",
        "API_KEYS", "PASSWORDS", "STRIPE_KEY_LIVE", "PASSWORD_DB", "signingKey", "AZURE_STORAGE_KEY", "PUBLIC_API_KEY")),
    f"run: x --secret={SECRET}", f"run: helm upgrade a . --set auth.existingSecret={SECRET}",
    f"run: x --client-secret {SECRET.lower()}", f"run: helm upgrade a . --set auth.secretKey={SECRET.lower()}",
    f"CLIENT_SECRET: {SECRET.lower()}",  # in una pipeline non è il nome di un oggetto
    f"run: aws configure set aws_secret_access_key {SECRET}", f"run: npm config set _authToken {SECRET}",
    f"run: aws configure set aws_secret_access_key '{SECRET}' --profile ci",
    f"run: npm config set -g //r.example.com/:_authToken {SECRET}", f"run: npm set _authToken {SECRET}",
    f"AUTH: 'Bearer {SECRET}'", f"DATABASE_URL: 'postgres://u:Pa/{SECRET}@h/d'", f"REDIS_URL: redis://:{SECRET}@h",
    f"CONNECTION_STRING: 'Server=x;Password={SECRET}'", f"run: redis-cli -a {SECRET} ping",
    f"run: export PGPASS={SECRET}", f"run: curl -ume:{SECRET} x", f"run: sshpass -p{SECRET} ssh h",
    f"run: az login --service-principal -u x -p {SECRET}", f"run: 'curl -H \"X-Api-Key: {SECRET}\" x'",
    f"run: 'curl -H \"PRIVATE-TOKEN: {SECRET}\" x'", f"run: echo {SECRET} | docker login --password-stdin",
    f"run: $env:TOKEN = '{SECRET}'", f"run: set TOKEN={SECRET}", f"args: ['--password', '{SECRET}']",
    f"DB_PASSWORD: '${{DB_PASSWORD:-{SECRET}}}'"])
def test_plaintext_secret(project_root, line):
    status, found, details, extra = refs(project_root, GH, "on: push\nenv:\n  " + line + "\njobs: {}\n")
    assert status == "fail" and "PLAINTEXT_SECRET" in found
    shown = json.dumps([d.__dict__ for d in details]) + json.dumps(extra)
    assert SECRET.lower() not in shown.lower() and "AKIAABCDEFGHIJKLMNOP" not in shown
    assert any(d.where == f"{GH}:3" for d in details)


@pytest.mark.parametrize("line", [
    "run: gcloud secrets versions access latest --secret=db-password", "run: x --secret 'api-key'",
    "run: helm upgrade a . --set auth.existingSecret=api-db", "run: helm upgrade a . --set existing-secret=api-db"])
def test_which_secret_to_use_is_a_doubt(project_root, line):
    status, found, _, _ = refs(project_root, GH, "on: push\nenv:\n  " + line + "\njobs: {}\n")
    assert (status, found) == ("not_run", ["PIPELINE_NOT_EVALUATED"])


@pytest.mark.parametrize("line", [
    "run: PWD=./dist make", "DB_PASSWORD: 'ENC[AES256_GCM,data:abc,iv:x,tag:y,type:str]'",
    "DB_PASSWORD: ${{ secrets.DB }}", "permissions: {id-token: write}", "run: export TOKEN=$(gettoken)",
    "run: echo \"$PW\" | docker login -u me --password-stdin ghcr.io", "TOKEN: ''",
    "run: docker login -u me -p \"$PW\" ghcr.io", "run: docker run -p 8080:80 -u 1000:1000 x",
    "SecretsFilter: 'DbPassword,ApiKey'", "token_format: access_token", "secret_name: db-app",
    "run: 'curl -H \"Authorization: Bearer $T\" https://x'", "run: test \"$TOKEN\" = \"\"",
    "run: 'echo \"token: assente\"'", "run: ': ${DB_PASSWORD:?manca}'",
    "secrets: |\n    A=${{ secrets.DB }}", "TOKEN_URL: https://auth.example.com/token", "PASSWORD_MIN_LENGTH: '12'",
    "SECRET_BACKEND: vault", "tokenExpiration: '3600'", "ACCESS_KEY_ID_NAME: x", "with: {key: npm-token-cache-1}",
    "SECRETS_PROVIDER: aws", "MAX_TOKENS: '4096'", "TOKENIZERS_PARALLELISM: 'false'", "CSRF_TOKEN_HEADER: X-CSRF",
    "SECRET_NAME_PREFIX: app", "PUBLIC_KEY: ssh-ed25519", "DB_PASSWORD: 12345678", "USE_TOKEN: 'true'",
    "GOOGLE_APPLICATION_CREDENTIALS: /tmp/chiave.json", "DB_PASSWORD: '$A$(B)'", "HOOK: 'https://h:8080/a@b'",
    "run: aws secretsmanager get-secret-value --secret-id db/prod", "run: gh secret set TOKEN --body \"$T\"",
    "run: docker build --secret id=npm,env=X .", "run: 'npm config set //r/:_authToken=$NPM'",
    "run: 'if [ \"$TOKEN\" == \"abc\" ]; then x; fi'", "run: echo PASSWORD=$(openssl rand -hex 16) >> x",
    "run: TOKEN=\"$(jq -r '.a' f)\"", "run: x --token-type bearer --max-tokens 512 --password $1",
    "run: read tok; x --token $tok", "run: tok=$(get); x --token \"$tok\"", "run: $tok = Get-Secret; $env:TOKEN = $tok",
    "run: for tok in a b; do x --token $tok; done", "run: x --token ${tok}", "x: {tok: a, DB_PASSWORD: $tok}",
    "args: ['--password', --verbose]", "args: ['--password', $PW]", "SONAR_PROJECT_KEY: acme_api",
    "run: sonar-scanner -Dsonar.projectKey=acme_api", "with: {projectKey: acme_api}", "SSH_KEY: ~/.ssh/id_rsa",
    "SSH_PRIVATE_KEY: '~/.ssh/deploy'", "ROUTING_KEY: ordini.creati", "KMS_KEY: alias/app", "PUBLIC_KEY: abc",
    "NEXT_PUBLIC_API_KEY: abc", "run: aws s3 cp x s3://b --sse-kms-key alias/app", "cache-keys: npm-v1",
    "run: aws configure set region eu-west-1", "run: aws configure set aws_secret_access_key \"$KEY\"",
    "run: npm config set _authToken ${NPM}"])
def test_not_a_secret(project_root, line):
    put(project_root, "docs/pipeline.md", "| `DB` |\n")
    assert codes(project_root, GH, "on: push\nenv:\n  " + line + "\njobs: {}\n") == ("pass", [])


def test_name_and_value_pairs_and_aliases(project_root):
    project(project_root, "checks: {pipelines: {'%s': {other: [steps]}, '%s': {other: [t]}}}\n" % (AZ, GL))
    text = f"variables:\n- name: DB_PASSWORD\n  value: {SECRET}\nsteps: [{{script: make}}]\n"
    assert codes(project_root, AZ, text) == ("fail", ["PLAINTEXT_SECRET"])
    text = f"variables:\n  DB_PASSWORD: {{value: {SECRET}}}\nt:\n  script: [make]\n"
    assert codes(project_root, GL, text) == ("fail", ["PLAINTEXT_SECRET"])
    text = f"variables:\n  A: &x {SECRET}\n  DB_PASSWORD: *x\nt:\n  script: [make]\n"
    assert codes(project_root, GL, text) == ("fail", ["PLAINTEXT_SECRET"])


def test_a_command_split_over_lines(project_root):
    text = web(f"curl -s \\\n  -u me:{SECRET} x")
    status, _, details, _ = refs(project_root, GH, text)
    assert status == "fail" and details[0].code == "PLAINTEXT_SECRET"


@pytest.mark.parametrize("line", [
    "DB_PASSWORD: prefisso-lungo-${{ github.run_id }}", "DB_PASSWORD: 'a${{ secrets.DB }}'",
    f"DB_PASSWORD: '$ecret{SECRET}'", "DB_PASSWORD: 'Zx81%hunter%22'", f"DB_PASSWORD: '<{SECRET}>'",
    "DB_PASSWORD: 'abc$hunter2xyz'", "DB_PASSWORD: '$hunter2xyz'", "run: x --token $hunter2xyz",
    "REDIS_URL: 'redis://:$hunter2xyz@h'", "run: x --token abc$T",
    "CREDENTIALS: aws-prod", "credentials: spazio/aws-prod"])
def test_partly_written_secret_is_declared(project_root, line):
    put(project_root, "docs/pipeline.md", "| `DB` |\n")
    assert codes(project_root, GH, "on: push\nenv:\n  " + line + "\njobs: {}\n") == (
        "not_run", ["PIPELINE_NOT_EVALUATED"])


# ---------------------------------------------------------------- nomi documentati
@pytest.mark.parametrize("rel,text", [
    (GH, "on: push\nenv: {A: '${{ secrets.DB_PASSWORD }}', T: '${{ secrets.GITHUB_TOKEN }}'}\njobs: {}\n"),
    (GL, "t:\n  script: ['x $DB_PASSWORD $CI_JOB_TOKEN']\n"),
    (AZ, "steps: [{script: x, env: {DB_PASSWORD: $(DB_PASSWORD), T: $(System.AccessToken)}}]\n"),
    (BB, "pipelines: {default: [{step: {script: ['x ${DB_PASSWORD}']}}]}\n")])
def test_secret_names(project_root, rel, text):
    declare(project_root, rel, other={GH: [], GL: ["t"], AZ: ["steps"], BB: ["default/1.1"]}[rel])
    assert codes(project_root, rel, text) == ("not_run", ["PIPELINE_NOT_EVALUATED"])  # manca il documento
    put(project_root, "docs/pipeline.md", "| `ALTRO` |\n")
    status, found, details, extra = refs(project_root, rel, text)
    assert (status, found) == ("fail", ["UNKNOWN_SECRET_REF"]) and extra["secrets"] == ["DB_PASSWORD"]
    put(project_root, "ci.md", "| `DB_PASSWORD` | database |\n")
    assert codes(project_root, rel, text, docs="ci.md") == ("pass", [])


def test_received_variable_is_a_reference(project_root):
    put(project_root, "docs/pipeline.md", "")
    declare(project_root, GL, other=["t"])
    text = "t:\n  script: ['docker run -e DB_PASSWORD=$DB_PASSWORD x']\n"
    assert codes(project_root, GL, text) == ("fail", ["UNKNOWN_SECRET_REF"])
    declare(project_root, GH, other=["web"])
    assert codes(project_root, GH, web("cat secrets.yaml")) == ("pass", [])


def test_names_set_in_the_script_are_not_references(project_root):
    declare(project_root, GL, other=["t"])
    text = "t:\n  script: ['TOKEN=$(get)', 'x $TOKEN']\n"
    assert codes(project_root, GL, text) == ("pass", [])


# ---------------------------------------------------------------- ingressi
def test_paths(project_root):
    put(project_root, GH, gh(GH_PROD))
    put(project_root, "k8s/a.yaml", "a: 1\n")
    status, _, extra = pipelines.secret_refs(project_root, ".")
    assert status == "not_run" and extra["files"] == {GH: "github"}
    status, details, _ = pipelines.secret_refs(project_root, "k8s")
    assert status == "not_run" and [d.code for d in details] == ["NO_FILES"]
    status, details, _ = pipelines.secret_refs(project_root, "k8s/a.yaml")
    assert status == "not_run" and [d.code for d in details] == ["FILE_UNSUPPORTED"]
    for path, code in (("manca.yml", "INPUT_NOT_FOUND"), ("../x.yml", "INPUT_OUTSIDE_ROOT")):
        with pytest.raises(AvtError) as error:
            pipelines.secret_refs(project_root, path)
        assert error.value.code == code


@pytest.mark.parametrize("text", ["", "a: [", "- x\n", "on: push\njobs: {}\njobs: {}\n", "a: !!int x\n",
                                  "on: push\njobs: {1.1: {}, 1.10: {}}\n", "on: push\njobs: {yes: {}, on: {}}\n",
                                  "on: push\njobs: {1: {}, '1': {}}\n", "on: push\njobs: {'1': {}, 1: {}}\n", "on: push\njobs: {1: {}, 1.0: {}}\n",
                                  "a: " + "[" * 3000])
def test_malformed(project_root, text):
    status, found = codes(project_root, GH, text)
    assert status == "fail" and found == ["INPUT_INVALID"]


def test_alias_cascade_and_size(project_root):
    bomb = "a0: &a0 [x, x, x, x, x, x, x, x, x, x]\n" + "".join(
        f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 10)}]\n" for i in range(1, 10))
    assert codes(project_root, GH, bomb) == ("fail", ["INPUT_TOO_LARGE"])
    assert codes(project_root, GH, "a: " + "x" * (yamldocs.MAX_CHARS + 1)) == ("fail", ["INPUT_TOO_LARGE"])


@pytest.mark.parametrize("chunk", ["a=", "password", "-p ", "login ", "${", "token: ", "curl -u ", "://a:", "deploy ",
                                   "kubectl ", "'", "a-", "${{", "Bearer ", "$(", "$((", "a://", "a://:",
                                   "echo ", "redis-cli -a ", "$[", "<", "%A", "A1", "npm set ", "config set -a "])
def test_linear_cost(chunk):
    text = chunk * (200_000 // len(chunk))
    start = time.monotonic()
    plainsecrets.in_script(text, settings=True)
    plainsecrets.judge(text)
    plainsecrets.in_raw(text)
    plainsecrets.declared(text)
    assert time.monotonic() - start < 5


# ---------------------------------------------------------------- lint
def test_lint_github_uses_actionlint(project_root, monkeypatch):
    put(project_root, GH, gh("  t:\n    runs-on: x\n    steps: [{run: make}]\n"))
    fake = FakeRunner(monkeypatch)
    status, details, extra = pipelines.lint(project_root, GH)
    assert status == "not_run" and [d.code for d in details] == ["TOOL_NOT_INSTALLED"]
    fake.set("actionlint", stdout="[]")
    assert pipelines.lint(project_root, GH, "github")[0] == "pass"
    fake.set("actionlint", returncode=1, stdout=json.dumps([
        {"filepath": "d0/ci.yml", "kind": "syntax", "line": 2, "message": "no"}]))
    status, details, extra = pipelines.lint(project_root, GH)
    assert status == "fail" and [d.code for d in details] == ["LINT_ERROR"] and details[0].where == f"{GH}:2"
    fake.set("actionlint", returncode=3, stderr="rotto")
    assert pipelines.lint(project_root, GH)[0] == "error"


@pytest.mark.parametrize("rel,text", [
    (GL, "stages: [a]\nt:\n  stage: a\n  script: [x]\n"), (AZ, "steps: [{script: x}]\n"),
    (BB, "pipelines: {default: [{step: {script: [x]}}, {step: {type: pipeline, custom: a}}]}\n"),
    (AZ, "stages: [{stage: a, dependsOn: [], jobs: [{job: b, steps: [{script: x}]}]}]\n"),
    (GL, "a: {script: [x]}\nb: {script: [x], needs: [{job: a, parallel: {matrix: [{X: 1}]}}, {project: g, job: z}]}\n"),
    (GL, "a: {trigger: {project: g/x}}\n"), (GL, ".b: {script: [x]}\na: {extends: .b}\n"),
    (AZ, "${{ if x }}: {jobs: []}\n"), (BB, "pipelines: {default: [{step: {script: [x]}}, x]}\n"),
    (".github/actions/a/action.yml", "runs: {using: composite, steps: []}\n")])
def test_lint_of_other_platforms_is_partial(project_root, rel, text):
    put(project_root, rel, text)
    status, details, _ = pipelines.lint(project_root, rel)
    assert status == "not_run" and [d.code for d in details] == ["PIPELINE_NOT_EVALUATED"]


@pytest.mark.parametrize("rel,text", [
    (GH, "jobs: {}\n"), (GH, "on: push\njobs: {a: {steps: []}}\n"),
    (GH, "on: push\njobs: {a: {runs-on: x, needs: b, steps: [{run: x}]}}\n"),
    (GL, "stages: [a]\nt:\n  stage: b\n  script: [x]\n"), (GL, "t:\n  stage: test\n"),
    (GL, "t:\n  script: [x]\n  needs: [manca]\n"), (GL, "t:\n  script: [x]\n  rules: []\n  only: [main]\n"),
    (AZ, "pool: x\n"), (AZ, "jobs: [{job: a, dependsOn: b, steps: [{script: x}]}]\n"),
    (BB, "image: x\n"), (BB, "pipelines: {default: [{step: {name: x}}]}\n"), (GL, "a: [\n"),
    (GL, "a: {script: x}\na: {script: y}\n")])
def test_lint_structure(project_root, monkeypatch, rel, text):
    FakeRunner(monkeypatch)
    put(project_root, rel, text)
    status, details, _ = pipelines.lint(project_root, rel)
    assert status == "fail" and "LINT_ERROR" in [d.code for d in details]


# ---------------------------------------------------------------- prova a secco
def test_dryrun_unavailable(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch)
    put(project_root, GH, gh(GH_PROD))
    for config in (None, "checks: {}\n", "checks: {pipeline_dryrun: {gitlab: [glab, ci, lint, '{file}']}}\n",
                   "checks: {pipeline_dryrun: {github: [act, -W, '{file}']}}\n",
                   "checks: {pipeline_dryrun: {github: [act, -n, --dryrun=false, -W, '{file}']}}\n",
                   "checks: {pipeline_dryrun: {github: [bash, deploy.sh, '{file}']}}\n"):
        if config:
            project(project_root, config)
        status, details, _ = pipelines.dryrun(project_root, GH)
        assert status == "not_run" and [d.code for d in details] == ["DRYRUN_UNAVAILABLE"]
    assert fake.calls == []


@pytest.mark.parametrize("rel,command", [
    (GH, "act, -n=false, -W, '{file}'"), (GH, "act, -n, -n=false, -W, '{file}'"),
    (GH, "act, -W, -n, '{file}'"), (GH, "act, -j, -n, -W, '{file}'"), (GH, "act, -n, -W, '{file}', --bug-report"),
    (GH, "./act, -n, -W, '{file}'"), (GH, "bin/act, -n, -W, '{file}'"), (GH, "'C:/x/act.exe', -n, -W, '{file}'"),
    (GH, "'act ', -n, -W, '{file}'"), (GH, "glab, ci, lint, '{file}'"),
    # valuta `rules:if` come codice: nessuna forma è una prova a secco
    (GL, "gitlab-ci-local, --preview, --file, '{file}'"), (GL, "gitlab-ci-local, --list, --file, '{file}'"),
    (GL, "glab, ci, lint, '{file}', --dry-run"), (GL, "glab, ci, run, '{file}'"),
    (GL, "act, -n, -W, '{file}'")])
def test_dryrun_refuses_every_other_form(project_root, monkeypatch, rel, command):
    fake = FakeRunner(monkeypatch)
    put(project_root, rel, GL_PROD if rel == GL else gh(GH_PROD))
    project(project_root, f"checks: {{pipeline_dryrun: {{{'gitlab' if rel == GL else 'github'}: [{command}]}}}}\n")
    status, details, _ = pipelines.dryrun(project_root, rel)
    assert status == "not_run" and [d.code for d in details] == ["DRYRUN_UNAVAILABLE"] and fake.calls == []


@pytest.mark.parametrize("command", [["act", "--dryrun", "-W", "{file}"], ["glab", "ci", "lint", "{file}"]])
def test_dryrun_known_forms(project_root, monkeypatch, command):
    fake = FakeRunner(monkeypatch).set(command[0])
    kind, rel = ("github", GH) if command[0] == "act" else ("gitlab", GL)
    put(project_root, rel, gh(GH_PROD) if rel == GH else GL_PROD)
    project(project_root, "checks: {pipeline_dryrun: {%s: %s}}\n" % (kind, json.dumps(command)))
    assert pipelines.dryrun(project_root, rel)[0] == "pass"
    assert fake.argvs(command[0]) == [[rel if a == "{file}" else a for a in command]]


def test_dryrun_project_cannot_add_options_or_programs(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch).set("act")
    put(project_root, GH, gh(GH_PROD))
    put(project_root, "-n.yml", gh(GH_PROD))
    project(project_root, "checks: {pipeline_dryrun: {github: [act, -n, -W, '{file}']}}\n")

    def refused(rel, platform=None):
        status, details, _ = pipelines.dryrun(project_root, rel, platform)
        return status == "not_run" and [d.code for d in details] == ["DRYRUN_UNAVAILABLE"] and not fake.calls
    assert refused("-n.yml", "github")
    put(project_root, ".actrc", "--bug-report\n")
    assert refused(GH)
    (project_root / ".actrc").unlink()
    # un PATH che passa dal progetto; un programma nella cartella corrente non si guarda nemmeno
    for name in ("act", "act.exe", "act.cmd"):
        (project_root / put(project_root, f"bin/{name}", "x")).chmod(0o755)
        (project_root / put(project_root, name, "x")).chmod(0o755)
    monkeypatch.chdir(project_root)
    monkeypatch.setenv("PATH", str(project_root / "bin"))
    assert refused(GH)


def test_dryrun_never_starts_a_program_of_the_project(project_root, monkeypatch):
    """Con l'esecutore vero: `act` nella cartella corrente e PATH relativo."""
    put(project_root, GH, gh(GH_PROD))
    project(project_root, "checks: {pipeline_dryrun: {github: [act, -n, -W, '{file}']}}\n")
    for name in ("act", "act.cmd"):
        (project_root / put(project_root, name, "echo partito > partito.txt\n")).chmod(0o755)
    monkeypatch.chdir(project_root)
    monkeypatch.setenv("PATH", ".")
    status, details, _ = pipelines.dryrun(project_root, GH)
    assert status == "not_run" and [d.code for d in details] == ["TOOL_NOT_INSTALLED"]
    assert not (project_root / "partito.txt").exists()


def test_dryrun_ignores_the_options_of_the_user(project_root, monkeypatch):
    seen = {}

    def run(argv, cwd, timeout, env=None):
        home = env.get("HOME")
        seen[argv[0]] = env | ({"files": {p.relative_to(home).as_posix(): p.read_text() for p in Path(home).rglob("*")
                                          if p.is_file()}} if home else {})
        return tools.ToolRun("x", argv, 0, "", "", False, False, False, 1)
    monkeypatch.setattr(tools, "run", run)
    put(project_root, GH, gh(GH_PROD))
    put(project_root, GL, GL_PROD)
    project(project_root, "checks: {pipeline_dryrun: {github: [act, -n, -W, '{file}']}}\n")
    assert pipelines.dryrun(project_root, GH)[0] == "pass"
    env = seen["act"]
    assert len({env[n] for n in ("HOME", "USERPROFILE", "XDG_CONFIG_HOME", "APPDATA", "LOCALAPPDATA")}) == 1
    assert env["files"] == {"act/actrc": "", ".actrc": ""} and not Path(env["HOME"]).exists()
    project(project_root, "checks: {pipeline_dryrun: {gitlab: [glab, ci, lint, '{file}']}}\n")
    assert pipelines.dryrun(project_root, GL)[0] == "pass" and seen["glab"] == {}  # lì c'è l'accesso


@pytest.mark.parametrize("events,runs", [
    ("[workflow_dispatch, schedule]", False), ("{schedule: [], workflow_dispatch: {}}", False), ("[pull_request]", True),
    ("schedule", True), ("[push, schedule]", True), ("{push: {}, schedule: []}", True)])
def test_dryrun_act_and_events(project_root, monkeypatch, events, runs):
    fake = FakeRunner(monkeypatch).set("act")
    put(project_root, GH, web("make").replace("on: push", f"on: {events}"))
    project(project_root, "checks: {pipeline_dryrun: {github: [act, -n, -W, '{file}']}}\n")
    status, details, _ = pipelines.dryrun(project_root, GH)
    assert (status == "pass") is runs and bool(fake.calls) is runs
    assert runs or [d.code for d in details] == ["DRYRUN_UNAVAILABLE"]


def test_dryrun_runs_the_declared_command(project_root, monkeypatch):
    fake = FakeRunner(monkeypatch)
    put(project_root, GH, gh(GH_PROD))
    project(project_root, "checks: {pipeline_dryrun: {github: [act, -n, -W, '{file}']}}\n")
    status, details, _ = pipelines.dryrun(project_root, GH)
    assert status == "not_run" and [d.code for d in details] == ["TOOL_NOT_INSTALLED"]
    fake.set("act", stdout="ok")
    assert pipelines.dryrun(project_root, GH)[0] == "pass"
    assert fake.argvs("act")[-1] == ["act", "-n", "-W", GH]
    fake.set("act", returncode=1, stderr=f"password={SECRET}")
    status, details, _ = pipelines.dryrun(project_root, GH)
    assert status == "fail" and details[0].code == "DRYRUN_FAILED" and SECRET not in details[0].message
    fake.set("act", returncode=None, timed_out=True)
    assert pipelines.dryrun(project_root, GH)[0] == "error"


@pytest.mark.parametrize("value", ["x", "{github: act}", "{github: [act, -n]}", "{altro: [act, '{file}']}"])
def test_dryrun_bad_config(project_root, value):
    put(project_root, GH, gh(GH_PROD))
    project(project_root, f"checks: {{pipeline_dryrun: {value}}}\n")
    with pytest.raises(AvtError) as error:
        pipelines.dryrun(project_root, GH)
    assert error.value.code == "CONFIG_INVALID"


# ---------------------------------------------------------------- modelli della skill
@pytest.mark.parametrize("name,rel,status", [
    ("github-actions", GH, "not_run"), ("gitlab-ci", GL, "pass"), ("azure-pipelines", AZ, "pass"), ("bitbucket", BB, "pass")])
def test_reference_templates(project_root, monkeypatch, name, rel, status):
    FakeRunner(monkeypatch)
    page = (SKILL / "references" / f"{name}.md").read_text(encoding="utf-8")
    text, entry = (part.split("```", 1)[0] for part in page.split("```yaml\n")[1:3])
    project(project_root, entry)
    put(project_root, "docs/pipeline.md", "`REGISTRY_TOKEN`\n")
    result = refs(project_root, rel, text)
    assert result[0] == status and set(result[1]) <= {"APPROVAL_NOT_VERIFIABLE"}, result
    assert "LINT_ERROR" not in [d.code for d in pipelines.lint(project_root, rel)[1]]
    assert yamldocs.load(text, lambda nodes: plainsecrets.scan(text, nodes))[1] == []


# ---------------------------------------------------------------- riga di comando
def test_cli(project_root, run_script):
    put(project_root, GL, GL_BODY)
    root = ("--root", str(project_root), "--path", GL)
    assert run_script(REFS, *root)[0] == 1
    put(project_root, GL, GL_PROD)
    declare(project_root, GL, ["go"])
    code, data = run_script(REFS, *root)
    assert code == 0 and "confermare all'utente" in data["summary"] and data["jobs"] == {GL: {"go": "production"}}
    declare(project_root, GL, ["manca"])
    assert run_script(REFS, *root)[0] == 2
    code, data = run_script(LINT, *root, "--platform", "gitlab")
    assert code == 3 and data["status"] == "not_run"
    assert run_script(DRYRUN, *root)[1]["details"][0]["code"] == "DRYRUN_UNAVAILABLE"
    assert run_script(LINT, *root, "--platform", "x")[1]["details"][0]["code"] == "ARGS_INVALID"


@pytest.mark.parametrize("job,doubt", [
    ("{uses: ./a.yml, secrets: inherit}", True), ("{uses: ./a.yml, 'secrets': 'inherit'}", True),
    ("{uses: ./a.yml, env: {A: '${{ toJSON(secrets) }}'}}", True), ("{uses: ./a.yml, env: {A: '${{ secrets[matrix.n] }}'}}", True),
    ("{uses: ./a.yml, env: {A: \"${{ secrets[format('{0}_K', github.ref)] }}\"}}", True),
    ("{uses: ./a.yml, env: {A: '${{ secrets.* }}'}}", True), ("{uses: ./a.yml, env: {A: '${{ secrets.DB }}'}}", False),
    ("{uses: ./a.yml, env: {A: \"${{ secrets['DB'] }}\"}}", False),
    ("{uses: ./a.yml, env: {A: '${{ steps.secrets.outputs.x }}'}}", False),
    ("{uses: ./a.yml, env: {A: \"${{ format('secrets {0}', github.ref) }}\"}}", False)])
def test_secrets_passed_without_a_name(project_root, job, doubt):
    put(project_root, "docs/segreti.md", "`DB`\n")
    details = refs(project_root, GH, "on: push\njobs:\n  a: " + job + "\n", docs="docs/segreti.md")[2]
    assert any("senza dirne il nome" in d.message for d in details) is doubt


@pytest.mark.parametrize("run,doubt,names", [
    ("run: \"${{ format('}}', toJSON(secrets)) }}\"", True, set()),
    ("run: '${{ format(''}}'', toJSON(secrets)) }}'", True, set()),
    ("run: |\n          ${{ format('a\n          b', toJSON(secrets)) }}", True, set()),
    ("run: \"${{ format('it''s }}', secrets.OTHER) }}\"", False, {"OTHER"}),
    ("run: '${{ secrets.OTHER'", True, {"OTHER"}),
    ("run: \"echo ${{ format('secrets }}') }}\"", False, set()),
    ("run: make  # ${{ toJSON(secrets) }}", False, set()),
    ("run: !!set {'${{ toJSON(secrets) }}'}", True, set()),
    ("run: !!omap [{a: '${{ toJSON(secrets) }}'}]", True, set()),
    ("run: !reference '${{ secrets.OTHER }}'", False, {"OTHER"})])
def test_expression_ends_outside_quoted_text(project_root, run, doubt, names):
    put(project_root, "docs/segreti.md", "`DB`\n")
    body = f"on: push\njobs:\n  a:\n    runs-on: x\n    steps:\n      - {run}\n"
    details = refs(project_root, GH, body, docs="docs/segreti.md")[2]
    assert any("senza dirne il nome" in d.message for d in details) is doubt
    assert {n for n in ("OTHER",) if any(d.code == "UNKNOWN_SECRET_REF" and n in d.message for d in details)} == names


def test_expressions_time_is_linear(project_root):
    for body in ("${{ '" * 40000, "${{ " * 50000, "${{ }" * 40000):
        start = time.perf_counter()
        pipelines._all_secrets([], [body])
        assert time.perf_counter() - start < 2


@pytest.mark.parametrize("value,verdict", [
    ("op://vault/item/field", False), ("vault:secret/data/app#password", False), ("ref+vault://x", True),
    ("arn:aws:secretsmanager:eu-west-1:123456789012:secret:db-AbCdEf", False),
    ("projects/p/secrets/db/versions/latest", False), ("projects/p/secrets/db", False),
    ("vault:Zx81hunter2", None), ("op:Zx81hunter2", None), ("op://vault/item Zx81hunter2", None),
    ("arn:aws:Zx81hunter2", None), ("projects/p/secrets/db Zx81hunter2", None)])
def test_only_a_whole_reference_to_a_store_is_not_a_secret(value, verdict):
    from avt import plainsecrets
    assert plainsecrets.literal(value) is verdict
