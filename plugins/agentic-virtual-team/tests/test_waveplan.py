import subprocess
import sys
import time

import pytest
from reqfactory import make_requirements, make_wave, write_requirements, write_wave

from avt import requirements, waveplan, waves
from avt.errors import AvtError

SCRIPT = "skills/wave-planning/scripts/wave-validate.py"
GRAPH = "skills/wave-planning/scripts/wave-graph.py"
SIZE = "skills/wave-planning/scripts/wave-size.py"
REQ = ("### REQ-{n:04d} — Requisito {n}\n- **Criteri di accettazione:**\n"
       "  - Dato x, allora y.\n- **Stato:** {s}\n")


def _doc(*states):
    reqs = [REQ.format(n=i, s=s) for i, s in enumerate(states, 1)]
    return requirements.parse_text(make_requirements(reqs=reqs, nfrs=[]), "r.md")


def _plan(root, **files):
    for old in (root / "docs" / "waves").glob("wave-*.md"):
        old.unlink()
    for name, text in files.items():
        write_wave(root, f"wave-{name}.md", text)
    return waveplan.load_dir(root, "docs/waves")


def _validate(root, doc=None, max_tasks=5, **files):
    found, details = _plan(root, **files)
    return details + waveplan.validate(root, found, doc or _doc("approvato"), max_tasks)


def _codes(details):
    return [d.code for d in details]


def test_valid_plan(tmp_path):
    w1 = make_wave("W01", [], [{"produces": ["`get_session() -> Session`"], "reqs": ["REQ-0001"]}])
    w2 = make_wave("W02", ["W01"], [{"uses": ["`get_session()` (W01-T01)"], "reqs": ["REQ-0001"]}])
    assert _validate(tmp_path, w01=w1, w02=w2) == []


def test_cycles(tmp_path):
    a = make_wave("W01", ["W02"], [{}])
    b = make_wave("W02", ["W01"], [{}])
    found, _ = _plan(tmp_path, w01=a, w02=b)
    assert waveplan.cycles(found) == [["W01", "W02", "W01"]]
    details = waveplan.validate(tmp_path, found, _doc("bozza"), 5)
    cyc = [d for d in details if d.code == "DEPENDENCY_CYCLE"]
    assert len(cyc) == 1 and "W01" in cyc[0].message and "W02" in cyc[0].message


def test_self_dependency_and_unknown(tmp_path):
    found, _ = _plan(tmp_path, w03=make_wave("W03", ["W03"], [{}]),
                     w04=make_wave("W04", ["W09"], [{}]))
    assert waveplan.cycles(found) == [["W03", "W03"]]
    details = waveplan.validate(tmp_path, found, _doc("bozza"), 5)
    assert _codes(details).count("DEPENDENCY_CYCLE") == 1
    unknown = [d for d in details if d.code == "DEPENDENCY_UNKNOWN"]
    assert len(unknown) == 1 and "W09" in unknown[0].message
    assert waveplan.ancestors(found)["W04"] == set()


def test_ancestors(tmp_path):
    found, _ = _plan(tmp_path, w01=make_wave("W01", [], [{}]), w02=make_wave("W02", ["W01"], [{}]),
                     w03=make_wave("W03", ["W02"], [{}]))
    assert waveplan.ancestors(found) == {"W01": set(), "W02": {"W01"}, "W03": {"W01", "W02"}}


def _chain(root, n, closed=False):
    """`n` wave in catena costruite in memoria (la lettura dei file è di `avt.waves`)."""
    out = []
    for i in range(1, n + 1):
        wid = f"W{i:04d}"
        deps = [f"W{i - 1:04d}"] if i > 1 else ([f"W{n:04d}"] if closed else [])
        uses = [f"`f{i - 1}()` (W{i - 1:04d}-T01)"] if i > 1 else []
        task = waves.Task(id=f"{wid}-T01", title="t", creates=[f"src/{i}.py"], tests=[f"tests/{i}.py"],
                          uses=uses, produces=[f"`f{i}() -> int`"], text="- [ ] passo")
        out.append(waves.Wave(path=root / "docs" / "waves" / f"wave-{i:04d}.md",
                              meta={"depends_on": deps}, id=wid,
                              sections={"Controllo di uscita": "- ok"}, tasks={task.id: task}))
    return out


def test_long_chain_is_iterative(tmp_path):
    n = 2000
    chain = _chain(tmp_path, n)
    start = time.perf_counter()
    assert waveplan.cycles(chain) == []
    assert len(waveplan.ancestors(chain)[f"W{n:04d}"]) == n - 1
    assert waveplan.validate(tmp_path, chain, _doc("bozza"), 5) == []
    # chiudere la catena su sé stessa deve terminare e riportare un solo ciclo
    ring = waveplan.cycles(_chain(tmp_path, n, closed=True))
    assert len(ring) == 1 and len(ring[0]) == n + 1
    assert time.perf_counter() - start < 30


def test_file_overlap(tmp_path):
    overlap = make_wave("W01", [], [{"modifies": ["./src/a.py"]}, {"modifies": ["src/a.py"]}])
    assert _codes(_validate(tmp_path, w01=overlap, doc=_doc("bozza"))) == ["WAVE_FILE_OVERLAP"]
    a = make_wave("W01", [], [{"modifies": ["src/a.py"]}])
    b = make_wave("W02", ["W01"], [{"modifies": ["src/a.py"]}])
    assert _validate(tmp_path, w01=a, w02=b, doc=_doc("bozza")) == []


def _iface(tmp_path, use, deps=("W01",)):
    files = {"w01": make_wave("W01", [], [{"produces": ["`get_user() -> User`"]}]),
             "w02": make_wave("W02", [], [{"produces": ["`other() -> int`"]}]),
             "w03": make_wave("W03", list(deps), [{"uses": [use]}])}
    return [d for d in _validate(tmp_path, doc=_doc("bozza"), **files)
            if d.code == "IFACE_NOT_PRODUCED"]


def test_iface_not_produced(tmp_path):
    assert _iface(tmp_path, "`get_user()` (W01-T01)") == []
    assert len(_iface(tmp_path, "`get_user()`")) == 1                     # senza produttore
    assert len(_iface(tmp_path, "`get_user()` (W09-T01)")) == 1           # wave inesistente
    assert len(_iface(tmp_path, "`get_user()` (W01-T07)")) == 1           # task inesistente
    assert len(_iface(tmp_path, "`get_other()` (W01-T01)")) == 1          # nome non prodotto
    assert len(_iface(tmp_path, "`other()` (W02-T01)")) == 1              # W02 non è una dipendenza
    assert len(_iface(tmp_path, "`get_user()` (W01-T01)", deps=())) == 1  # W01 non è una dipendenza
    # cifre non ASCII: il secondo produttore è inesistente, non ignorato
    assert len(_iface(tmp_path, "`get_user()` (W01-T01) (W٠٩-T٠١)")) == 1
    same = make_wave("W02", [], [{"produces": ["`get_user() -> User`"]},
                                 {"uses": ["`get_user()` (W02-T01)"]}])
    found = _validate(tmp_path, doc=_doc("bozza"), w02=same)
    assert _codes(found) == ["IFACE_NOT_PRODUCED"] and "stessa wave" in found[0].message


@pytest.mark.parametrize("empty", ["nessuna", "Nessuna.", "`nessuna`", "nessuno", "-", ""])
def test_task_without_interfaces_can_say_so(tmp_path, empty):
    w1 = make_wave("W01", [], [{"uses": [empty], "produces": [empty], "reqs": ["REQ-0001"]}])
    assert _validate(tmp_path, w01=w1) == []


def test_iface_transitive_and_qualified(tmp_path):
    w1 = make_wave("W01", [], [{"produces": ["`db.session.get_session() -> Session`"]}])
    w2 = make_wave("W02", ["W01"], [{}])
    w3 = make_wave("W03", ["W02"], [{"uses": ["`get_session()` (W01-T01) [contratto: db-v1]"]}])
    assert _validate(tmp_path, doc=_doc("bozza"), w01=w1, w02=w2, w03=w3) == []


def test_coverage_and_tasks(tmp_path):
    doc = _doc("approvato", "approvato", "bozza")
    cover = make_wave("W01", [], [{"reqs": ["REQ-0001", "REQ-0099"]}])
    found = _validate(tmp_path, doc=doc, w01=cover)
    assert [(d.code, d.severity, d.where) for d in found] == [
        ("UNDEFINED_ID", "warning", "W01-T01"), ("REQ_NOT_COVERED", "error", "REQ-0002")]
    bare = make_wave("W01", [], [{"tests": [], "steps": [], "reqs": ["REQ-0001", "REQ-0002"]}],
                     exit_check=False)
    found = _validate(tmp_path, doc=doc, w01=bare)
    assert sorted(_codes(found)) == ["TASK_WITHOUT_EXIT", "TASK_WITHOUT_EXIT", "TASK_WITHOUT_TEST"]
    wave_level = [d for d in found if d.where.endswith("wave-w01.md")]
    assert len(wave_level) == 1 and wave_level[0].where == "docs/waves/wave-w01.md"
    big = make_wave("W01", [], [{"reqs": ["REQ-0001", "REQ-0002"]}] + [{}] * 5)
    assert _codes(_validate(tmp_path, doc=doc, max_tasks=5, w01=big)) == ["WAVE_TOO_LARGE"]
    assert _validate(tmp_path, doc=doc, max_tasks=6, w01=big) == []


def test_index_mismatch_and_invalid_file(tmp_path):
    index = "---\nschema_version: 1\ntype: wave-index\nwaves: [W01, W02, W03]\n---\n\n# Indice\n"
    write_wave(tmp_path, "00-indice.md", index)
    both = {"w01": make_wave("W01", [], [{}]), "w02": make_wave("W02", ["W01"], [{}])}
    found = _validate(tmp_path, doc=_doc("bozza"), **both)
    assert [(d.code, d.severity) for d in found] == [("WAVE_INDEX_MISMATCH", "warning")]
    found = _validate(tmp_path, doc=_doc("bozza"), w09="# niente frontmatter\n", **both)
    assert sorted(_codes(found)) == ["WAVE_INDEX_MISMATCH", "WAVE_INVALID"]
    invalid = next(d for d in found if d.code == "WAVE_INVALID")
    assert invalid.severity == "error" and invalid.where == "docs/waves/wave-w09.md"


def test_duplicate_id_and_task_problems(tmp_path):
    same = make_wave("W01", [], [{}])
    found = _validate(tmp_path, doc=_doc("bozza"), w01=same, w01b=same)
    assert _codes(found) == ["WAVE_INVALID"]
    text = make_wave("W01", [], [{}]).replace("- **Requisiti:** nessuno\n", "")
    found = _validate(tmp_path, doc=_doc("bozza"), w01=text)
    assert _codes(found) == ["WAVE_INVALID"] and "Requisiti" in found[0].message


def test_load_dir_missing(tmp_path):
    for arg in ("docs/waves", "nulla"):
        with pytest.raises(AvtError) as exc:
            waveplan.load_dir(tmp_path, arg)
        assert exc.value.code == "WAVES_NOT_FOUND" and exc.value.status == "fail"
    (tmp_path / "docs" / "waves").mkdir(parents=True)
    with pytest.raises(AvtError) as exc:
        waveplan.load_dir(tmp_path, "docs/waves")
    assert exc.value.code == "WAVES_NOT_FOUND"


def test_cli(project_root, run_script):
    req = write_requirements(project_root, make_requirements(
        reqs=[REQ.format(n=1, s="approvato")], nfrs=[]))
    write_wave(project_root, "wave-01.md", make_wave(
        "W01", [], [{"produces": ["`get_session() -> Session`"], "reqs": ["REQ-0001"]}]))
    write_wave(project_root, "wave-02.md", make_wave(
        "W02", ["W01"], [{"uses": ["`get_session()` (W01-T01)"], "reqs": ["REQ-0001"]}]))
    code, out = run_script(SCRIPT, "--waves", "docs/waves/", "--requirements", str(req))
    assert code == 0 and out["status"] == "pass" and out["waves"] == 2 and out["tasks"] == 2
    code, out = run_script(SCRIPT, "--waves", "docs/nulla/", "--requirements", str(req))
    assert code == 1 and out["details"][0]["code"] == "WAVES_NOT_FOUND"
    write_wave(project_root, "wave-02.md", make_wave("W02", ["W01"], [{"uses": ["`get_x()`"]}]))
    code, out = run_script(SCRIPT, "--waves", "docs/waves", "--requirements", str(req))
    assert code == 1 and "IFACE_NOT_PRODUCED" in {d["code"] for d in out["details"]}


def test_index_in_custom_folder(tmp_path):
    folder = tmp_path / "piano" / "wave"
    folder.mkdir(parents=True)
    (folder / "wave-01.md").write_text(make_wave("W01", [], [{}]), encoding="utf-8", newline="\n")
    (folder / "00-indice.md").write_text(
        "---\nschema_version: 1\ntype: wave-index\nwaves: [W01, W02]\n---\n\n# Indice\n",
        encoding="utf-8", newline="\n")
    found, _ = waveplan.load_dir(tmp_path, "piano/wave")
    details = waveplan.validate(tmp_path, found, _doc("bozza"), 5)
    assert [(d.code, d.where) for d in details] == [("WAVE_INDEX_MISMATCH", "piano/wave/00-indice.md")]
    assert waves.parse_index(tmp_path, folder)["waves"] == ["W01", "W02"]
    assert waves.parse_index(tmp_path) == {}


# ---- grafo, percorso critico, Mermaid ----

def _sized(root, spec, **meta):
    """spec: {wave: (depends_on, numero di task)}"""
    files = {w.lower(): make_wave(w, deps, [{}] * n, **meta) for w, (deps, n) in spec.items()}
    found, _ = _plan(root, **files)
    return found


DIAMOND = {"W01": ([], 2), "W02": (["W01"], 1), "W03": (["W01"], 3), "W04": (["W02", "W03"], 1)}


def test_critical_path(tmp_path):
    assert waveplan.critical_path(_sized(tmp_path, DIAMOND)) == ["W01", "W03", "W04"]
    tie = dict(DIAMOND, W02=(["W01"], 2), W03=(["W01"], 2))
    assert waveplan.critical_path(_sized(tmp_path, tie)) == ["W01", "W02", "W04"]


def test_critical_path_edges(tmp_path):
    assert waveplan.critical_path([]) == []
    assert waveplan.critical_path(_sized(tmp_path, {"W01": ([], 1)})) == ["W01"]
    # due catene disgiunte con lo stesso peso: vince la sequenza minore
    two = {"W01": ([], 1), "W02": (["W01"], 1), "W03": ([], 1), "W04": (["W03"], 1)}
    assert waveplan.critical_path(_sized(tmp_path, two)) == ["W01", "W02"]
    # una dipendenza sconosciuta non entra nel percorso
    assert waveplan.critical_path(_sized(tmp_path, {"W01": (["W09"], 1)})) == ["W01"]


def test_mermaid(tmp_path):
    found = _sized(tmp_path, DIAMOND)
    text = waveplan.mermaid(found, ["W01", "W03", "W04"])
    assert text.startswith("graph TD")
    assert 'W01["W01 prova (2 task)"]' in text and 'W02["W02 prova (1 task)"]' in text
    assert "W01 --> W03" in text and "W02 --> W04" in text
    assert "class W01,W03,W04 critical" in text
    assert "classDef critical" in text
    plain = waveplan.mermaid(found, [])
    assert "class " not in plain.replace("classDef", "")


def test_mermaid_escapes_label(tmp_path):
    found = _sized(tmp_path, {"W01": ([], 1)})
    found[0].meta["name"] = 'di "prova" [x]\n# `k` <b>'
    line = next(l for l in waveplan.mermaid(found, []).splitlines() if l.strip().startswith("W01["))
    label = line.strip()[len("W01["):-1]
    assert label.startswith('"') and label.endswith('"')
    inner = label[1:-1]
    for bad in ('"', "[", "]", "\n", "`", "<", ">"):
        assert bad not in inner
    assert "#quot;" in inner and "#91;" in inner and "#93;" in inner


def test_graph_and_mermaid_linear_on_long_chain(tmp_path):
    n = 2000
    chain = _chain(tmp_path, n)
    start = time.perf_counter()
    path = waveplan.critical_path(chain)
    assert path == [f"W{i:04d}" for i in range(1, n + 1)]
    text = waveplan.mermaid(chain, path)
    assert text.count("-->") == n - 1 and "class W0001,W0002" in text
    assert time.perf_counter() - start < 30


def test_graph_cli(project_root, run_script):
    for w, (deps, n) in DIAMOND.items():
        write_wave(project_root, f"wave-{w[1:]}.md", make_wave(w, deps, [{}] * n))
    code, out = run_script(GRAPH, "--waves", "docs/waves/")
    assert code == 0 and out["status"] == "pass"
    assert out["critical_path"] == ["W01", "W03", "W04"]
    assert out["mermaid"].startswith("graph TD") and "class W01,W03,W04 critical" in out["mermaid"]
    assert not list((project_root / "docs" / "waves").glob("*.mmd"))


def test_graph_cycle(project_root, run_script):
    write_wave(project_root, "wave-01.md", make_wave("W01", ["W02"], [{}]))
    write_wave(project_root, "wave-02.md", make_wave("W02", ["W01"], [{}]))
    code, out = run_script(GRAPH, "--waves", "docs/waves/")
    assert code == 1 and out["status"] == "fail" and "mermaid" not in out
    assert "DEPENDENCY_CYCLE" in {d["code"] for d in out["details"]}
    code, out = run_script(GRAPH, "--waves", "docs/nulla/")
    assert code == 1 and out["details"][0]["code"] == "WAVES_NOT_FOUND"


# ---- proporzione piano/codice ----

def _code(root, rel, lines, blank=0):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(["x = 1"] * lines + [""] * blank) + "\n", encoding="utf-8", newline="\n")


def _one_task_plan(root, **spec):
    task_spec = dict({"creates": ["src/a.py"], "steps": [f"s{i}" for i in range(15)]}, **spec)
    found, _ = _plan(root, w01=make_wave("W01", [], [task_spec]))
    task = next(iter(found[0].tasks.values()))
    assert len([l for l in task.text.splitlines() if l.strip()]) == 20
    return found


def test_sizes(tmp_path):
    found = _one_task_plan(tmp_path)
    _code(tmp_path, "src/a.py", 40, blank=7)
    rows, details = waveplan.sizes(tmp_path, found)
    assert rows == [{"id": "W01", "plan_lines": 20, "code_lines": 40, "ratio": 0.5}] and details == []
    _code(tmp_path, "src/a.py", 10)
    _code(tmp_path, "tests/test_w01_t01.py", 500)  # i test non contano
    rows, _ = waveplan.sizes(tmp_path, found)
    assert rows[0]["ratio"] == 2.0 and rows[0]["code_lines"] == 10


def test_sizes_modifies_and_unmeasurable_task(tmp_path):
    found, _ = _plan(tmp_path, w01=make_wave("W01", [], [
        {"creates": ["src/a.py"], "modifies": ["src/b.py"]}, {"creates": ["src/missing.py"]}]))
    _code(tmp_path, "src/a.py", 5)
    _code(tmp_path, "src/b.py", 5)
    rows, _ = waveplan.sizes(tmp_path, found)
    first = found[0].tasks["W01-T01"]
    expected = len([l for l in first.text.splitlines() if l.strip()])
    assert rows[0]["plan_lines"] == expected and rows[0]["code_lines"] == 10  # T02 non è misurabile


def test_sizes_no_code(tmp_path):
    found = _one_task_plan(tmp_path)
    rows, details = waveplan.sizes(tmp_path, found)
    assert rows == [{"id": "W01", "plan_lines": 0, "code_lines": 0, "ratio": None}] and details == []


def test_sizes_stay_inside_root(tmp_path):
    outside = tmp_path / "fuori"
    _code(outside, "secret.py", 50)
    root = tmp_path / "progetto"
    root.mkdir()
    found, _ = _plan(root, w01=make_wave("W01", [], [
        {"creates": ["../fuori/secret.py"]}, {"creates": [str(outside / "secret.py")]},
        {"creates": ["src/../../fuori/secret.py"]}, {"creates": ["C:/windows/x.py"]},
        {"creates": ["/etc/passwd"]}]))
    rows, details = waveplan.sizes(root, found)
    assert rows[0]["code_lines"] == 0 and rows[0]["ratio"] is None
    assert {d.code for d in details} == {"FILE_SKIPPED"} and len(details) == 5
    assert all(d.severity == "warning" for d in details)


def test_sizes_skip_links(tmp_path):
    root = tmp_path / "progetto"
    _code(tmp_path / "fuori", "a.py", 30)
    (root / "src").mkdir(parents=True)
    made = []
    try:
        (root / "src" / "f.py").symlink_to(tmp_path / "fuori" / "a.py")
        made.append("src/f.py")
    except (OSError, NotImplementedError):
        pass
    try:
        (root / "src" / "dir").symlink_to(tmp_path / "fuori", target_is_directory=True)
        made.append("src/dir/a.py")
    except (OSError, NotImplementedError):
        if sys.platform == "win32":  # giunzione: non richiede privilegi
            done = subprocess.run(["cmd", "/c", "mklink", "/J", str(root / "src" / "dir"),
                                   str(tmp_path / "fuori")], capture_output=True)
            if done.returncode == 0:
                made.append("src/dir/a.py")
    if not made:
        pytest.skip("collegamenti non disponibili")
    found, _ = _plan(root, w01=make_wave("W01", [], [{"creates": [p]} for p in made]))
    rows, details = waveplan.sizes(root, found)
    assert rows[0]["code_lines"] == 0
    assert sorted(d.where for d in details) == sorted(made)


def test_sizes_too_big_file(tmp_path, monkeypatch):
    found = _one_task_plan(tmp_path)
    _code(tmp_path, "src/a.py", 100)
    monkeypatch.setattr(waveplan, "MAX_INPUT_BYTES", 100)
    rows, details = waveplan.sizes(tmp_path, found)
    assert rows[0]["code_lines"] == 0
    assert [(d.code, d.severity, d.where) for d in details] == [("FILE_SKIPPED", "warning", "src/a.py")]


def test_size_cli(project_root, run_script):
    _one_task_plan(project_root)
    code, out = run_script(SIZE, "--waves", "docs/waves/")
    assert code == 3 and out["status"] == "not_run"
    assert out["details"][0]["code"] == "CODE_NOT_AVAILABLE"
    assert out["waves"] == [{"id": "W01", "plan_lines": 0, "code_lines": 0, "ratio": None}]
    _code(project_root, "src/a.py", 40)
    code, out = run_script(SIZE, "--waves", "docs/waves/")
    assert code == 0 and out["status"] == "pass" and out["waves"][0]["ratio"] == 0.5
    _code(project_root, "src/a.py", 10)
    code, out = run_script(SIZE, "--waves", "docs/waves/")
    assert code == 1 and [d["code"] for d in out["details"]] == ["PLAN_TOO_LONG"]
    assert out["waves"][0]["ratio"] == 2.0
    code, out = run_script(SIZE, "--waves", "docs/nulla/")
    assert code == 1 and out["details"][0]["code"] == "WAVES_NOT_FOUND"


def test_cli_validate_details_are_capped(project_root, run_script):
    req = write_requirements(project_root, make_requirements(reqs=[REQ.format(n=1, s="bozza")],
                                                             nfrs=[]))
    write_wave(project_root, "wave-01.md",
               make_wave("W01", [], [{"tests": [], "steps": []} for _ in range(2500)]))
    code, out = run_script(SCRIPT, "--waves", "docs/waves", "--requirements", str(req))
    assert code == 1 and len(out["details"]) == 1001
    total = int(out["summary"].split()[0])
    assert total > 5000 and out["details"][-1]["code"] == "DETAILS_TRUNCATED"
    assert f"su {total}" in out["details"][-1]["message"]
