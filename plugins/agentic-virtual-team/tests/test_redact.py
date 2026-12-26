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
    for piece in ("://", "password", "password=", 'password="', "token ", "'\\", "a:b@", "bearer ", "<password", "mysql -p", "jdbc:oracle:",
                  "-----BEGIN PRIVATE KEY-----", "AKIA"):
        redact(piece * (1_000_000 // len(piece)))
    assert time.monotonic() - start < 15
