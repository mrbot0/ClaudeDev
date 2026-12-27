"""`avt.redact`: credenziali tolte dai testi degli strumenti, prima di tagliarli."""
import time

import pytest

from avt.redact import redact


@pytest.mark.parametrize("text", [
    "postgres://admin:S3gretissima@db/x", "postgres://admin:S3gret@issima@db/x",
    "https://S3gretissima@db/x", "postgres://admin:S3gretis",
    "Authorization: Bearer S3gretissima.aaaa", "password=S3gretissima", 'PWD: "S3gret issima"',
    "api_key=S3gretissima", "--token S3gretissima", "IDENTIFIED BY 'S3gretissima'",
    "mysql -uroot -pS3gretissima db", "sqlcmd -U sa -P S3gretissima", "password is S3gretissima",
    "jdbc:oracle:thin:scott/S3gretissima@h:1521", "<password>S3gretissima</password>",
    "https://h/x?sig=S3gretissima", "https://h/x?X-Amz-Signature=S3gretissima",
    "aws_secret_access_key S3gretissima", "//h/:_auth=S3gretissima", "_auth = S3gretissima",
    "npm_config__auth=S3gretissima", "NPM_CONFIG__AUTH=S3gretissima", '"_auth": "S3gretissima"',
    "_auth='S3gretissima con spazio'",
])
def test_secrets(text):
    assert "S3gret" not in redact(f"prima {text}\ndopo")
    assert redact(f"prima {text}\ndopo").startswith("prima ") and "dopo" in redact(f"{text}\ndopo")


@pytest.mark.parametrize("text", [
    "La password è S3gretissima!", "la password e' S3gretissima", "la password e’ S3gretissima",
    "la password è: S3gretissima", "La password per il portale nuovo è S3gretissima, a domani",
    "la password del wifi: S3gretissima", "Utente admin / password S3gretissima9",
    "password S3gret!ss", "parola d'ordine: S3gretissima", "la parola d'ordine è S3gretissima",
    'la password è "S3gret lunga"',
])
def test_italian_passwords(text):
    assert "S3gret" not in redact(f"prima {text}\ndopo")
    assert redact(f"prima {text}\ndopo").startswith("prima ") and redact(text + "\ndopo").endswith("dopo")


@pytest.mark.parametrize("value", [
    "Aa1xyzQQ zz9kkWW", "Aa1xyzQQ;zz9kkWW", "Aa1xyzQQ,zz9kkWW", "Aa1xyzQQ.zz9kkWW", "Aa1xyzQQ:zz9kkWW",
    "Aa1xyzQQ=zz9kkWW", "Aa1xyzQQ/zz9kkWW", "Aa1xyzQQ(zz9kkWW", "Aa1xyzQQ!  zz9kkWW",
])
@pytest.mark.parametrize("before", [
    "password ", "la password ", "password = ", "password=", "password: ", "la password è ", "la password è: ",
    "passwd\t", "CREATE USER x IDENTIFIED BY ", "ALTER USER x PASSWORD ", "tool --password ", "--password=",
])
def test_quoted_passwords_are_hidden_whole(before, value):
    for quote in "\"'":
        out = redact(f"{before}{quote}{value}{quote}")
        assert "xyz" not in out and "kkWW" not in out, out


@pytest.mark.parametrize("text", [
    "password Aa1xyzQQ;zz9kkWW", "password Aa1xyzQQ.zz9kkWW", "password Aa1xyzQQ/zz9kkWW",
    "la password è Aa1xyzQQ;zz9kkWW", "la password è Aa1xyzQQ=zz9kkWW", "password zz9!Aa,xyzkkWW",
])
def test_unquoted_token_is_hidden_whole(text):
    assert "kkWW" not in redact(text)
    assert redact(text + ", grazie").endswith("***, grazie")


@pytest.mark.parametrize("text", ["PIN: 4455", "il pin è 4455", "la password è 4455"])
def test_numeric_codes(text):
    assert "4455" not in redact(text)


def test_only_the_value_is_hidden():
    assert redact("Utente admin / password Estate2026!") == "Utente admin / password ***"
    assert redact("La password è Estate2026!, mandami conferma.") == "La password è ***, mandami conferma."


@pytest.mark.parametrize("text", [
    "la password è scaduta", "La password è stata cambiata il 12/10/2026", "password e utente",
    "la password è di 8 caratteri", "password dimenticata, puoi aiutarmi?", "password SHA256 o utf8",
    "cambia la password entro 30 giorni", "la password è obbligatoria dal 2026",
    "username, password e 3 altri campi", "il pin è 13 sulla scheda", "password tests/test_Login22.py",
    "spin: 4455",
])
def test_italian_sentences_are_untouched(text):
    assert redact(text) == text


def test_environment_values(monkeypatch):
    monkeypatch.setenv("ORDINI_DB_PASSWORD", "valore-env-9")
    assert redact("errore valore-env-9 qui") == "errore *** qui"


def test_password_of_a_url_in_the_environment(monkeypatch):
    monkeypatch.setenv("DB_INDIRIZZO", "postgres://u:valore-url-9@db/x")
    assert redact("errore valore-url-9 qui") == "errore *** qui"


def test_npm_auth_in_the_environment(monkeypatch):
    monkeypatch.setenv("NPM_CONFIG__AUTH", "valore-npm-9")
    assert redact("errore valore-npm-9 qui") == "errore *** qui"


def test_other_secret_shapes():
    key = "-----BEGIN RSA PRIVATE KEY-----\nMIIB\nabcd\n-----END RSA PRIVATE KEY-----\ndopo"
    assert "MIIB" not in redact(key) and redact(key).endswith("dopo")
    assert "123456789" not in redact("postgres://u:123456789")
    assert "AKIA" + "Z" * 16 not in redact("chiave AKIA" + "Z" * 16 + " non valida")


@pytest.mark.parametrize("text", [
    "atteso 3, trovato 2 in http://127.0.0.1:8000/ordini?da=2030",
    "pytest -p no:cacheprovider tests/test_a.py", "ssh -p 22 host", "design=1 e segnale: 4",
])
def test_plain_text_is_untouched(text):
    assert redact(text) == text


def test_linear():
    start = time.monotonic()
    for piece in ("://", "password", "password=", 'password="', "password è ", "passwordè", "password a ", "pin è ", "password è " + "a" * 5000, "token ", "'\\", "a:b@", "bearer ", "<password", "mysql -p", "jdbc:oracle:",
                  "-----BEGIN PRIVATE KEY-----", "AKIA"):
        redact(piece * (1_000_000 // len(piece)))
    assert time.monotonic() - start < 15


@pytest.mark.parametrize("text", ['password "Aa1xyzQQzz9', "password 'Aa1xyzQQzz9", 'la password è "Aa1xyzQQzz9'])
def test_unclosed_quote_is_covered(text):
    assert "Aa1xyz" not in redact(text) and "QQzz9" not in redact(text)


@pytest.mark.parametrize("text", [
    "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.S3gretFirma_1", "push ghp_S3gretabcdefghijklmnop0123456789",
    "gho_S3gretabcdefghijklmnop0123456789", "github_pat_11S3gretABCDEFGH_abcdefghijklmnop",
    "key sk_live_S3gretabcdefgh123456", "sk_test_S3gretabcdefgh123456", "sk-proj-S3gretAbCdEfGhIjKlMnOp12",
    "sk-ant-api03-S3gretAbCdEf-GhIjKl_MnOp12", "slack xoxb-1234-S3gret-efgh",
    "Cookie: theme=dark; altro=S3gret", "Set-Cookie: sid=S3gret; Path=/", '"Cookie": "a=S3gret; b=S3gret"',
    'curl -H "Cookie: a=S3gret"', 'Cookie: a="S3gret"; b=S3gret', "GET /x?sessionid=S3gretabc", "JSESSIONID=S3gretABC.nodo1",
    'session_id: "S3gret99"'])
def test_known_token_shapes(text):
    out = redact(f"prima {text}\ndopo")
    assert "S3gret" not in out and out.startswith("prima ") and out.endswith("\ndopo")


@pytest.mark.parametrize("text", [
    "Cookie: usiamo solo quelli tecnici", "cookie: string;", '{"cookie": "accetta"}', "Set-Cookie: assente",
    "task-list-with-a-long-name-2026", "risk-assessment-Template-2026-final", ".sk-folding-cube-with-long-name",
    "sk-chasing-dot-before-animation-12", "sessionId: string", "session_id = request.sessione", "session_id = uuid4hex()",
    "sessionid=12", "il prefisso ghp_ dei token", "eyJ è l'inizio di un JWT", "sk-SK e cs-CZ", "xoxb- senza valore",
    "obsession_identity=caratteri99", "const cookie = parse(x, y=1)"])
def test_prose_and_code_with_similar_words_are_untouched(text):
    assert redact(text) == text


def test_known_token_shapes_are_linear():
    for piece in ("eyJ", "eyJaaaaaaaaa.", "ghp_", "github_pat_", "sk-", "sk-a1", "sk-A", "xoxb-", "Cookie: ", 'Cookie: "', "cookie:a",
                  "sessionid=1", "sessionid=1aaaaaaaa(", "sess", "sessionid=" + "a" * 5000):
        start = time.monotonic()
        redact(piece * (400_000 // len(piece)))
        assert time.monotonic() - start < 3, piece[:20]


KNOWN_VALUES = ("eyJhbGciOiJI.eyJzdWIi", "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0In0.abcDEF123456", "ghp_" + "a1B2" * 9,
                "sk-proj-Ab1" + "cD2e" * 6, "sk_live_" + "a1B2" * 5, "xoxb-1234-" + "a1B2" * 4)


@pytest.mark.parametrize("form", [
    "Authorization: Bearer {}", "Authorization: Basic {}", "password {}", "la password è {}", "password: {}", "password={}",
    "--token {}", "--password={}", "https://u:{}@h/x", "https://h/x?sig={}", '{{"token": "{}"}}', "Cookie: a={}", "sessionid={}",
    "_auth={}", "<password>{}</password>", "aws_secret_access_key {}", "mysql -p{}"])
def test_known_shape_never_leaves_the_tail_of_a_longer_value(form):
    for value in KNOWN_VALUES:
        for joint in "/+=~:":
            out = redact(form.format(value + joint + "CODA99" + joint + "q"))
            assert "CODA99" not in out and value not in out, (form, value, joint, out)


@pytest.mark.parametrize("text", [
    "password dell'utente: S3gret", "password dell'utente: S3gretgatto", "password di accesso: S3gret", "la password per il portale nuovo: S3gret",
    "password degli ospiti: S3gret", "password al primo accesso: 'S3gret'", "parola d'ordine del wifi: S3gret",
    "glpat-S3gretabcdefghijklm", "npm_S3gretabcdefghijklmnopqrstuvwxyz0123", "hf_S3gretabcdefghijklmnopqrstuvwxyzABCD",
    "AIzaS3gretabcdefghijklmnopqrstuvwxyz01234", "SG.S3gretabcdefghijklmno.S3gretabcdefghijklmnopqrstuvwxyz",
    "connect.sid=s%3AS3gretabc.def", "connect.sid=s:S3gretabc.def/x", "eyJhbGciOiJkaXIi..S3gretabcdef.S3gretabc.tag"])
def test_more_forms(text):
    assert "S3gret" not in redact(f"prima {text}\ndopo")


@pytest.mark.parametrize("text", [
    "eyJhbGciOiJIUzI1.txt", "eyJconfigurazione.properties", "session_id = req.session.id2", "npm_config_cache=/x", "hf_hub_download(x)",
    "password, utente e note: vuote", "SG.pagina.successiva", "connect.sid: string"])
def test_more_plain_text(text):
    assert redact(text) == text


def test_more_forms_are_linear():
    for piece in ("password di ", "password di a b c", "password dell'", "SG.a", "SG." + "a" * 20, "connect.sid=", "eyJaaaaaaaaa..", "npm_", "AIza"):
        start = time.monotonic()
        redact(piece * (400_000 // len(piece)))
        assert time.monotonic() - start < 3, piece[:20]


@pytest.mark.parametrize("before", ["password dell'utente", "password di accesso", "la password per il portale nuovo", "password degli ospiti",
                                    "password al primo accesso", "Password del router di casa"])
def test_plain_word_after_a_password_of_something(before):
    assert redact(f"prima {before}: gatto, poi") == f"prima {before}: *** poi"
