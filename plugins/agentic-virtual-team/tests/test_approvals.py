import pytest

from avt import entries
from avt.approvals import create, is_approved, pending, record, require_approved
from avt.errors import AvtError
from avt.paths import area_path

SCRIPT = "skills/user-checkpoint/scripts/approval.py"

REJECT_OPTION = "  - {id: reject, label: Non approvo, consequences: Si rivede}\n"
APPROVAL_MSG = ("---\nquestion: Approvi l'architettura B?\noptions:\n"
                "  - {id: A, label: Microservizi, consequences: Più costi}\n"
                "  - {id: B, label: Monolite modulare, consequences: Più semplice}\n"
                + REJECT_OPTION +
                "recommendation: B\n---\nCorpo del messaggio con àccénti.\n")


def _msg(tmp_path, text=APPROVAL_MSG, name="m.md"):
    f = tmp_path / name
    f.write_text(text, encoding="utf-8")
    return f


def _meta(root, apr):
    return entries.read_entry(area_path(root, "approvazioni") / f"{apr}.md")


def test_create_and_record(project_root, tmp_path):
    apr = create(project_root, "architettura", "approval", _msg(tmp_path))
    assert apr == "APR-0001" and [p["id"] for p in pending(project_root)] == ["APR-0001"]
    meta, body = _meta(project_root, apr)
    assert meta["status"] == "pending" and meta["answer"] is None
    assert meta["author"] == "EngineeringManager" and meta["type"] == "approval"
    assert meta["prepared_by"] == "ProjectReporter" and meta["level"] == "project"
    assert "àccénti" in body
    assert entries.validate_entry(meta, project_root) == []
    assert not is_approved(project_root, "architettura")
    out = record(project_root, apr, "B", notes="ok")
    assert out["answer"] == "B"
    assert pending(project_root) == [] and is_approved(project_root, "architettura")
    meta, _ = _meta(project_root, apr)
    assert meta["status"] == "answered" and meta["notes"] == "ok"
    assert meta["answered_at"] == "2026-10-17T10:00:00+02:00"


def test_record_unknown_option(project_root, tmp_path):
    apr = create(project_root, "architettura", "approval", _msg(tmp_path))
    with pytest.raises(AvtError) as e:
        record(project_root, apr, "C")
    assert e.value.code == "OPTION_UNKNOWN" and e.value.status == "fail"
    assert len(pending(project_root)) == 1


def test_record_twice(project_root, tmp_path):
    apr = create(project_root, "architettura", "approval", _msg(tmp_path))
    record(project_root, apr, "A")
    with pytest.raises(AvtError) as e:
        record(project_root, apr, "B")
    assert e.value.code == "ALREADY_ANSWERED" and e.value.status == "fail"
    assert _meta(project_root, apr)[0]["answer"] == "A"


def test_record_not_found(project_root):
    with pytest.raises(AvtError) as e:
        record(project_root, "APR-0099", "A")
    assert e.value.code == "APPROVAL_NOT_FOUND" and e.value.status == "fail"


def test_phase_unknown(project_root, tmp_path):
    with pytest.raises(AvtError) as e:
        create(project_root, "fase-x", "approval", _msg(tmp_path))
    assert e.value.code == "PHASE_UNKNOWN" and e.value.status == "fail"


def test_reject_does_not_approve(project_root, tmp_path):
    apr = create(project_root, "piano", "approval", _msg(tmp_path))
    record(project_root, apr, "reject")
    assert not is_approved(project_root, "piano")


def test_notification_needs_no_options(project_root, tmp_path):
    msg = _msg(tmp_path, "---\nquestion: Fase completata, procedo.\n---\n")
    apr = create(project_root, "sviluppo", "notification", msg)
    assert pending(project_root)[0]["kind"] == "notification"
    record(project_root, apr, "ok")
    assert pending(project_root) == []
    assert not is_approved(project_root, "sviluppo")  # solo kind approval


@pytest.mark.parametrize("text", [
    "---\nrecommendation: A\n---\n",                                   # no question
    "---\nquestion: Q\n---\n",                                         # no options
    "---\nquestion: Q\noptions:\n  - {id: A, label: a, consequences: c}\nrecommendation: A\n---\n",
    "---\nquestion: Q\noptions:\n  - {id: A, label: a, consequences: c}\n"
    "  - {id: A, label: b, consequences: d}\nrecommendation: A\n---\n",  # duplicate
    "---\nquestion: Q\noptions:\n  - {id: A, label: a, consequences: c}\n"
    "  - {id: B, label: b}\nrecommendation: A\n---\n",                  # no consequences
    "---\nquestion: Q\noptions:\n  - {id: A, label: a, consequences: c}\n"
    "  - {id: B, label: b, consequences: d}\nrecommendation: Z\n---\n",  # bad recommendation
    "senza frontmatter",
])
def test_invalid_message_consumes_no_id(project_root, tmp_path, text):
    with pytest.raises(AvtError) as e:
        create(project_root, "piano", "approval", _msg(tmp_path, text))
    assert e.value.code == "SCHEMA_INVALID" and e.value.status == "fail"
    assert list(area_path(project_root, "approvazioni", create=True).glob("*.md")) == []
    assert create(project_root, "piano", "approval", _msg(tmp_path)) == "APR-0001"


def test_pending_sorted(project_root, tmp_path, monkeypatch):
    monkeypatch.setenv("AVT_NOW", "2026-10-17T12:00:00+02:00")
    a = create(project_root, "piano", "approval", _msg(tmp_path))
    monkeypatch.setenv("AVT_NOW", "2026-10-17T09:00:00+02:00")
    b = create(project_root, "piano", "approval", _msg(tmp_path))
    assert [p["id"] for p in pending(project_root)] == [b, a]
    assert set(pending(project_root)[0]) == {"id", "phase", "kind", "question", "created"}


def test_cli_pending(project_root, run_script, tmp_path):
    msg = _msg(tmp_path)
    code, data = run_script(SCRIPT, "create", "--phase", "architettura", "--kind", "approval",
                            "--file", str(msg))
    assert code == 0 and data["tool"] == "approval" and data["id"] == "APR-0001"
    code, data = run_script(SCRIPT, "pending")
    assert code == 0 and [p["id"] for p in data["pending"]] == ["APR-0001"]
    code, data = run_script(SCRIPT, "record", "--id", "APR-0001", "--answer", "Z")
    assert code == 1 and data["status"] == "fail"
    assert data["details"][0]["code"] == "OPTION_UNKNOWN"
    code, data = run_script(SCRIPT, "record", "--id", "APR-0001", "--answer", "B", "--notes", "ok")
    assert code == 0
    code, data = run_script(SCRIPT, "pending")
    assert data["pending"] == []


def test_approval_without_reject_option_is_refused(project_root, tmp_path):
    text = APPROVAL_MSG.replace(REJECT_OPTION, "")
    with pytest.raises(AvtError) as e:
        create(project_root, "piano", "approval", _msg(tmp_path, text))
    assert e.value.code == "SCHEMA_INVALID" and e.value.status == "fail"
    assert "reject" in e.value.message and pending(project_root) == []
    # una notifica con opzioni non deve offrire il rifiuto
    assert create(project_root, "piano", "notification", _msg(tmp_path, text)) == "APR-0001"


def test_an_explicit_answer_can_be_required(project_root, tmp_path):
    """Un'operazione rischiosa vuole il si dell'utente, non una risposta diversa dal rifiuto."""
    text = """---
question: "Aggiornare?"
options:
  - {id: approve, label: "Si", consequences: "Parte"}
  - {id: piu-avanti, label: "Dopo", consequences: "Resta"}
  - {id: reject, label: "No", consequences: "Resta"}
recommendation: approve
---

Testo
"""
    later, yes = (create(project_root, "sviluppo", "approval", _msg(tmp_path, text))
                  for _ in range(2))
    record(project_root, later, "piu-avanti")
    record(project_root, yes, "approve")
    require_approved(project_root, later)
    with pytest.raises(AvtError) as err:
        require_approved(project_root, later, answer="approve")
    assert err.value.code == "APPROVAL_NEGATIVE"
    require_approved(project_root, yes, answer="approve")


# ---------------------------------------------------------------- il tipo dice che cosa vale il sì
def _asking(line):
    return APPROVAL_MSG.replace("question: Approvi l'architettura B?",
                                f"question: |-\n  Procedo?\n    {line}  \n  Grazie")


def _action_lines():
    from avt import dast, depupdate, oversight, threats
    row = dict.fromkeys(("Elementi", "Categorie", "Minaccia", "P", "I"), "x")
    out = [dast.approval_line("full", "https://s.example.com"), "budget run: 5000000",
           threats.acceptance_line("M-06", row), "accept difference: ordini sha256:0a1b", "skip equivalence: ordini", "git push: h/a/b ramo 0a1b",
           "pr merge: h/a/b #12 squash 0a1b", "terraform plan: infra/prod",
           "terraform apply: infra/prod 0a1b", "config check: staging ansible infra/a sha256:0a",
           "config apply: staging ansible infra/a sha256:0a window:2026-10-17T10:00+02:00/2026-10-17T11:00+02:00", "irreversible migration: 0042 (1.4.0)"]
    out += [depupdate.approval_line(eco, "web", "@a/b", "1.4.0", "2.0.0") for eco in depupdate._NAMES]
    return out + [oversight.resume_line(code) for code in oversight.HALT_CODES]


def test_an_approval_does_not_carry_an_action(project_root, tmp_path):
    for line in _action_lines():
        for phase in ("requisiti", "rilascio"):
            with pytest.raises(AvtError, match="action") as e:
                create(project_root, phase, "approval", _msg(tmp_path, _asking(line)))
            assert (e.value.code, e.value.status) == ("SCHEMA_INVALID", "fail"), line
        create(project_root, "requisiti", "action", _msg(tmp_path, _asking(line)))
    create(project_root, "requisiti", "approval", _msg(tmp_path, _asking("Il budget run: 5 resta")))


@pytest.mark.parametrize("phase,allowed", [
    ("rilascio", True), ("rilascio-produzione", True), ("accettazione", False)])
def test_deploy_line_only_in_a_release_approval(project_root, tmp_path, phase, allowed):
    message = _msg(tmp_path, _asking("deploy production: 1.4.0"))
    if allowed:
        create(project_root, phase, "approval", message)
    else:
        with pytest.raises(AvtError) as e:
            create(project_root, phase, "approval", message)
        assert e.value.code == "SCHEMA_INVALID"


def test_a_handwritten_approval_authorises_no_action(project_root, tmp_path):
    from avt.approvals import missing_lines
    line = "zap full: https://s.example.com"
    text = _asking(line).replace("id: A,", "id: approve,")
    apr = create(project_root, "rilascio", "action", _msg(tmp_path, text))
    record(project_root, apr, "approve")
    path = area_path(project_root, "approvazioni") / f"{apr}.md"
    path.write_text(path.read_text("utf-8").replace("kind: action", "kind: approval"), encoding="utf-8")
    with pytest.raises(AvtError) as e:
        missing_lines(project_root, apr, [line])
    assert e.value.code == "APPROVAL_NOT_FOUND"


# ---------------------------------------------------------------- il sì alla produzione
@pytest.mark.parametrize("other", ["deploy production: 1.5.0", "Deploy Production: 1.4.0",
                                   "deploy production: 1.4.0 prod-eu"])
def test_one_release_for_each_question(project_root, tmp_path, other):
    text = _asking(f"deploy production: 1.4.0\n    {other}")
    for kind in ("action", "approval"):
        with pytest.raises(AvtError) as e:
            create(project_root, "rilascio", kind, _msg(tmp_path, text))
        assert (e.value.code, e.value.status) == ("SCHEMA_INVALID", "fail")


@pytest.mark.parametrize("line,expected", [
    ("deploy production: 1.4.0", True), ("Deploy Production: 1.4.0", True), ("DEPLOY PRODUCTION: 1.4.0", True),
    ("deploy staging: 1.4.0", False)])
def test_a_request_for_production_in_any_case(line, expected):
    from avt.approvals import asks_production
    assert asks_production({"kind": "action", "question": f"Pubblico?\n{line}"}) is expected


def test_a_yes_can_be_marked_once(project_root, tmp_path):
    from avt import approvals
    apr = create(project_root, "rilascio", "action", _msg(tmp_path, APPROVAL_MSG))
    path = area_path(project_root, "approvazioni") / f"{apr}.md"
    body = path.read_text("utf-8").split("---\n", 2)[2]
    assert approvals.used(project_root, apr) is None
    approvals.mark_used(project_root, apr, "1.4.0 in production")
    assert approvals.used(project_root, apr) == "1.4.0 in production"
    assert path.read_text("utf-8").split("---\n", 2)[2] == body
    with pytest.raises(AvtError) as e:
        approvals.mark_used(project_root, apr, "altro")
    assert e.value.code == "APPROVAL_STALE" and approvals.used(project_root, apr) == "1.4.0 in production"


@pytest.mark.parametrize("window, text", [
    ("2026-01-12T22:00+01:00/2026-01-12T23:00+01:00", "è passata"), ("2026-10-17T10:00:01+02:00/2026-10-17T11:00+02:00", "non è ancora"),
    ("2026-10-17T09:00+02:00/2026-10-17T10:00+02:00", "è passata")])
def test_an_apply_is_only_for_its_window(project_root, tmp_path, run_script, window, text):
    """Fuori dalla finestra che l'utente ha letto il sì non vale, e non si consuma."""
    import subprocess
    subprocess.run(["git", "init", "-q", str(project_root)], check=True)
    line = f"config apply: staging ansible infra/a sha256:0a window:{window}"
    apr = create(project_root, "rilascio", "action", _msg(tmp_path, _asking(line).replace("id: A,", "id: approve,")))
    record(project_root, apr, "approve")
    code, out = run_script(SCRIPT, "--root", str(project_root), "check", "--id", apr, "--line", line, "--once")
    assert code == 1 and out["details"][0]["code"] == "OUTSIDE_WINDOW" and text in out["details"][0]["message"]
    assert _meta(project_root, apr)[0].get("used") is None


@pytest.mark.parametrize("window", ["", " window:domani", " window:2026-10-17T10:00/2026-10-17T11:00",
                                    " window:2026-10-17T11:00+02:00/2026-10-17T10:00+02:00"])
def test_an_apply_must_say_its_window(project_root, tmp_path, window):
    with pytest.raises(AvtError, match="window") as e:
        create(project_root, "rilascio", "action", _msg(tmp_path, _asking("config apply: staging ansible infra/a sha256:0a" + window)))
    assert e.value.code == "SCHEMA_INVALID"


@pytest.mark.parametrize("question, body", [
    ("Provo la configurazione?", "Riga:\n`config check: staging ansible infra/a sha256:0a`\n"),
    ("Provo? config check: staging ansible infra/a sha256:0a", ""),
    ("Provo?\n`config check: staging ansible infra/a sha256:0a`", ""), ("Provo \"config check: staging ansible infra/a\"?", "")])
def test_an_action_line_out_of_place_is_refused_at_once(project_root, tmp_path, question, body):
    """La riga vale solo da sola in `question`: lo si dice prima di disturbare l'utente, non dopo il suo sì."""
    text = APPROVAL_MSG.replace("Approvi l'architettura B?", repr(question)) + body
    with pytest.raises(AvtError, match="question") as e:
        create(project_root, "rilascio", "action", _msg(tmp_path, text))
    assert e.value.code == "SCHEMA_INVALID"


def test_check_once_spends_the_yes(project_root, tmp_path, run_script):
    """`--once` segna il sì come usato: un secondo controllo, con o senza `--once`, non autorizza più niente."""
    import subprocess
    subprocess.run(["git", "init", "-q", str(project_root)], check=True)
    line = "config apply: staging ansible infra/a sha256:0a window:2026-10-17T09:30+02:00/2026-10-17T10:30+02:00"
    apr = create(project_root, "rilascio", "action", _msg(tmp_path, _asking(line).replace("id: A,", "id: approve,")))
    record(project_root, apr, "approve")

    def check(text, *more):
        code, out = run_script(SCRIPT, "--root", str(project_root), "check", "--id", apr, "--line", text, *more)
        return code, [d["code"] for d in out["details"]]
    assert check(line) == (0, []) and check(line) == (0, [])
    assert check("config apply: altro", "--once") == (1, ["APPROVAL_MISMATCH"])
    assert check(line, "--once") == (0, [])
    assert check(line, "--once") == check(line) == (1, ["APPROVAL_STALE"])
