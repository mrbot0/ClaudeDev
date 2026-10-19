import json

from avt.entries import write_entry
from avt.paths import area_path

DJ = "skills/decision-journal/scripts/"
COLLECT = DJ + "decisions.py"
RELEVANCE = DJ + "relevance.py"
SUMMARY = DJ + "summary-check.py"
CONFLICTS = DJ + "decision-conflicts.py"

TITLES = ["Obiettivo del progetto e stato attuale", "Requisiti principali e loro stato",
          "Architettura scelta e perché", "Decisioni rilevanti in ordine cronologico",
          "Cosa è cambiato rispetto alle decisioni iniziali",
          "Rischi aperti e problemi noti", "Lezioni apprese più importanti", "Prossimi passi"]


def _dec(root, n, created="2026-10-16T09:00:00+02:00", subject="db", decision="Postgres",
         prefix="DEC", status="active", **extra):
    meta = {"schema_version": 1, "id": f"{prefix}-{n:04d}", "type": "decision", "level": "project",
            "author": "ArchitectureModeling", "created": created, "status": status,
            "subject": subject, "decision": decision, "reason": "perché", "impact": "low",
            "reversible": True}
    meta.update(extra)
    write_entry(area_path(root, "decisioni", create=True) / f"{meta['id']}.md", meta, "")
    return meta["id"]


def _summary(root, titles=TITLES, extra="", name="riepilogo-progetto.md"):
    body = "".join(f"## {i}. {t}\n\nTesto.\n\n" for i, t in enumerate(titles, 1))
    path = root / "docs" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Riepilogo\n\n" + body + extra, encoding="utf-8")
    return f"docs/{name}"


def _adr(root, n=3):
    meta = {"schema_version": 1, "id": f"ADR-{n:04d}", "type": "adr", "level": "project",
            "author": "A", "created": "2026-10-10T09:00:00+02:00", "status": "active"}
    write_entry(area_path(root, "adr", create=True) / f"ADR-{n:04d}.md", meta, "## Contesto\n")


def _collected(root):
    return json.loads((area_path(root, "stato") / "decisioni-raccolte.json")
                      .read_text(encoding="utf-8"))


def test_collect_since(project_root, run_script):
    _dec(project_root, 1, created="2026-10-10T09:00:00+02:00")
    _dec(project_root, 2, created="2026-10-16T09:00:00+02:00")
    code, out = run_script(COLLECT, "--root", str(project_root), "collect", "--since", "2026-10-15")
    assert code == 0 and out["count"] == 1
    assert out["path"].replace("\\", "/").endswith(".team-memory/stato/decisioni-raccolte.json")
    data = _collected(project_root)
    assert data["since"] == "2026-10-15" and [i["id"] for i in data["items"]] == ["DEC-0002"]
    assert data["collected"] == "2026-10-17T10:00:00+02:00"


def test_collect_kinds_and_bad_since(project_root, run_script):
    _dec(project_root, 1, prefix="RUL", type="ruling", ruling="x", conflict="y", cost_if_wrong="z")
    _adr(project_root)
    apr = area_path(project_root, "approvazioni", create=True)
    base = {"schema_version": 1, "type": "approval", "level": "project", "author": "A",
            "created": "2026-10-16T09:00:00+02:00", "status": "answered", "kind": "approval",
            "phase": "contesto", "question": "q"}
    write_entry(apr / "APR-0001.md", {**base, "id": "APR-0001", "answer": "ok"}, "")
    write_entry(apr / "APR-0002.md", {**base, "id": "APR-0002", "answer": None}, "")
    les = area_path(project_root, "lezioni", create=True)
    lbase = {"schema_version": 1, "type": "lesson", "level": "project", "author": "A",
             "created": "2026-10-16T09:00:00+02:00"}
    write_entry(les / "LES-0001.md", {**lbase, "id": "LES-0001", "status": "active"}, "")
    write_entry(les / "LES-0002.md", {**lbase, "id": "LES-0002", "status": "obsolete"}, "")
    rsk = area_path(project_root, "rischi", create=True)
    write_entry(rsk / "RSK-0001.md", {"schema_version": 1, "id": "RSK-0001", "type": "risk",
                                      "created": "2026-10-16T09:00:00+02:00",
                                      "status": "open"}, "")
    code, out = run_script(COLLECT, "--root", str(project_root), "collect", "--since", "2026-10-15")
    assert code == 0
    assert sorted(i["id"] for i in _collected(project_root)["items"]) == [
        "APR-0001", "LES-0001", "RSK-0001", "RUL-0001"]  # ADR creato il 10 resta fuori
    code, out = run_script(COLLECT, "--root", str(project_root), "collect", "--since", "ieri")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_collect_date_only_is_midnight_in_now_timezone(project_root, run_script):
    _dec(project_root, 1, created="2026-10-14T23:30:00+02:00")
    _dec(project_root, 2, created="2026-10-15T00:30:00+02:00")
    code, out = run_script(COLLECT, "--root", str(project_root), "collect", "--since", "2026-10-15")
    assert out["count"] == 1


def test_collect_yaml_date_created(project_root, run_script):
    _dec(project_root, 1)
    path = area_path(project_root, "decisioni") / "DEC-0001.md"
    path.write_text(path.read_text(encoding="utf-8").replace(
        "created: '2026-10-16T09:00:00+02:00'", "created: 2026-10-16"), encoding="utf-8")
    code, out = run_script(COLLECT, "--root", str(project_root), "collect", "--since", "2026-10-15")
    assert code == 0 and out["count"] == 0  # una data senza ora né fuso non è un orario valido


def test_collect_excludes_created_without_timezone_or_unreadable(project_root, run_script):
    _dec(project_root, 1, created="2026-10-16T09:00:00")  # senza fuso
    _dec(project_root, 2, created="non una data")
    _dec(project_root, 3)
    path = area_path(project_root, "decisioni") / "DEC-0004.md"
    _dec(project_root, 4)
    path.write_text(path.read_text(encoding="utf-8").replace(
        "created: '2026-10-16T09:00:00+02:00'\n", ""), encoding="utf-8")  # mancante
    code, out = run_script(COLLECT, "--root", str(project_root), "collect", "--since", "2026-10-15")
    assert code == 0 and out["count"] == 1
    assert [i["id"] for i in _collected(project_root)["items"]] == ["DEC-0003"]


def _relevance(run_script, root, items, tmp_name="in.json"):
    (root / tmp_name).write_text(json.dumps(items), encoding="utf-8")
    code, out = run_script(RELEVANCE, "--root", str(root), "--input", tmp_name)
    assert code == 0, out
    return {r["id"]: r["reasons"] for r in out["relevant"]}, out


def test_relevance_rules(project_root, run_script):
    base = {"type": "decision", "impact": "low", "reversible": True, "status": "active"}
    items = [{**base, "id": "DEC-0001"},
             {**base, "id": "DEC-0002", "reversible": False},
             {**base, "id": "DEC-0003", "areas": ["a", "b"]},
             {**base, "id": "DEC-0004", "areas": ["a"]},
             {**base, "id": "DEC-0005", "impact": "medium"},
             {**base, "id": "DEC-0006", "user_approved": "APR-0001"},
             {**base, "id": "DEC-0007", "supersedes": ["DEC-0001"]},
             {"type": "approval", "id": "APR-0001", "answer": "ok"},
             {"type": "approval", "id": "APR-0002", "answer": None},
             {"type": "adr", "id": "ADR-0001", "status": "active"},
             {"type": "lesson", "id": "LES-0001", "status": "active"}]
    got, out = _relevance(run_script, project_root, items)
    assert "DEC-0001" not in got and "DEC-0004" not in got and "APR-0002" not in got
    assert "irreversibile" in got["DEC-0002"]
    assert got["DEC-0003"] and got["DEC-0005"] and got["DEC-0006"] and got["DEC-0007"]
    assert got["APR-0001"] and got["ADR-0001"] and got["LES-0001"] == ["contesto"]
    assert out["count"] == len(out["relevant"]) == len(got)
    cal = area_path(project_root, "calibrazione", create=True)
    (cal / "parametri.yaml").write_text(
        "profiles:\n  cloud:\n    decision_journal.min_impact:\n      value: high\n",
        encoding="utf-8")
    got, _ = _relevance(run_script, project_root, items)
    assert "DEC-0005" not in got and "DEC-0002" in got


def test_relevance_input_invalid(project_root, run_script):
    code, out = run_script(RELEVANCE, "--root", str(project_root), "--input", "manca.json")
    assert code == 1 and out["details"][0]["code"] == "INPUT_INVALID"
    (project_root / "x.json").write_text("{non json", encoding="utf-8")
    code, out = run_script(RELEVANCE, "--root", str(project_root), "--input", "x.json")
    assert code == 1 and out["details"][0]["code"] == "INPUT_INVALID"
    (project_root / "y.json").write_text('{"items": [1]}', encoding="utf-8")
    code, out = run_script(RELEVANCE, "--root", str(project_root), "--input", "y.json")
    assert code == 1 and out["details"][0]["code"] == "INPUT_INVALID"


def test_relevance_accepts_collect_file(project_root, run_script):
    (project_root / "c.json").write_text(json.dumps(
        {"since": "x", "items": [{"type": "decision", "id": "DEC-0001", "impact": "high"}]}),
        encoding="utf-8")
    code, out = run_script(RELEVANCE, "--root", str(project_root), "--input", "c.json")
    assert code == 0 and out["count"] == 1


def test_summary_ok_and_missing(project_root, run_script):
    _adr(project_root, 3)
    rel = _summary(project_root, extra="Vedi [ADR](../.team-memory/progetto/adr/ADR-0003.md) e "
                   "ADR-0003, [sito](https://x.example/nope.md), [ancora](#top).\n")
    code, out = run_script(SUMMARY, "--root", str(project_root), rel)
    assert code == 0 and out["status"] == "pass", out
    rel = _summary(project_root, TITLES[:-1], name="a.md")
    code, out = run_script(SUMMARY, "--root", str(project_root), rel)
    assert code == 1 and [d["code"] for d in out["details"]] == ["SECTION_MISSING"]
    swapped = TITLES[:6] + [TITLES[7], TITLES[6]]
    rel = _summary(project_root, swapped, name="b.md")
    code, out = run_script(SUMMARY, "--root", str(project_root), rel)
    assert code == 1 and [d["code"] for d in out["details"]] == ["SECTION_ORDER"]


def test_summary_broken_links_and_ids(project_root, run_script):
    rel = _summary(project_root, extra="[ADR](../.team-memory/progetto/adr/ADR-0009.md)\n")
    code, out = run_script(SUMMARY, "--root", str(project_root), rel)
    assert code == 1 and [d["code"] for d in out["details"]] == ["BROKEN_LINK"]
    rel = _summary(project_root, extra="Scelto con DEC-0042 e `DEC-0099` in codice.\n", name="c.md")
    code, out = run_script(SUMMARY, "--root", str(project_root), rel)
    broken = [d for d in out["details"] if d["code"] == "BROKEN_LINK"]
    assert code == 1 and len(broken) == 1 and "DEC-0042" in broken[0]["message"]
    req = area_path(project_root, "requisiti", create=True)
    (req / "requisiti.md").write_text("### REQ-0012 — Export\n", encoding="utf-8")
    rel = _summary(project_root, extra="REQ-0012 ok, REQ-0013 no.\n", name="d.md")
    code, out = run_script(SUMMARY, "--root", str(project_root), rel)
    assert [d for d in out["details"] if "REQ-0013" in d["message"]]
    assert not [d for d in out["details"] if "REQ-0012" in d["message"]]


def test_summary_not_found(project_root, run_script):
    code, out = run_script(SUMMARY, "--root", str(project_root), "docs/manca.md")
    assert code == 1 and out["details"][0]["code"] == "SUMMARY_NOT_FOUND"


def test_conflicts(project_root, run_script):
    _dec(project_root, 1, subject="database-principale", decision="PostgreSQL")
    _dec(project_root, 2, subject="database-principale", decision="MongoDB")
    code, out = run_script(CONFLICTS, "--root", str(project_root))
    assert code == 1 and out["details"][0]["code"] == "CONFLICTING_DECISIONS"
    _dec(project_root, 2, subject="database-principale", decision="MongoDB",
         supersedes=["DEC-0001"])
    code, out = run_script(CONFLICTS, "--root", str(project_root))
    assert code == 0 and out["status"] == "pass"


def test_conflicts_ignores_same_text_and_inactive(project_root, run_script):
    _dec(project_root, 1, subject="s", decision="Uguale")
    _dec(project_root, 2, subject="s", decision="  uguale ")
    _dec(project_root, 3, subject="s", decision="Diversa", status="superseded")
    _dec(project_root, 4, subject="altro", decision="Diversa")
    code, out = run_script(CONFLICTS, "--root", str(project_root))
    assert code == 0


def test_summary_rejects_network_and_out_of_root_links(project_root, monkeypatch):
    from pathlib import Path
    from avt import journal
    targets = ["%5C%5Cattacker%5Cshare%5Cx.md", r"\\host\share\x.md", "C:/Windows/win.ini",
               "%2F%2Fhost/x.md", "../../outside-root.md", "//host/x.md", "D%3A%5Cx.md"]
    extra = "\n".join(f"[l{i}]({t})" for i, t in enumerate(targets)) + "\n"
    rel = _summary(project_root, extra=extra)
    root = project_root.resolve()
    real_exists = Path.exists
    seen = []

    def spy(self, *a, **k):
        seen.append(self)
        return real_exists(self, *a, **k)

    monkeypatch.setattr(Path, "exists", spy)
    details = journal.check_summary(project_root, Path(rel))
    broken = [d for d in details if d.code == "BROKEN_LINK"]
    assert len(broken) == len(targets), details
    assert all(p.resolve(strict=False).is_relative_to(root) for p in seen), seen
