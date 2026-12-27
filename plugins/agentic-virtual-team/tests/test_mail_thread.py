"""`mail-thread.py`, `mail-clean.py`, `mail-items.py` (dati di posta inventati)."""
import base64
import json
import random
import time
from html import escape as esc

import pytest

from avt import mailbox, mailthread
from avt.errors import AvtError

ANNA, LUCA, EVA = "anna@example.test", "luca@example.test", "eva@example.test"
S = "skills/mail-analysis/scripts/"


def msg(n, day, subject="Offerta", body="testo", frm=ANNA, to=(LUCA,), refs=(), index=None, **kw):
    out = {"id": f"MSG-{n:04d}", "source_file": f"{n}.eml", "source_format": "eml",
           "message_id": f"<{n}@x>", "in_reply_to": refs[-1] if refs else None,
           "references": list(refs), "conversation_index": index,
           "date": f"2026-09-{day:02d}T10:00:00+02:00",
           "from": {"name": frm.split("@")[0].title(), "address": frm},
           "to": [{"name": "", "address": a} for a in to], "cc": [], "subject": subject,
           "subject_normalized": "offerta" if "fferta" in subject else subject.lower(),
           "body_new": body, "body_quoted_removed": False, "signature_removed": False,
           "attachments": [], "language": "it", "parse_warnings": [], "forwarded_in": None}
    out.update(kw)
    return out


def archive(root, rows):
    folder = root / ".team-memory/mail/posta"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "messaggi.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return ".team-memory/mail/posta/messaggi.jsonl"


def threads(root, rows, **kw):
    arg = archive(root, rows)
    status, extra, details = mailthread.build(root, arg, **kw)
    folder = root / ".team-memory/mail/posta/thread"
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(folder.glob("T-*.json"))], \
        status, details


def test_headers_with_branches(project_root):
    rows = [msg(1, 1), msg(2, 2, "R: Offerta", refs=["<1@x>"], frm=LUCA, to=[ANNA]),
            msg(3, 3, "R: Offerta", refs=["<1@x>"], frm=EVA),
            msg(4, 4, "R: Offerta", refs=["<1@x>", "<2@x>"]), msg(5, 5, "Altro tema")]
    out, status, details = threads(project_root, rows)
    assert status == "pass" and details == []
    t = out[0]
    assert t["messages"] == ["MSG-0001", "MSG-0002", "MSG-0003", "MSG-0004"]
    assert (t["threading_method"], t["confidence"], t["subject"]) == ("headers", 1.0, "offerta")
    assert t["participants"] == [ANNA, EVA, LUCA]
    assert t["first"] == "2026-09-01T10:00:00+02:00" and t["last"] == "2026-09-04T10:00:00+02:00"
    assert t["parents"] == {"MSG-0002": "MSG-0001", "MSG-0003": "MSG-0001", "MSG-0004": "MSG-0002"}
    assert t["branches"] == [
        {"id": "B1", "from": None, "messages": ["MSG-0001", "MSG-0002", "MSG-0004"]},
        {"id": "B2", "from": "MSG-0001", "messages": ["MSG-0003"]}]
    assert out[1]["messages"] == ["MSG-0005"]


def test_missing_original_still_joins(project_root):
    rows = [msg(2, 2, refs=["<perso@x>"]), msg(3, 3, refs=["<perso@x>"])]
    out, _, _ = threads(project_root, rows)
    assert len(out) == 1 and out[0]["missing_references"] == 1
    assert out[0]["threading_method"] == "headers"


def test_order_follows_references_not_dates(project_root):
    rows = [msg(1, 9), msg(2, 1, refs=["<1@x>"])]
    out, _, _ = threads(project_root, rows)
    assert out[0]["messages"] == ["MSG-0001", "MSG-0002"]
    assert out[0]["first"].startswith("2026-09-01")


def test_reference_cycle(project_root):
    rows = [msg(1, 1, refs=["<2@x>"]), msg(2, 2, refs=["<1@x>"]), msg(3, 3, refs=["<3@x>"])]
    out, status, details = threads(project_root, rows)
    assert sorted(out[0]["messages"]) == ["MSG-0001", "MSG-0002"] and len(out) == 2
    assert status == "pass" and [d.code for d in details] == ["REFERENCE_CYCLE"]


def test_conversation_index(project_root):
    guid = bytes(range(16))
    one = base64.b64encode(b"\x01" * 6 + guid).decode()
    two = base64.b64encode(b"\x01" * 6 + guid + b"\x02" * 5).decode()
    rows = [msg(1, 1, index=one), msg(2, 2, "Tutt'altro", index=two), msg(3, 3, "X", index="@@")]
    out, _, _ = threads(project_root, rows)
    assert out[0]["messages"] == ["MSG-0001", "MSG-0002"]
    assert out[0]["threading_method"] == "conversation_index" and len(out) == 2


def test_heuristic(project_root):
    rows = [msg(1, 1), msg(2, 2, "R: Offerta", frm=LUCA, to=[ANNA]),
            msg(3, 3, "Offerta"),                                    # senza prefisso: tema nuovo
            msg(4, 4, "R: Offerta", frm="x@y.test", to=["z@y.test"]),  # altre persone
            msg(5, 28, "R: Offerta", frm=LUCA, to=[ANNA])]            # fuori finestra
    out, status, details = threads(project_root, rows, window_hours=48)
    assert [t["messages"] for t in out] == [["MSG-0001", "MSG-0002"], ["MSG-0003"], ["MSG-0004"],
                                            ["MSG-0005"]]
    assert out[0]["threading_method"] == "subject_heuristic" and out[0]["confidence"] < 1
    assert status == "pass" and [d.code for d in details] == ["HEURISTIC_THREADS"]
    assert "1" in details[0].message


def test_thread_ids_are_stable(project_root):
    rows = [msg(2, 5), msg(3, 6, "Altro")]
    before, _, _ = threads(project_root, rows)
    after, _, _ = threads(project_root, [msg(1, 1, "Nuovissimo")] + rows)
    ids = {t["messages"][0]: t["id"] for t in after}
    assert ids == {"MSG-0002": before[0]["id"], "MSG-0003": before[1]["id"], "MSG-0001": "T-0003"}


def test_many_messages_are_linear(project_root):
    rows = [msg(n, 1 + n % 28, "R: Offerta", refs=[f"<{n - 1}@x>"] if n % 2 else [])
            for n in range(1, 20001)]
    start = time.perf_counter()
    threads(project_root, rows)
    assert time.perf_counter() - start < 20


FIRST = "Quanto costa il servizio al mese?\nQuando parte?\n\nGrazie"


def cleaned(root, body, subject="R: Offerta", first=FIRST):
    """Seconda riga di un thread di due messaggi: Anna chiede, Luca risponde con `body`."""
    arg = archive(root, [msg(1, 1, body=first), msg(2, 2, subject, body, frm=LUCA, to=[ANNA],
                                                    refs=["<1@x>"])])
    mailthread.build(root, arg)
    status, extra, details = mailthread.clean(root, arg)
    assert status == "pass"
    row = json.loads((root / arg).read_text(encoding="utf-8").split("\n")[1])
    text = (root / ".team-memory/mail/posta/testo/T-0001.md").read_text(encoding="utf-8")
    return row, text.split("## MSG-0002")[1], details


HEAD = "Da: Anna <anna@example.test>\nInviato: lunedi 1 settembre 2026 10:00\nA: Luca\nOggetto: Offerta\n\n"


@pytest.mark.parametrize("body,new", [
    ("Va bene.\n\nIl giorno 01/09/2026 10:00 Anna <anna@example.test> ha scritto:\n> Quando parte?",
     "Va bene."),
    ("Ok\n\nOn Tue, 1 Sep 2026 at 10:00 AM,\nAnna <anna@example.test> wrote:\n" + FIRST, "Ok"),
    ("Sotto\n\n" + HEAD + FIRST, "Sotto"),
    ("Sotto\n\n-----Messaggio originale-----\n" + HEAD + FIRST, "Sotto"),
    ("> Quanto costa il servizio al mese?\n1200 euro\n> Quando parte?\nA ottobre",
     "[citazione]\n1200 euro\n[citazione]\nA ottobre"),
    # risposte in linea dentro l'originale: restano, le domande no
    ("Rispondo sotto\n\n" + HEAD + "Quanto costa il servizio al mese?\n[Luca] 1.200 euro\nQuando parte?\nSi\n\nGrazie",
     "Rispondo sotto\n\n[citazione]\n[Luca] 1.200 euro\n[citazione]\nSi"),
])
def test_quotes_found_in_the_thread_are_removed(project_root, body, new):
    row, text, details = cleaned(project_root, body)
    assert row["body_new"] == new and row["body_original"] == body
    assert row["body_quoted_removed"] and row["body_unmatched"] == ""
    assert "Testo tolto" not in text and details == []


KEPT = [
    "Ecco il viaggio.\nDa: Roma\nA: Milano\nData: 14/10/2026\n\nConfermo il budget di 1.200 euro.",
    "Ciao,\nil cliente (mario@y.test) il 12/09 ha scritto:\nvogliamo tre licenze.\n\nIo confermo.",
    "Il cliente alle 10:30 ha scritto:\nvuole 3 licenze.\nProcedo oggi.",
    "Ciao.\nInviato da Luca il contratto firmato: confermiamo.\nSent from the warehouse: 12 boxes.",
    "Riepilogo:\n--\nOpzione A: 100 euro\n--\nScelgo la B, procedi.",
    "Riepilogo:\n-- \nOpzione A: 100 euro\n-- \n" + "\n".join(f"riga {n}" for n in range(20)),
    "Da: domani si cambia\nciao", "Confermo\n\nAnna R.\nTel 000",
]


@pytest.mark.parametrize("body", KEPT)
def test_new_text_is_never_removed(project_root, body):
    row, _, details = cleaned(project_root, body)
    assert row["body_new"].replace("[probabile citazione]\n", "") == body and not row["body_removed"]
    assert details == []


@pytest.mark.parametrize("body,mark", [
    ("Confermo.\nProcedete con l'ordine.\nQuesto messaggio contiene informazioni riservate ed e' "
     "diretto ai soli destinatari indicati, cancellarlo se ricevuto per errore.\nAnnullate il vecchio.",
     "[probabile avviso legale]"),
    ("Confermo\n\nInviato da iPhone", "[probabile firma]"),
    ("Sotto\n\n" + HEAD.replace("Anna <anna@", "Eva <eva@") + "Serve il contratto entro venerdi",
     "[probabile citazione]"),
])
def test_doubtful_text_is_only_marked(project_root, body, mark):
    row = cleaned(project_root, body)[0]
    assert mark in row["body_new"] and row["body_removed"] == ""
    assert row["body_new"].replace(mark + "\n", "") == body


@pytest.mark.parametrize("body,new,lost", [
    ("Prezzo:\n> 500 euro va bene, sotto no.\nProcedi", "Prezzo:\n[citazione]\nProcedi", "500 euro"),
    ("Confermo\n\n-- \nAnna R.\nchiamami entro le 12", "Confermo", "chiamami entro le 12"),
    ("Confermo\n\n-- \nLuca\n\n> Quando parte?", "Confermo", "Luca"),
])
def test_removed_text_not_found_elsewhere_is_shown(project_root, body, new, lost):
    row, text, details = cleaned(project_root, body)
    assert row["body_new"] == new and lost in row["body_unmatched"]
    assert lost in text and [d.code for d in details] == ["REMOVED_TEXT_UNMATCHED"]
    assert "1 " in details[0].message and "Quando parte" not in row["body_unmatched"]


ATT = "Il giorno 1 set 2026 alle 10:00 Anna <anna@example.test> ha scritto:"


@pytest.mark.parametrize("body,safe", [
    ("Ciao,\nIl prezzo e' 900 euro, procedete.\n" + ATT + "\n> Quando parte?", "Il prezzo e' 900 euro"),
    ("Annullato.\nOn hold fino al 30/10.\n" + ATT + "\n> Quando parte?", "On hold fino al 30/10."),
    ("> Il prezzo e' 900 euro\n> " + ATT + "\n> Quando parte?", "Il prezzo e' 900 euro"),
    ("Il prezzo e' 900 euro\nAnna <anna@example.test> 1/9/2026 ha scritto:\n> Quando parte?", "900 euro"),
    ("Il 1 set 2026 alle 10:00 annullo 40 pezzi, Anna ha scritto:\n> Quando parte?", "annullo 40 pezzi"),
    ("Ok.\nDa: Anna\nA: Milano, consegna di 40 pezzi\nData: 01/09/2026\nQuanto costa il servizio al mese?",
     "consegna di 40 pezzi"),
    ("Ok.\nDa: Anna\nA: Luca\nData: 14/10/2026\nQuanto costa il servizio al mese?", "14/10/2026"),
    (ATT + "\n\nQuanto costa il serv.\n\nConfermo", "Confermo"),
])
def test_text_next_to_a_quote_header_is_never_lost(project_root, body, safe):
    first = "Confermo\n" + FIRST if body.endswith("Confermo") else FIRST
    row, text, _ = cleaned(project_root, body, first=first)
    assert safe in text and safe in row["body_new"] + row["body_unmatched"]
    if not body.startswith(">"):
        assert safe in row["body_new"]


CHOICE = "Scegli:\nOpzione A: 100 euro al mese\nOpzione B: 200 euro al mese"


@pytest.mark.parametrize("body,new", [
    (ATT + "\n" + "\n".join("> " + x for x in CHOICE.split("\n")) + "\n\nOpzione B: 200 euro al mese", True),
    ("-----Messaggio originale-----\n" + HEAD + "> Scegli:\n\nOpzione B: 200 euro al mese", True),
    (HEAD + CHOICE + "\n\nOpzione B: 200 euro al mese", False),
])
def test_answer_that_copies_an_earlier_line(project_root, body, new):
    row, text, details = cleaned(project_root, body, first=CHOICE)
    assert "Opzione B: 200 euro al mese" in text
    assert row["body_new" if new else "body_unmatched"].endswith("Opzione B: 200 euro al mese")
    assert row["body_unmatched"] == "" or details[0].code == "REMOVED_TEXT_UNMATCHED"


def test_line_repeated_in_the_original_is_a_quote(project_root):
    first = CHOICE + "\nOpzione B: 200 euro al mese"
    assert cleaned(project_root, "Ok\n\n" + HEAD + first, first=first)[0]["body_unmatched"] == ""


def test_own_signature_above_a_quoted_one_is_not_reported(project_root):
    sign = "\n\n-- \nLuca Bianchi\nResponsabile commerciale"
    row = cleaned(project_root, "Ok" + sign + "\n\n" + HEAD + FIRST + sign, first=FIRST + sign)[0]
    assert (row["body_new"], row["body_unmatched"]) == ("Ok", "")


def test_nothing_is_lost_in_random_messages(project_root):
    """Molti messaggi composti a caso: ogni frase scritta dal mittente sta nel testo nuovo o in
    quello segnalato, e cosi ogni riga che manca, salvo le intestazioni riconosciute."""
    rnd = random.Random(7)
    heads = [ATT, "Il 01/09/2026 10:00, Anna ha scritto:", "On Tue, Sep 1, 2026 at 10:00 AM Anna wrote:",
             "Il giorno 1 set 2026 alle 10:00\nAnna <anna@example.test> ha scritto:",
             "-----Messaggio originale-----", HEAD.strip()]
    known = {line for h in heads for line in h.split("\n")} | {"-- "}
    openings = ["Il prezzo e'", "On hold", "Da:", "A:", "Confermo", "le consegne", "Anna ha scritto", "Data:",
                "Ok", "Oggetto:", "Inviato da iPhone", "--", "Il giorno 1 set 2026"]
    rows, own = [msg(1, 1, body=FIRST)], {}
    folder = project_root / "posta"
    folder.mkdir()
    (folder / "0.eml").write_bytes(("From: Anna <anna@example.test>\r\nTo: luca@example.test\r\nSubject: "
        "Offerta\r\nMessage-ID: <0@x>\r\nDate: Tue, 01 Sep 2026 10:00:00 +0200\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n\r\n" + FIRST).encode())
    for n in range(1, 601):
        html, parts, mine = rnd.random() < 0.5, [], []
        for k in range(rnd.randint(1, 7)):
            kind = rnd.choice(["own", "own", "own", "head", "quote", "sign", "blank", "plainquote"])
            if kind == "own":
                mine.append(f"frase{n}x{k}")
                parts.append(f"{rnd.choice(openings)} {mine[-1]} {rnd.choice(['', '900 euro', 'ha scritto:'])}".strip())
            elif kind == "head":
                parts.append(rnd.choice(heads))
            elif kind == "sign":
                parts.append("-- ")
            elif kind == "blank":
                parts.append("")
            else:
                quote = rnd.sample([x for x in FIRST.split("\n") if x], 2)
                if rnd.random() < 0.3:
                    mine.append(f"frase{n}x{k}")
                    quote.append(mine[-1])
                parts.append("\n".join(("> " if kind == "quote" else "") + x for x in quote))
        if html:
            body = ""
            for part in parts:
                quoted = part.startswith("> ")
                lines = [esc(x.removeprefix("> ") if quoted else x) for x in part.split("\n")]
                inner = rnd.choice(["<br>".join(lines), "".join(f"<div>{x}</div>" for x in lines)])
                body += f"<blockquote type='cite'>{inner}</blockquote>" if quoted else f"<div>{inner}</div>"
        else:
            body = "\r\n".join(parts).replace("\n", "\r\n").replace("\r\r", "\r")
        own[f"<{n}@x>"] = mine
        (folder / f"{n:03d}.eml").write_bytes((
            f"From: Luca <luca@example.test>\r\nTo: Anna <anna@example.test>\r\nSubject: R: Offerta\r\n"
            f"Message-ID: <{n}@x>\r\nIn-Reply-To: <0@x>\r\nDate: Wed, 02 Sep 2026 10:00:00 +0200\r\n"
            f"Content-Type: text/{'html' if html else 'plain'}; charset=utf-8\r\n\r\n{body}").encode())
    mailbox.ingest(project_root, "posta")
    arg = ".team-memory/mail/posta/messaggi.jsonl"
    mailthread.build(project_root, arg)
    mailthread.clean(project_root, arg)
    rows = {r["message_id"]: r for r in map(json.loads, (project_root / arg).read_text("utf-8").splitlines())}
    before = {" ".join(x.split()).casefold() for r in rows.values()
              for x in r.get("body_original", r["body_new"]).replace(">", " ").split("\n")}
    taken = 0
    for mid, tokens in own.items():
        row = rows[mid]
        shown = row["body_new"] + "\n" + row["body_unmatched"]
        for token in tokens:
            assert token in shown, (row.get("body_original"), row["body_new"], token)
        lines = shown.split("\n")
        for line in row.get("body_original", row["body_new"]).split("\n"):
            if line.strip(" >") and line not in lines:
                taken += 1
                plain = line.lstrip("> ")
                assert plain in known or " ".join(plain.split()).casefold() in before - {
                    " ".join(x.lstrip("> ").split()).casefold() for x in [line] if "frase" in x}, line
    assert taken > 300      # la pulizia toglie davvero le citazioni


def test_answer_quoted_later_stays_in_the_first_message(project_root):
    rows = [msg(1, 1, body=FIRST),
            msg(2, 2, "R: Offerta", "Confermo l'ordine di cinquecento pezzi", frm=LUCA, refs=["<1@x>"]),
            msg(3, 3, "R: Offerta", "Grazie\n\nIl 02/09/2026 Luca <luca@example.test> ha scritto:\n"
                "Confermo l'ordine di cinquecento pezzi", refs=["<1@x>", "<2@x>"])]
    arg = archive(project_root, rows)
    mailthread.build(project_root, arg)
    mailthread.clean(project_root, arg)
    out = [json.loads(x)["body_new"] for x in (project_root / arg).read_text("utf-8").split("\n") if x]
    assert out == [FIRST, "Confermo l'ordine di cinquecento pezzi", "Grazie"]


def test_clean_again_after_a_new_reading(project_root):
    """Pulire prima dei thread, o prima che arrivi l'originale, non e definitivo."""
    body = "Sotto\n\n" + HEAD + FIRST
    second = msg(2, 2, "R: Offerta", body, frm=LUCA, refs=["<1@x>"])
    arg = archive(project_root, [second])
    _, extra, details = mailthread.clean(project_root, arg)
    assert [d.code for d in details] == ["MESSAGES_NOT_THREADED"]
    row = json.loads((project_root / arg).read_text("utf-8"))
    archive(project_root, [row, msg(1, 1, body=FIRST)])
    mailthread.build(project_root, arg)
    mailthread.clean(project_root, arg)
    before = (project_root / arg).read_bytes()
    assert json.loads(before.split(b"\n")[0])["body_new"] == "Sotto"
    assert mailthread.clean(project_root, arg)[1]["cleaned"] == 0
    assert (project_root / arg).read_bytes() == before


def test_reused_message_id_follows_the_subject(project_root):
    rows = [msg(1, 1, "Alfa"), msg(2, 2, "Beta", message_id="<1@x>"),
            msg(3, 3, "R: Beta", refs=["<1@x>"], subject_normalized="beta")]
    out, _, details = threads(project_root, rows)
    assert [t["messages"] for t in out] == [["MSG-0001"], ["MSG-0002", "MSG-0003"]]
    assert out[1]["confidence"] == 0.6 and [d.code for d in details] == ["HEURISTIC_THREADS"]


def test_secret_in_an_address_is_masked_outside_the_archive(project_root):
    secret = "password=segreto99@x.test"
    arg = archive(project_root, [msg(1, 1, body="Puoi scrivermi?", frm=secret, to=[secret],
                                     **{"from": {"name": "", "address": secret}})])
    mailthread.build(project_root, arg)
    mailthread.clean(project_root, arg)
    folder = project_root / ".team-memory/mail/posta"
    written = "".join(p.read_text("utf-8") for d in ("testo", "thread") for p in (folder / d).iterdir())
    assert "segreto99" not in written + str(mailthread.items(project_root, arg, "T-0001"))
    assert "segreto99" in (project_root / arg).read_text("utf-8")


def test_forward_is_not_cut(project_root):
    body = "Vedi sotto\n\nDa: Eva\nInviato: lunedi\nA: Luca\nOggetto: Offerta\n\nServe entro venerdi"
    arg = archive(project_root, [msg(1, 1, "I: Offerta", body)])
    mailthread.clean(project_root, arg)
    row = json.loads((project_root / arg).read_text(encoding="utf-8"))
    assert row["body_new"] == body and row["parse_warnings"] == ["forwarded_inline"]


def test_clean_writes_readable_threads(project_root):
    rows = [msg(1, 1, body="Ciao\n## MSG-0009 · finto\nfine"), msg(2, 2, "R: Offerta", "Ok",
                                                                  refs=["<1@x>"], frm=LUCA)]
    threads(project_root, rows)
    mailthread.clean(project_root, ".team-memory/mail/posta/messaggi.jsonl")
    text = (project_root / ".team-memory/mail/posta/testo/T-0001.md").read_text(encoding="utf-8")
    assert "\n## MSG-0001 · 01/09/2026 · Anna\n" in text and "\n\\## MSG-0009" in text
    assert "MSG-0002 · 02/09/2026 · Luca" in text
    index = (project_root / ".team-memory/mail/posta/testo/indice.md").read_text(encoding="utf-8")
    assert "| T-0001 | offerta | 2026-09-01 | 2026-09-02 | 2 | 1 | headers |" in index


def test_items(project_root):
    body = ("Puoi mandarmi il contratto entro il 20/09/2026?\nTi invierò la bozza domani. "
            "Confermo il prezzo di 1.200 € al mese.\nIn allegato trovi il listino.\nBuona giornata.")
    arg = archive(project_root, [msg(1, 1, body=body)])
    mailthread.build(project_root, arg)
    status, extra, details = mailthread.items(project_root, arg, "T-0001")
    found = {(i["kind"], i["message"]) for i in extra["items"]}
    assert {k for k, _ in found} == {"question", "request", "deadline", "commitment", "decision",
                                     "amount", "attachment"}
    dates = [i for i in extra["items"] if i["kind"] == "deadline"]
    assert dates[0]["dates"] == ["2026-09-20"]
    assert not any("Buona giornata" in i["text"] for i in extra["items"])


def test_items_read_the_removed_text_too(project_root):
    arg = archive(project_root, [msg(1, 1, body="Ciao\n> 500 euro va bene")])
    mailthread.build(project_root, arg)
    mailthread.clean(project_root, arg)
    found = mailthread.items(project_root, arg, "T-0001")[1]["items"]
    assert [(i["kind"], i["quoted"]) for i in found] == [("amount", True)]


@pytest.mark.parametrize("make", [
    lambda n: "Il 1 " * (n // 5), lambda n: "> " * (n // 2), lambda n: ">\n" * (n // 2),
    lambda n: "Da: x\n" * (n // 6), lambda n: "1" * n, lambda n: "1.1/" * (n // 4),
    lambda n: "invi" * (n // 4), lambda n: "questo messaggio riservato " * (n // 27),
    lambda n: "On 1 10:20\n" * (n // 11), lambda n: "-- \n" * (n // 4),
    lambda n: ">\n\n" * (n // 3), lambda n: "-----Messaggio originale-----\nx\n" * (n // 33)])
def test_hostile_text_is_linear(project_root, make):
    arg = archive(project_root, [msg(1, 1, body=make(200_000))])
    start = time.perf_counter()
    mailthread.build(project_root, arg)
    mailthread.clean(project_root, arg)
    mailthread.items(project_root, arg, "T-0001")
    assert time.perf_counter() - start < 5


def test_bad_inputs(project_root, tmp_path):
    for arg, code in (("manca.jsonl", "INPUT_NOT_FOUND"), (str(tmp_path / "x"), "INPUT_OUTSIDE_ROOT")):
        with pytest.raises(AvtError) as err:
            mailthread.build(project_root, arg)
        assert err.value.code == code
    for text in ("{rotto\n", "[]\n", '{"id": "MSG-0001"}\n', '{"id": 3}\n'):
        (project_root / "m.jsonl").write_text(text, encoding="utf-8")
        with pytest.raises(AvtError) as err:
            mailthread.build(project_root, "m.jsonl")
        assert (err.value.code, err.value.status) == ("INPUT_INVALID", "fail")
    (project_root / "m.jsonl").write_text("", encoding="utf-8")
    assert mailthread.build(project_root, "m.jsonl")[0] == "not_run"
    arg = archive(project_root, [msg(1, 1)])
    for bad in ("T-9999", "../x", "MSG-0001"):
        with pytest.raises(AvtError):
            mailthread.items(project_root, arg, bad)


def test_scripts(project_root, run_script):
    arg = archive(project_root, [msg(1, 1, body="Puoi confermare?")])
    code, data = run_script(S + "mail-thread.py", "--input", arg)
    assert (code, data["threads"]) == (0, 1)
    assert run_script(S + "mail-clean.py", "--input", arg)[0] == 0
    code, data = run_script(S + "mail-items.py", "--input", arg, "--thread", "T-0001")
    assert code == 0 and data["items"][0]["message"] == "MSG-0001"
    assert run_script(S + "mail-thread.py", "--input", arg, "--window-hours", "0")[0] == 2
