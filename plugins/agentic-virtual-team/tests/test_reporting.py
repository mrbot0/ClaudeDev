import yaml

RC = "skills/project-reporting/scripts/report-check.py"

APPROVAL_TITLES = ["Che cosa è successo", "Che cosa si chiede", "Opzioni con le conseguenze",
                   "Raccomandazione"]
NOTIFICATION_TITLES = ["Che cosa è successo", "Che cosa cambia per l'utente", "Prossimo passo"]
STATUS_TITLES = ["Dove siamo", "Fatto di recente", "In corso", "In attesa dell'utente",
                 "Problemi e rischi", "Costo e tempo", "Prossimi passi"]

OPTIONS = [{"id": "A", "label": "Prima", "consequences": "x"},
           {"id": "B", "label": "Seconda", "consequences": "y"},
           {"id": "reject", "label": "Non approvo", "consequences": "z"}]


def _msg(root, titles, meta=None, name="m.md", filler=""):
    head = ""
    if meta is not None:
        head = "---\n" + yaml.safe_dump(meta, allow_unicode=True) + "---\n"
    body = "".join(f"## {t}\n\nTesto.\n\n" for t in titles) + filler
    (root / name).write_text(head + body, encoding="utf-8")
    return name


def _meta(**over):
    meta = {"question": "Approvi?", "options": OPTIONS, "recommendation": "B"}
    meta.update(over)
    return meta


def _run(run_script, root, rel, kind):
    return run_script(RC, "--root", str(root), "check", rel, "--kind", kind)


def test_approval_ok(project_root, run_script):
    rel = _msg(project_root, APPROVAL_TITLES, _meta())
    code, out = _run(run_script, project_root, rel, "approval")
    assert code == 0 and out["status"] == "pass", out


def test_approval_missing(project_root, run_script):
    no_reject = _meta(options=OPTIONS[:2])
    rel = _msg(project_root, APPROVAL_TITLES, no_reject)
    code, out = _run(run_script, project_root, rel, "approval")
    assert code == 1
    assert [d["code"] for d in out["details"]] == ["FIELD_MISSING"]
    assert "reject" in out["details"][0]["message"]

    rel = _msg(project_root, APPROVAL_TITLES[:3], _meta(), name="b.md")
    code, out = _run(run_script, project_root, rel, "approval")
    assert code == 1 and [d["code"] for d in out["details"]] == ["FIELD_MISSING"]
    assert "Raccomandazione" in out["details"][0]["message"]

    rel = _msg(project_root, APPROVAL_TITLES, _meta(recommendation="Z"), name="c.md")
    code, out = _run(run_script, project_root, rel, "approval")
    assert code == 1 and [d["code"] for d in out["details"]] == ["FIELD_MISSING"]
    assert "Z" in out["details"][0]["message"]

    rel = _msg(project_root, APPROVAL_TITLES, None, name="d.md")
    code, out = _run(run_script, project_root, rel, "approval")
    assert code == 1 and {d["code"] for d in out["details"]} == {"FIELD_MISSING"}


def test_approval_option_fields(project_root, run_script):
    opts = [{"id": "A", "label": "Prima"}, {"id": "reject", "label": "No", "consequences": "z"}]
    rel = _msg(project_root, APPROVAL_TITLES, _meta(options=opts, recommendation="A"))
    code, out = _run(run_script, project_root, rel, "approval")
    assert code == 1 and "consequences" in out["details"][0]["message"]


def test_notification_and_status(project_root, run_script):
    rel = _msg(project_root, NOTIFICATION_TITLES)
    code, out = _run(run_script, project_root, rel, "notification")
    assert code == 0 and out["status"] == "pass", out
    rel = _msg(project_root, STATUS_TITLES, name="s.md")
    code, out = _run(run_script, project_root, rel, "status")
    assert code == 0, out
    rel = _msg(project_root, [t for t in STATUS_TITLES if t != "Costo e tempo"], name="t.md")
    code, out = _run(run_script, project_root, rel, "status")
    assert code == 1 and [d["code"] for d in out["details"]] == ["FIELD_MISSING"]
    assert "Costo e tempo" in out["details"][0]["message"]


def test_too_long(project_root, run_script):
    probe = _msg(project_root, NOTIFICATION_TITLES, name="probe.md")
    words = len((project_root / probe).read_text(encoding="utf-8").split())
    for extra, expected in ((200 - words, 0), (201 - words, 1)):
        rel = _msg(project_root, NOTIFICATION_TITLES, name="n.md", filler=" ".join(["w"] * extra))
        code, out = _run(run_script, project_root, rel, "notification")
        assert code == expected, out
        if expected:
            assert [d["code"] for d in out["details"]] == ["TOO_LONG"]


def test_heading_variants(project_root, run_script):
    titles = ["1. Che cosa è successo", "2) Che cosa cambia per l'utente", "**Prossimo passo**"]
    rel = _msg(project_root, titles)
    code, out = _run(run_script, project_root, rel, "notification")
    assert code == 0, out
    rel = _msg(project_root, ["Che cosa è successo nella fase", "CHE COSA CAMBIA",
                              "Prossimo passo del team"], name="v.md")
    code, out = _run(run_script, project_root, rel, "notification")
    assert code == 0, out


def test_cli_missing_file(project_root, run_script):
    code, out = _run(run_script, project_root, "manca.md", "status")
    assert code == 1 and out["details"][0]["code"] == "MESSAGE_NOT_FOUND"
    code, out = _run(run_script, project_root, "manca.md", "altro")
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
