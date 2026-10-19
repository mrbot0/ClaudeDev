import time

import pytest
from reqfactory import make_requirements, make_wave, write_requirements, write_wave

from avt import requirements, waveplan, waves
from avt.errors import AvtError

SCRIPT = "skills/wave-planning/scripts/wave-validate.py"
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
    assert time.perf_counter() - start < 5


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
    same = make_wave("W02", [], [{"produces": ["`get_user() -> User`"]},
                                 {"uses": ["`get_user()` (W02-T01)"]}])
    found = _validate(tmp_path, doc=_doc("bozza"), w02=same)
    assert _codes(found) == ["IFACE_NOT_PRODUCED"] and "stessa wave" in found[0].message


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
