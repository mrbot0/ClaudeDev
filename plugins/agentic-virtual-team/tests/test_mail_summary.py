"""`mail-summary-check.py`: prove dei punti e struttura del riepilogo (dati inventati)."""
import json
import re
import shutil
from pathlib import Path

import pytest

from avt import mailsummary, mailthread
from avt.errors import AvtError
from test_mail_thread import ANNA, LUCA, archive, msg

SKILL = Path(__file__).resolve().parents[1] / "skills/mail-analysis/SKILL.md"
REL = ".team-memory/mail/posta/"

POINTS = [
    {"id": "PT-0001", "thread": "T-0001", "kind": "key_point", "status": "key",
     "text": "Servizio attivo da ottobre", "owner": None, "due": None, "opened_by": "MSG-0002",
     "closed_by": None, "evidence": ["MSG-0002"]},
    {"id": "PT-0002", "thread": "T-0001", "kind": "question", "status": "closed",
     "text": "Prezzo al mese: 1.200 euro", "owner": LUCA, "due": None, "opened_by": "MSG-0001",
     "closed_by": "MSG-0002", "evidence": ["MSG-0001", "MSG-0002"]},
    {"id": "PT-0003", "thread": "T-0001", "kind": "request", "status": "open",
     "text": "Inviare il contratto", "owner": LUCA, "due": "2026-10-30", "opened_by": "MSG-0002",
     "closed_by": None, "evidence": ["MSG-0002"]},
]


def _block(fence, start):
    text = SKILL.read_text(encoding="utf-8")
    return next(b for b in re.findall(rf"{fence}\n(.*?)\n`{{3,4}}\n", text, re.S) if b.startswith(start))


def example():
    """L'esempio della skill e anche un test: con le sue note deve passare cosi com'e."""
    return _block("````markdown", "# ")


NOTES = [json.loads(x) for x in _block("```json", '{"kind": "themes"').split("\n")]


@pytest.fixture
def mail(project_root):
    """Due thread (offerta: 1 e 2; pranzo: 3, precedente), con bozza e controllo."""
    folder = project_root / REL

    class Mail:
        rows = [msg(1, 2, body="Quanto costa?"),
                msg(2, 14, "R: Offerta", "Mandami il contratto", frm=LUCA, to=[ANNA], refs=["<1@x>"]),
                msg(3, 1, "Pranzo", "Va bene", frm="zoe@x.test")]

        def __init__(self):
            self.points = [dict(p) for p in POINTS]
            self.notes = [dict(n) for n in NOTES]
            self.rows = [json.loads(json.dumps(r)) for r in self.rows]
            self.index = {}

        def read(self, thread=True):
            archive(project_root, self.rows)
            if thread:
                mailthread.build(project_root, REL + "messaggi.jsonl")

        def write(self):
            (folder / "archivio.json").write_text(json.dumps({"unread": [], **self.index}), "utf-8")
            for name, rows in (("punti", self.points), ("note", self.notes)):
                (folder / f"{name}.jsonl").write_text("\n".join(map(json.dumps, rows)), "utf-8")

        def _run(self, out):
            self.details = out[2]
            return out[0], [d.code for d in out[2]]

        def draft(self, **kw):
            self.write()
            return self._run(mailsummary.draft(project_root, REL + "messaggi.jsonl", **kw))

        def text(self, old=None, new=""):
            path = folder / "riepilogo.md"
            text = path.read_text("utf-8")
            if old is not None:
                assert old in text
                text = text.replace(old, new, 1)
                path.write_text(text, "utf-8")
            return text

        def check(self):
            self.write()
            return self._run(mailsummary.check(project_root, REL + "riepilogo.md"))

    out = Mail()
    out.read()
    return out


def test_skill_example_is_the_draft(mail, project_root):
    shutil.rmtree(project_root / REL / "thread")      # gli ID dei thread restano quelli gia dati
    mail.rows = mail.rows[:2]
    mail.read()
    assert mail.draft() == ("pass", [])
    assert [x for x in mail.text().split("\n") if x] == [x for x in example().split("\n") if x]
    assert mail.check() == ("pass", [])


@pytest.mark.parametrize("old,new,code", [
    ("Messaggi: 3. Thread: 2.", "Messaggi: 999. Thread: 77.", "SUMMARY_DATA_MISMATCH"),
    ("Messaggi: 2. Partecipanti", "Messaggi: 1. Partecipanti", "SUMMARY_DATA_MISMATCH"),
    ("] Inviare il contratto", "] Pagare 9000 euro", "POINT_MISMATCH"),
    ("Responsabile: Luca", "Responsabile: Zoe", "POINT_MISMATCH"),
    ("Scadenza: 30/10/2026", "Scadenza: 01/01/2030", "POINT_MISMATCH"),
    ("da ottobre.", "da ottobre. Luca rifiuta.", "POINT_MISMATCH"),
    ("; chiude: [MSG-0002 · 14/09/2026 · Luca]", "", "POINT_MISMATCH"),
    ("- **PT-0003** Luca: Inviare", "- Luca: Inviare", "POINT_MISMATCH"),
    ("### Allegati citati\nNessuno.", "### Allegati citati\n- Nessun contratto firmato", "SUMMARY_DATA_MISMATCH"),
    ("### Punti chiusi", "### Chiusi", "THREAD_SECTION_MISSING"),
    ("## T-0002 — offerta", "## T-0002 — Luca ha accettato 5.000 euro", "THREAD_SECTION_MISSING"),
    ("## Avvisi", "### Decisioni\n- x\n\n## Avvisi", "THREAD_SECTION_MISSING"),
    ("# Riepilogo: posta", "# Riepilogo: posta\n# Luca ha accettato", "THREAD_SECTION_MISSING"),
    ("## Avvisi", "## Avvisi\n- Luca rinuncia", "WARNING_NOT_DECLARED"),
    ("Temi: hosting", "Temi: Luca ha accettato", "SUMMARY_DATA_MISMATCH"),
    ("Sintesi: Luca", "Sintesi: Anna", "SUMMARY_DATA_MISMATCH"),
])
def test_summary_must_match_the_sources(mail, old, new, code):
    use(mail)
    mail.draft()
    assert mail.check() == ("pass", [])
    mail.text(old, new)
    status, codes = mail.check()
    assert status == "fail" and code in codes, mail.details


def use(mail):
    """L'offerta e T-0002 quando c'e anche il pranzo, che ha solo una sintesi."""
    mail.notes.append({"kind": "synthesis", "thread": "T-0001", "text": "Pranzo confermato [MSG-0003]"})
    for item in mail.points + mail.notes:
        if item.get("thread") == "T-0001" and "MSG-0003" not in item["text"]:
            item["thread"] = "T-0002"


def test_moved_line(mail):
    use(mail)
    mail.draft()
    text = mail.text()
    first = next(x for x in text.split("\n") if x.startswith("Periodo") and "Thread" in x)
    mail.text(first + "\n", "")
    mail.text("Temi: hosting\n", f"Temi: hosting\n{first}\n")
    assert mail.check() == ("fail", ["SUMMARY_DATA_MISMATCH"])


@pytest.mark.parametrize("change,code", [
    ({"closed_by": None}, "CLOSED_WITHOUT_CLOSER"), ({"closed_by": "MSG-0400"}, "CLOSED_WITHOUT_CLOSER"),
    ({"closed_by": "MSG-0001"}, "CLOSED_WITHOUT_CLOSER"), ({"closed_by": "MSG-0003"}, "CLOSED_WITHOUT_CLOSER"),
    ({"evidence": []}, "POINT_WITHOUT_EVIDENCE"), ({"evidence": ["MSG-0400"]}, "POINT_WITHOUT_EVIDENCE"),
    ({"opened_by": None}, "POINT_WITHOUT_EVIDENCE"), ({"opened_by": "MSG-0003"}, "POINT_WITHOUT_EVIDENCE"),
    ({"status": "boh"}, "INPUT_INVALID"), ({"kind": "boh"}, "INPUT_INVALID"),
    ({"thread": "T-0400"}, "INPUT_INVALID"), ({"id": "PT-0001"}, "INPUT_INVALID"),
    ({"due": "domani"}, "INPUT_INVALID"), ({"text": "vedi [MSG-0001]"}, "INPUT_INVALID"),
])
def test_wrong_points(mail, change, code):
    use(mail)
    mail.draft()
    mail.points[1].update(change)
    assert mail.draft() == ("fail", [code]) and code in mail.check()[1]


def test_later_message_of_another_thread_can_close(mail):
    mail.notes = NOTES[:1]
    mail.points = [{**POINTS[1], "opened_by": "MSG-0003", "closed_by": "MSG-0002"}]
    assert mail.draft() == ("pass", ["THREAD_WITHOUT_POINTS"]) and mail.check() == ("pass", ["THREAD_WITHOUT_POINTS"])


@pytest.mark.parametrize("note,code", [
    ({"kind": "boh", "text": "x"}, "INPUT_INVALID"), ({"kind": "themes", "text": " "}, "INPUT_INVALID"),
    ({"kind": "themes", "text": "due volte"}, "INPUT_INVALID"),
    ({"kind": "synthesis", "thread": "T-0002", "text": "senza prova"}, "POINT_WITHOUT_EVIDENCE"),
    ({"kind": "synthesis", "thread": "T-0002", "text": "altro thread [MSG-0003]"}, "POINT_WITHOUT_EVIDENCE"),
    ({"kind": "action", "thread": "T-0002", "text": "manca [MSG-0099]"}, "POINT_WITHOUT_EVIDENCE"),
    ({"kind": "action", "thread": "T-0099", "text": "x [MSG-0001]"}, "INPUT_INVALID"),
    ({"kind": "excluded", "threads": "T-0077", "text": "fuori"}, "INPUT_INVALID"),
    ({"kind": "excluded", "threads": "tutti", "text": "fuori"}, "INPUT_INVALID"),
])
def test_wrong_notes(mail, note, code):
    use(mail)
    mail.notes.append(note)
    assert mail.draft() == ("fail", [code])


def test_actions_follow_the_points(mail):
    use(mail)
    mail.draft()
    assert "- **PT-0003** Luca: Inviare il contratto." in mail.text()
    mail.points[2].update(status="closed", opened_by="MSG-0001", closed_by="MSG-0002")
    assert mail.check()[0] == "fail"
    mail.draft()
    text = mail.text()
    assert "- **PT-0003** Luca:" not in text and "- Nota: Anna: verificare" in text
    assert mail.check() == ("pass", [])


def test_exclusions(mail):
    use(mail)
    mail.notes.append({"kind": "only", "threads": "T-0002", "text": "fuori dal brief"})
    mail.draft()
    text = mail.text()
    assert "Thread esclusi (1): tutti gli altri (fuori dal brief)" in text and "## T-0001" not in text
    assert mail.check() == ("pass", [])
    mail.text("esclusi (1)", "esclusi (7)")
    assert mail.check()[0] == "fail"
    mail.notes[-1] = {"kind": "excluded", "threads": "T-0001 - T-0002", "text": "altro"}
    mail.draft()                                      # T-0002 ha dei punti: si mostra
    assert "Thread esclusi (1): T-0001 (altro)" in mail.text() and "## T-0002" in mail.text()
    mail.points, mail.notes = [], [NOTES[0], mail.notes[-1]]
    mail.draft()
    assert mail.check() == ("pass", ["NO_THREAD_SHOWN"])


def test_changed_threads_must_be_reviewed(mail):
    use(mail)
    mail.notes.append({"kind": "only", "threads": "T-0002", "text": "fuori dal brief"})
    mail.draft()
    assert mail.check() == ("pass", [])
    mail.rows += [msg(4, 20, "R: Pranzo", "Serve subito", refs=["<3@x>"], subject_normalized="pranzo"),
                  msg(5, 21, "Nuovo")]
    mail.read(thread=False)
    assert "MESSAGES_NOT_THREADED" in mail.check()[1]
    mail.read()
    assert mail.draft() == ("pass", ["THREAD_CHANGED"])
    assert mail.check() == ("fail", ["THREAD_NOT_REVIEWED"]) == mail.check()   # rilanciare non basta
    assert mail.draft(reviewed="T-0001") == ("pass", ["THREAD_CHANGED"])
    assert mail.check()[0] == "fail" and "T-0003" in mail.details[0].message
    assert mail.draft(reviewed="T-0003") == ("pass", []) and mail.check() == ("pass", [])
    with pytest.raises(AvtError):
        mail.draft(reviewed="T-0099")


def test_reviewed_thread_that_changes_again(mail):
    use(mail)
    mail.draft()
    mail.check()
    for n in (4, 5):
        mail.rows.append(msg(n, 16 + n, "R: Offerta", "ancora", refs=["<1@x>"]))
        mail.read()
        mail.draft(reviewed="T-0002" if n == 4 else None)
        assert mail.check()[0] == ("pass" if n == 4 else "fail")


def test_required_warnings(mail):
    use(mail)
    mail.rows[0]["parse_warnings"] = ["encrypted"]
    mail.rows[1]["parse_warnings"] = ["injection_suspect"]
    mail.index = {"unread": [{"file": "x.dat"}, {"file": "box.dat"}], "outside_period": 3,
                  "suspect_separators": [{"file": "Inbox", "count": 2}]}
    mail.read()
    mail.draft()
    text = mail.text()
    for line in ("- File non letto: `x.dat`\n", "- Contenuto cifrato, non letto: MSG-0001\n",
                 "istruzione, trattato come dato: MSG-0002\n", "ancora in archivio: 3\n",
                 "- Separatori dubbi in `Inbox`: 2"):
        assert line in text
    assert mail.check() == ("pass", [])
    mail.text("- File non letto: `x.dat`\n")
    assert mail.check() == ("fail", ["WARNING_NOT_DECLARED"])
    mail.index["unread"] = [{"file": f"{n}.dat"} for n in range(30)]
    mail.draft()
    assert "- 30 file non letti: elenco in archivio.json" in mail.text()


def test_threads_without_points_are_declared(mail):
    use(mail)
    mail.notes.pop()                                  # la sintesi del pranzo
    assert mail.draft() == ("pass", ["THREAD_WITHOUT_POINTS"])
    assert "T-0001" in mail.details[0].message and "T-0002" not in mail.details[0].message
    assert "- Thread senza punti ne sintesi: T-0001\n" in mail.text()
    assert mail.check() == ("pass", ["THREAD_WITHOUT_POINTS"])
    mail.text("- Thread senza punti ne sintesi: T-0001\n")
    assert mail.check()[0] == "fail"
    mail.notes.append({"kind": "excluded", "threads": "T-0001", "text": "personale"})
    assert mail.draft() == ("pass", []) and "senza punti" not in mail.text()


def test_suspect_text_in_excluded_threads_is_declared(mail):
    use(mail)
    mail.rows[2]["parse_warnings"] = ["injection_suspect", "encrypted"]
    mail.read()
    mail.notes.append({"kind": "only", "threads": "T-0002", "text": "fuori dal brief"})
    mail.draft()
    text = mail.text()
    assert "istruzione, trattato come dato: MSG-0003" in text and "cifrato" not in text


def test_long_warnings_name_few_ids(mail):
    use(mail)
    mail.rows += [msg(n, 20, f"Tema {n}", parse_warnings=["encrypted"]) for n in range(4, 41)]
    mail.read()
    mail.draft()
    text = mail.text()
    assert "non letto: MSG-0004, " in text and "MSG-0013 e altri 27 (37 in tutto)\n" in text
    assert "Thread senza punti ne sintesi: T-0003, " in text and "T-0012 e altri 27 (37 in tutto)" in text


def test_interrupted_reading_fails(mail):
    use(mail)
    mail.index = {"complete": False}
    assert mail.draft() == ("pass", ["READ_INCOMPLETE"])
    assert "Lettura della posta interrotta" in mail.text()
    assert mail.check() == ("fail", ["READ_INCOMPLETE"])


def test_uncertain_threads_are_declared(mail, project_root):
    use(mail)
    path = project_root / REL / "thread/T-0002.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data.update(threading_method="subject_heuristic", confidence=0.6)
    path.write_text(json.dumps(data), encoding="utf-8")
    mail.draft()
    assert "- Thread di ricostruzione incerta: T-0002" in mail.text()


def test_missing_themes(mail):
    mail.points, mail.notes = [], []
    mail.draft()
    assert "Temi: (da scrivere)" in mail.text()
    assert mail.check() == ("fail", ["SUMMARY_DATA_MISMATCH", "THREAD_WITHOUT_POINTS"])


def test_overdue_is_a_warning(mail, monkeypatch):
    use(mail)
    mail.draft()
    monkeypatch.setenv("AVT_NOW", "2026-11-02T10:00:00+01:00")
    assert mail.check() == ("pass", ["OVERDUE_OPEN_POINT"])


def test_names_in_any_unicode_form(mail):
    use(mail)
    mail.rows[1]["from"]["name"] = "Nicolo\u0300 B."
    mail.read()
    mail.draft()
    text = mail.text()
    assert "Responsabile: Nicolò B. Scadenza" in text and mail.check()[0] == "pass"
    mail.text("Nicolò", "Nicolo\u0300")
    assert mail.check()[0] == "pass"


def test_attachments_are_listed(mail):
    use(mail)
    mail.rows[1]["attachments"] = [{"name": f"{n}.pdf", "size": 1, "sha256": None} for n in range(60)]
    mail.read()
    mail.draft()
    text = mail.text()
    assert "- 49.pdf [MSG-0002" in text and "- 50.pdf" not in text and "Altri 10 allegati" in text


def test_missing_files(project_root):
    with pytest.raises(AvtError) as err:
        mailsummary.check(project_root, "riepilogo.md")
    assert err.value.code == "INPUT_NOT_FOUND"
    archive(project_root, [msg(1, 1)])
    (project_root / REL / "riepilogo.md").write_text("", encoding="utf-8")
    with pytest.raises(AvtError):
        mailsummary.check(project_root, REL + "riepilogo.md")


def test_scripts(mail, run_script):
    use(mail)
    mail.write()
    script = "skills/mail-analysis/scripts/mail-summary-draft.py"
    code, data = run_script(script, "--input", REL + "messaggi.jsonl")
    assert (code, data["status"], data["points"]) == (0, "pass", 3)
    code, data = run_script("skills/mail-analysis/scripts/mail-summary-check.py", REL + "riepilogo.md")
    assert (code, data["status"], data["points"]) == (0, "pass", 3)
    assert run_script(script, "--input", REL + "messaggi.jsonl", "--reviewed", "T-0099")[0] == 2
