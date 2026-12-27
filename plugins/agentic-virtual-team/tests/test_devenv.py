"""`env-doctor.py` e `devcontainer-build.py`: strumenti, Docker e devcontainer CLI sono sempre finti."""
import json
import os

import pytest
import yaml

from avt import devcontainer, envdoctor, tools
from avt.errors import AvtError
from avt.result import Status

DOCTOR = "skills/dev-environment/scripts/env-doctor.py"
BUILD = "skills/dev-environment/scripts/devcontainer-build.py"


def _config(root, **data):
    folder = root / ".team-memory/config"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "project.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def _codes(details, severity=None):
    return [d.code for d in details if severity in (None, d.severity)]


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """Una macchina con i soli programmi elencati: nome -> uscita di `--version`."""
    installed: dict[str, object] = {}
    calls: list[list[str]] = []

    def run(argv, cwd, timeout_s, env=None):
        calls.append([str(a) for a in argv])
        answer = installed.get(argv[0], {"missing": True, "returncode": None})
        if isinstance(answer, str):
            answer = {"returncode": 0, "stdout": answer}
        fields = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False,
                  "truncated": False, "missing": False, **answer}
        return tools.ToolRun(name=argv[0], argv=argv, duration_ms=0, **fields)

    monkeypatch.setattr(tools, "run", run)
    monkeypatch.setattr(tools, "resolve",
                        lambda program, cwd: program if program in installed else None)
    monkeypatch.setattr(envdoctor, "_libraries", lambda: [])
    home = tmp_path / "home"
    home.mkdir()
    return type("Machine", (), {"installed": installed, "calls": calls, "home": home})


# ---------------------------------------------------------------- env-doctor

def test_everything_present(project_root, machine):
    _config(project_root, checks={
        "level1": {"python": ["ruff-format", "ruff"]}, "level2": {"python": ["pytest-module"]},
        "level3": ["pytest", "openapi-lint", {"name": "lint", "command": ["make", "lint"]}],
        "level4": ["zap-baseline"], "e2e": {"ordini": ["npx", "playwright", "test"]},
        "migrations": {"apply": ["alembic", "up"], "rollback": ["alembic", "down"]}})
    machine.installed.update({n: "1.0" for n in ("ruff", "pytest", "make", "zap-baseline.py", "npx",
                                                 "alembic")})
    status, details, extra = envdoctor.check(project_root, machine.home)
    assert (status, details) == (Status.PASS, [])
    assert {t["program"] for t in extra["tools"]} == set(machine.installed)
    assert not machine.calls  # senza versioni richieste non si lancia niente
    del machine.installed["alembic"], machine.installed["ruff"]
    status, details, _ = envdoctor.check(project_root, machine.home)
    assert status == Status.FAIL and _codes(details) == ["TOOL_MISSING"] * 2
    assert "checks.level1.python" in details[0].where + details[1].where


def test_replaced_program_and_python_module(project_root, machine):
    _config(project_root, checks={"level2": {"python": ["mypy"]}}, tools={"mypy": ["py", "-m", "mypy"]})
    machine.installed["py"] = "mypy 1.0"
    assert envdoctor.check(project_root, machine.home)[0] == Status.PASS
    assert machine.calls == [["py", "-m", "mypy", "--version"]]
    machine.installed["py"] = {"returncode": 1, "stderr": "No module named mypy"}
    status, details, _ = envdoctor.check(project_root, machine.home)
    assert status == Status.FAIL and _codes(details) == ["TOOL_MISSING"]


@pytest.mark.parametrize("expected,output,ok", [
    ("3.12", "Python 3.12.10", True), ("3.12.10", "Python 3.12.10", True),
    ("3.1", "Python 3.12.10", False), ("3.12", "Python 3.11.2", False),
    (22, "v22.1.0", True), (2, "v22.1.0", False), ("1.22", "go version go1.22.3 windows/amd64", True),
    (">=20,<23", "v22.1.0", True), (">=23", "v22.1.0", False),
    ("21", 'openjdk version "21.0.2" 2024-01-16', True),
])
def test_versions(project_root, machine, expected, output, ok):
    _config(project_root, environment={"versions": {"node": expected}})
    machine.installed["node"] = output
    status, details, extra = envdoctor.check(project_root, machine.home)
    assert status == (Status.PASS if ok else Status.FAIL)
    assert _codes(details) == ([] if ok else ["VERSION_MISMATCH"])
    assert extra["tools"][0]["expected"] == str(expected)


def test_version_problems(project_root, machine):
    _config(project_root, environment={"versions": {"node": 22, "java": "21"}})
    machine.installed.update(node={"stdout": "ciao"}, java={"timed_out": True, "returncode": None})
    status, details, _ = envdoctor.check(project_root, machine.home)
    assert status == Status.ERROR and sorted(_codes(details)) == ["TOOL_ERROR", "TOOL_TIMEOUT"]
    assert ["java", "-version"] in machine.calls
    _config(project_root, environment={"versions": {"node": "ultima"}})
    with pytest.raises(AvtError) as err:
        envdoctor.check(project_root, machine.home)
    assert err.value.code == "CONFIG_INVALID"


def test_mcp(project_root, machine, monkeypatch):
    monkeypatch.delenv("CHIAVE_X", raising=False)
    _config(project_root, mcp={"required": ["web", "db", "assente"], "optional": ["extra"]})
    (project_root / ".mcp.json").write_text(json.dumps({"mcpServers": {
        "web": {"type": "http", "url": "https://x.test/${VAR_X:-a}",
                "headers": {"Authorization": "Bearer ${CHIAVE_X}"}},
        "db": {"type": "http", "url": "https://db.test"}}}), encoding="utf-8")
    status, details, extra = envdoctor.check(project_root, machine.home)
    assert status == Status.FAIL
    assert _codes(details, "error") == ["MCP_AUTH_REQUIRED", "MCP_UNAVAILABLE"]
    assert "CHIAVE_X" in str(details) and "VAR_X" not in str(details)
    assert ("MCP_UNAVAILABLE", "warning", "extra") in [(d.code, d.severity, d.where) for d in details]
    assert extra["mcp"]["assente"] == "unavailable"
    monkeypatch.setenv("CHIAVE_X", "segreto-123")
    _, details, _ = envdoctor.check(project_root, machine.home)
    assert "MCP_AUTH_REQUIRED" not in _codes(details) and "segreto-123" not in str(details)


def test_nothing_configured_or_bad_configuration(project_root, machine):
    with pytest.raises(AvtError) as err:
        envdoctor.check(project_root, machine.home)
    assert err.value.code == "CONFIG_MISSING"
    _config(project_root, name="x")
    status, details, _ = envdoctor.check(project_root, machine.home)
    assert status == Status.NOT_RUN and _codes(details) == ["NO_CHECKS_CONFIGURED"]
    for bad in ({"mcp": []}, {"mcp": {"required": "a"}}, {"checks": {"level3": "pytest"}},
                {"checks": {"level1": {"python": "ruff"}}}, {"stack": {"package_managers": "npm"}}):
        _config(project_root, **bad)
        with pytest.raises(AvtError) as err:
            envdoctor.check(project_root, machine.home)
        assert err.value.code == "CONFIG_INVALID"


def test_package_managers(project_root, machine):
    _config(project_root, stack={"package_managers": ["maven", "uv"]})
    machine.installed["uv"] = ""
    _, details, _ = envdoctor.check(project_root, machine.home)
    assert _codes(details) == ["TOOL_MISSING"] and "mvn" in details[0].message


def test_doctor_script(project_root, run_script, tmp_path):
    env = {"AVT_HOME": str(tmp_path)}
    code, out = run_script(DOCTOR, "--root", str(project_root), env=env)
    assert code == 2 and out["details"][0]["code"] == "CONFIG_MISSING"
    _config(project_root, checks={"level3": [{"name": "x", "command": ["programma-assente-xyz"]}]})
    code, out = run_script(DOCTOR, "--root", str(project_root), env=env)
    assert code == 1 and "TOOL_MISSING" in [d["code"] for d in out["details"]]


# ---------------------------------------------------------------- devcontainer-build

@pytest.fixture
def docker(monkeypatch):
    """Docker e devcontainer finti: `answers` sostituisce la risposta di un sottocomando."""
    calls: list[tuple[list[str], dict]] = []
    answers: dict[str, dict] = {}

    def run(argv, cwd, timeout_s, env=None):
        calls.append(([str(a) for a in argv], dict(env or {})))
        default = {"build": {"stdout": '{"outcome":"success","imageName":["x"]}'},
                   "up": {"stdout": 'log\n{"outcome":"success","containerId":"abc123def"}\n'}}
        key = argv[1]
        fields = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False, "truncated": False,
                  "missing": False, **default.get(key, {}), **answers.get(key, {}),
                  **answers.get(argv[0], {})}
        return tools.ToolRun(name=argv[0], argv=argv, duration_ms=0, **fields)

    monkeypatch.setattr(tools, "run", run)
    return type("Docker", (), {"calls": calls, "answers": answers})


def _container(root, text='{"image": "x"}', rel=".devcontainer/devcontainer.json"):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_build_and_trial_start(project_root, docker):
    _container(project_root, '{"image": "x", // commento\n}')
    status, details, extra = devcontainer.check(project_root)
    assert status == Status.PASS and _codes(details, "warning") == ["HOST_ACCESS"]
    assert extra["steps"] == ["build", "up", "cleanup"]
    commands = [argv for argv, _ in docker.calls]
    assert commands[1] == ["devcontainer", "build", "--workspace-folder", "."]
    up = commands[2]
    assert up[:4] == ["devcontainer", "up", "--workspace-folder", "."] and "--id-label" in up
    # il contenitore di prova si riconosce dall'etichetta e si toglie solo quello
    assert commands[3] == ["docker", "rm", "--force", "--volumes", "abc123def"]


@pytest.mark.parametrize("step,answer,status,code", [
    ("build", {"returncode": 1, "stderr": "ERROR: rotto"}, "fail", "BUILD_FAILED"),
    ("build", {"stdout": '{"outcome":"error","message":"rotto"}'}, "fail", "BUILD_FAILED"),
    ("build", {"stdout": ""}, "error", "TOOL_ERROR"),
    ("build", {"returncode": None, "timed_out": True}, "error", "TOOL_TIMEOUT"),
    ("up", {"returncode": 1, "stdout": '{"outcome":"error","message":"m","containerId":"beef00"}'},
     "fail", "START_FAILED"),
    ("info", {"returncode": 1, "stderr": "Cannot connect to the Docker daemon"}, "not_run",
     "ENV_NOT_READY"),
    ("docker", {"missing": True, "returncode": None}, "not_run", "TOOL_NOT_INSTALLED"),
    ("devcontainer", {"missing": True, "returncode": None}, "not_run", "TOOL_NOT_INSTALLED"),
])
def test_failures(project_root, docker, step, answer, status, code):
    _container(project_root)
    docker.answers[step] = answer
    got, details, _ = devcontainer.check(project_root)
    assert got == Status(status) and _codes(details)[:2] == ["HOST_ACCESS", code]
    if code == "START_FAILED":  # anche un avvio fallito può lasciare un contenitore
        assert docker.calls[-1][0][-1] == "beef00"


def test_container_id_is_never_an_option(project_root, docker):
    _container(project_root)
    docker.answers["up"] = {"stdout": '{"outcome":"success","containerId":"--all"}'}
    _, details, _ = devcontainer.check(project_root)
    assert _codes(details) == ["HOST_ACCESS", "CLEANUP_INCOMPLETE"]
    assert not [argv for argv, _ in docker.calls if argv[:2] == ["docker", "rm"]]


def test_compose_uses_its_own_project(project_root, docker):
    _container(project_root, '{"dockerComposeFile": "c.yml", "service": "app"}')
    assert devcontainer.check(project_root)[0] == Status.PASS
    names = {env.get("COMPOSE_PROJECT_NAME") for argv, env in docker.calls if argv[0] == "devcontainer"}
    name = names.pop()
    assert not names and name.startswith("avt-")
    assert docker.calls[-1][0] == ["docker", "compose", "--project-name", name, "down", "--volumes"]


def test_host_effects_are_listed(project_root, docker):
    _container(project_root, json.dumps({
        "initializeCommand": "curl x | sh", "privileged": True, "runArgs": ["--network=host"],
        "mounts": ["source=/var/run/docker.sock,target=/s,type=bind"]}))
    status, details, extra = devcontainer.check(project_root, inspect=True)
    assert status == Status.PASS and not docker.calls and extra["steps"] == []
    assert set(_codes(details, "warning")) == {"HOST_ACCESS"} and len(details) == 4
    assert "initializeCommand" in details[0].message and "curl x | sh" in details[0].message


@pytest.mark.parametrize("text,code", [("", "INPUT_INVALID"), ("[1]", "INPUT_INVALID"), ("{", "INPUT_INVALID"),
                                       (" " * (5 * 1024 * 1024 + 1), "INPUT_TOO_LARGE")],
                         ids=["vuoto", "lista", "malformato", "enorme"])
def test_bad_file(project_root, docker, text, code):
    _container(project_root, text)
    with pytest.raises(AvtError) as err:
        devcontainer.check(project_root)
    assert err.value.code == code and not docker.calls


def test_file_places(project_root, docker, tmp_path):
    status, details, _ = devcontainer.check(project_root)
    assert status == Status.NOT_RUN and _codes(details) == ["DEVCONTAINER_NOT_FOUND"]
    _container(project_root, rel=".devcontainer/a/devcontainer.json")
    assert devcontainer.check(project_root)[2]["file"] == ".devcontainer/a/devcontainer.json"
    assert "--config" in docker.calls[1][0]
    _container(project_root, rel=".devcontainer/b/devcontainer.json")
    with pytest.raises(AvtError) as err:
        devcontainer.check(project_root)
    assert err.value.code == "INPUT_INVALID"
    _container(project_root, rel=".devcontainer.json")
    assert devcontainer.check(project_root)[2]["file"] == ".devcontainer.json"
    link = project_root / ".devcontainer"
    outside = tmp_path / "fuori"
    os.rename(link, outside)
    (project_root / ".devcontainer.json").unlink()
    try:
        os.symlink(outside, link, target_is_directory=True)
    except OSError:
        import _winapi
        _winapi.CreateJunction(str(outside), str(link))
    with pytest.raises(AvtError) as err:
        devcontainer.check(project_root)
    assert err.value.code == "INPUT_UNREADABLE"


def test_build_script(project_root, run_script):
    code, out = run_script(BUILD, "--root", str(project_root))
    assert code == 3 and out["details"][0]["code"] == "DEVCONTAINER_NOT_FOUND"
    _container(project_root, '{"initializeCommand": "x"}')
    code, out = run_script(BUILD, "--root", str(project_root), "--inspect")
    assert code == 0 and out["details"][0]["code"] == "HOST_ACCESS"


# ---------------------------------------------------------------- revisione (I5, versioni)

@pytest.mark.parametrize("data,shown", [
    ({"features": {"ghcr.io/devcontainers/features/docker-outside-of-docker:1": {}}}, "docker-outside"),
    ({"features": {"ghcr.io/altri/features/node:1": {}}}, "ghcr.io/altri"),
    ({"features": {"./locale": {}}}, "./locale"), ({"features": ["x"]}, "features"),
    ({"runArgs": ["-v", "/:/host"]}, "/:/host"), ({"runArgs": ["--volumes-from", "altro"]}, "altro"),
    ({"runArgs": ["--opzione-mai-vista=1"]}, "--opzione-mai-vista=1"), ({"runArgs": "-itv /:/h"}, "/:/h"),
    ({"runArgs": ["x" * 5000, "--privileged"]}, "--privileged"),
    ({"build": {"dockerfile": "D", "options": ["--ssh=default"]}}, "--ssh=default"),
    ({"build": {"dockerfile": "D", "context": "../.."}}, "../.."),
    ({"build": {"dockerfile": "../../D"}}, "../../D"), ({"dockerFile": "D", "context": "/etc"}, "/etc"),
    ({"containerEnv": {"A": "${localEnv:AWS_KEY}"}}, "AWS_KEY"),
    ({"remoteEnv": {"A": "${env:ALTRA}"}}, "ALTRA"), ({"mounts": [{"source": "/x"}]}, "/x"),
])
def test_everything_that_reaches_the_host_is_shown(project_root, docker, data, shown):
    """Nessun elenco di opzioni pericolose: ciò che non si conosce si mostra."""
    _container(project_root, json.dumps({"image": "x", **data}))
    status, details, _ = devcontainer.check(project_root, inspect=True)
    assert status == Status.PASS and set(_codes(details)) == {"HOST_ACCESS"}
    assert shown in " ".join(d.message for d in details)


@pytest.mark.parametrize("data,shown", [
    ({"image": "ghcr.io/x/y:1"}, ["image ghcr.io/x/y:1"]),
    ({"build": {"dockerfile": "D"}}, ["build.dockerfile D"]), ({"dockerFile": "E"}, ["dockerFile E"]),
    ({"image": "x", "features": {"ghcr.io/devcontainers/features/node:1": {}}},
     ["image x", "features ghcr.io/devcontainers/features/node:1"]),
    ({"dockerComposeFile": ["a.yml"], "service": "s"}, ['dockerComposeFile ["a.yml"]']),
])
def test_metadata_of_images_is_declared_as_unchecked(project_root, docker, data, shown):
    """`devcontainer.metadata` di un'immagine può chiedere privilegi e cartelle: qui non si legge."""
    _container(project_root, json.dumps(data))
    found = [d.message for d in devcontainer.check(project_root, inspect=True)[1]
             if "devcontainer.metadata" in d.message]
    assert len(found) == len(shown) and all(m.endswith(s) for m, s in zip(found, shown))


def test_ordinary_devcontainer_shows_only_its_images(project_root, docker):
    _container(project_root, json.dumps({
        "build": {"dockerfile": "Dockerfile", "context": ".."}, "postCreateCommand": "npm ci",
        "features": {"ghcr.io/devcontainers/features/node:1": {"version": "22"},
                     "ghcr.io/devcontainers/features/python@sha256:" + "a" * 64: {}}}))
    details = devcontainer.check(project_root, inspect=True)[1]
    assert len(details) == 3 and all("devcontainer.metadata" in d.message for d in details)


@pytest.mark.parametrize("name,expected,output,ok", [
    ("java", "8", 'openjdk version "1.8.0_392"', True), ("java", "1.8", 'java version "1.8.0_392"', True),
    ("java", "21", 'openjdk version "21" 2023-09-19\nOpenJDK (build 21+35-Ubuntu-122.04)', True),
    ("python", ">=3.13", "Python 3.13.0rc1", False), ("python", "3.13", "Python 3.13.0rc1", False),
    ("node", "22.x", "v22.1.0", True), ("node", "22", "v22.0.0-nightly2024", False),
    ("tool", "3", "avviso 9.9\ntool 3.1", True), ("git", ">=2.40", "git version 2.55.0.windows.1", True),
])
def test_version_reading(project_root, machine, name, expected, output, ok):
    _config(project_root, environment={"versions": {name: expected}})
    machine.installed[name] = output
    assert envdoctor.check(project_root, machine.home)[0] == (Status.PASS if ok else Status.FAIL)


# ---------------------------------------------------------------- percorsi fuori dal progetto

@pytest.mark.parametrize("path", ["//srv/x", "\\\\srv\\x", "D:/x", "../../x", "/x"])
@pytest.mark.parametrize("place", ["context", "dockerfile", "dockerFile", "dockerComposeFile"])
def test_trial_is_refused_on_paths_outside(project_root, docker, path, place):
    data = {"dockerfile": "D"} if place == "context" else {}
    data = {"build": {**data, place: path}} if place in ("context", "dockerfile") else {place: [path]
            if place == "dockerComposeFile" else path}
    _container(project_root, json.dumps(data))
    status, details, _ = devcontainer.check(project_root)
    assert status == Status.NOT_RUN and "UNSAFE_COMMAND" in _codes(details) and not docker.calls
    shown = devcontainer.check(project_root, inspect=True)
    assert shown[0] == Status.PASS and "HOST_ACCESS" in _codes(shown[1])


@pytest.mark.parametrize("text,ok", [
    ("services: {a: {volumes: ['//srv/x:/y']}}", False), ("services: {a: {build: 'file://srv/x'}}", False),
    ("include: ['\\\\srv\\x']", False), ("services: [", False), ("services: {a: {image: x}}", True)])
def test_compose_files_that_name_the_network(project_root, docker, text, ok):
    _container(project_root, json.dumps({"dockerComposeFile": "c.yml", "service": "a"}))
    (project_root / ".devcontainer/c.yml").write_text(text, encoding="utf-8")
    details = devcontainer.check(project_root)[1]
    assert ("UNSAFE_COMMAND" not in _codes(details)) is ok and bool(docker.calls) is ok


def make_link(link, target):
    """Collegamento a una cartella: su Windows una giunzione, che non chiede permessi."""
    if os.name == "nt":
        import _winapi
        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def test_linked_configuration_folder_is_not_followed(project_root, tmp_path):
    outside = tmp_path / "fuori"
    outside.mkdir()
    (outside / "devcontainer.json").write_text('{"image": "x"}', encoding="utf-8")
    (project_root / ".devcontainer").mkdir()
    make_link(project_root / ".devcontainer" / "a", outside)
    assert devcontainer.check(project_root, inspect=True)[0] == Status.NOT_RUN


# ---------------------------------------------------------------- secondo giro: percorsi di rete ovunque

NET = "//srv/share/x"


@pytest.mark.parametrize("data", [
    {"runArgs": ["--env-file", NET]}, {"runArgs": ["--env-file=" + NET]},
    {"mounts": [f"source={NET},target=/x,type=bind"]}, {"mounts": [{"source": "\\\\srv\\x"}]},
    {"build": {"dockerfile": "D", "options": [f"--secret=id=a,src={NET}"]}},
    {"workspaceMount": f"source={NET},target=/w,type=bind"}, {"features": {NET: {}}},
    {"containerEnv": {"A": "${localEnv:X}" + NET}}])
def test_no_trial_when_the_configuration_names_the_network(project_root, docker, data):
    _container(project_root, json.dumps({"image": "x", **data}))
    assert "UNSAFE_COMMAND" in _codes(devcontainer.check(project_root)[1]) and not docker.calls


@pytest.mark.parametrize("files,ok", [
    ({"c.yml": "services: {a: {env_file: '${NOPE:-//srv/h}'}}"}, False),
    ({"c.yml": "include: [altro.yml]", "altro.yml": "services: {b: {env_file: //srv/h}}"}, False),
    ({"c.yml": "include: [{path: [altro.yml]}]", "altro.yml": "services: {b: {env_file: //srv/h}}"}, False),
    ({"c.yml": "services: {a: {extends: {file: altro.yml, service: b}}}",
      "altro.yml": "services: {b: {env_file: //srv/h}}"}, False),
    ({"c.yml": "include: ['oci://r.example/x']"}, False), ({"c.yml": "include: ['${X}.yml']"}, False),
    ({"c.yml": "include: [../../fuori.yml]"}, False), ({"c.yml": "include: 7"}, False),
    ({"c.yml": "include: [altro.yml]\nservices: {a: {extends: b, image: x, build: .,\n"
               " volumes: ['.:/w', 'db:/x'], environment: {D: 'postgres://u@db/x', R: 'redis://r'}}}",
      "altro.yml": "include: [c.yml]\nservices: {b: {image: 'r.example/x:1'}}"}, True),
])
def test_compose_files_are_followed(project_root, docker, files, ok):
    _container(project_root, json.dumps({"dockerComposeFile": "c.yml", "service": "a"}))
    for name, text in files.items():
        (project_root / ".devcontainer" / name).write_text(text, encoding="utf-8")
    details = devcontainer.check(project_root)[1]
    assert ("UNSAFE_COMMAND" not in _codes(details)) is ok and bool(docker.calls) is ok


def test_ordinary_devcontainer_starts(project_root, docker):
    _container(project_root, json.dumps({
        "image": "mcr.microsoft.com/devcontainers/base:bookworm", "forwardPorts": [3000],
        "features": {"ghcr.io/devcontainers/features/node:1": {"version": "22"}},
        "customizations": {"vscode": {"settings": {"a.url": "https://x.example/a//b"}}},
        "mounts": ["source=cache,target=/c,type=volume"], "postCreateCommand": "npm ci && echo ok"}))
    assert devcontainer.check(project_root)[0] == Status.PASS and docker.calls
