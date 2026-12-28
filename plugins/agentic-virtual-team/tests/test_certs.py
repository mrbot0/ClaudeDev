"""`cert-check.py`: scadenza, nomi e catena. I certificati si costruiscono qui, in DER e senza chiavi: lo script
non verifica le firme di un file, e lo dice."""
import base64
import ipaddress
import json
import shutil
import socket
import ssl
import subprocess
import threading

import pytest

from avt import certs
from avt.errors import AvtError

SCRIPT = "skills/on-prem-infrastructure/scripts/cert-check.py"
HOST = "app.example.test"
# AVT_NOW dei test: 2026-10-17T10:00:00+02:00, cioè 08:00:00Z


def _tlv(tag, *parts):
    body = b"".join(parts)
    size = len(body)
    length = bytes([size]) if size < 128 else (lambda raw: bytes([128 | len(raw)]) + raw)(
        size.to_bytes((size.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + length + body


def _name(text):
    cn = _tlv(0x30, _tlv(6, bytes([0x55, 4, 3])), _tlv(12, text.encode()))
    return _tlv(0x30, _tlv(0x31, cn))


def _time(text):
    return _tlv(23 if len(text) == 13 else 24, text.encode())


def _extension(number, value, critical=False):
    return _tlv(0x30, _tlv(6, bytes([0x55, 29, number])), _tlv(1, b"\xff") if critical else b"", _tlv(4, value))


def _oid(dotted):
    """L'algoritmo o l'uso, da `1.2.840...` al DER."""
    first, second, *rest = map(int, dotted.split("."))
    out = bytes([first * 40 + second])
    for number in rest:
        part = [number & 127]
        while number := number >> 7:
            part.insert(0, number & 127 | 128)
        out += bytes(part)
    return _tlv(6, out)


SHA256, SHA1 = "1.2.840.10045.4.3.2", "1.2.840.113549.1.1.5"
EC = _tlv(0x30, _tlv(0x30, _oid("1.2.840.10045.2.1"), _oid("1.2.840.10045.3.1.7")), _tlv(3, b"\x00\x04punto"))
SERVER_AUTH, CLIENT_AUTH, ANY = "1.3.6.1.5.5.7.3.1", "1.3.6.1.5.5.7.3.2", "2.5.29.37.0"


def rsa(bits):
    number = (1 << bits - 1 | 1).to_bytes(bits // 8 + 1, "big")
    return _tlv(0x30, _tlv(0x30, _oid("1.2.840.113549.1.1.1"), _tlv(5)),
                _tlv(3, b"\x00", _tlv(0x30, _tlv(2, number), _tlv(2, b"\x01\x00\x01"))))


def cert(subject=HOST, issuer="CA intermedia", start="260901000000Z", end="261130000000Z", names=(HOST,), ips=(),
         ca=False, key=b"foglia", signer=b"intermedia", usage=(), public=EC, hashed=SHA256):
    algorithm = _tlv(0x30, _oid(hashed))
    extensions = [_extension(37, _tlv(0x30, *map(_oid, usage)))] if usage else []
    if names or ips:
        general = [_tlv(0x82, n.encode()) for n in names] + [_tlv(0x87, ipaddress.ip_address(i).packed) for i in ips]
        extensions.append(_extension(17, _tlv(0x30, *general)))
    if ca:
        extensions.append(_extension(19, _tlv(0x30, _tlv(1, b"\xff")), critical=True))
    extensions += [_extension(14, _tlv(4, key)), _extension(35, _tlv(0x30, _tlv(0x80, signer)))]
    tbs = _tlv(0x30, _tlv(0xA0, _tlv(2, b"\x02")), _tlv(2, b"\x01"), algorithm, _name(issuer),
               _tlv(0x30, _time(start), _time(end)), _name(subject),
               public, _tlv(0xA3, _tlv(0x30, *extensions)))
    return _tlv(0x30, tbs, algorithm, _tlv(3, b"\x00firma"))


INTERMEDIATE = cert("CA intermedia", "CA radice", "240101000000Z", "340101000000Z", (), ca=True, key=b"intermedia",
                    signer=b"radice")
ROOT = cert("CA radice", "CA radice", "200101000000Z", "400101000000Z", (), ca=True, key=b"radice", signer=b"radice")


def pem(*ders, label="CERTIFICATE"):
    return "".join(f"-----BEGIN {label}-----\n{base64.encodebytes(d).decode()}-----END {label}-----\n" for d in ders)


@pytest.fixture
def files(project_root, monkeypatch):
    monkeypatch.setattr(certs, "_system_roots", lambda: [])

    def write(content, name="server.pem"):
        (project_root / name).write_bytes(content if isinstance(content, bytes) else content.encode())
        return name
    write(pem(ROOT), "ca.pem")
    return write


def _check(root, arg, names=(HOST,), ca="ca.pem", days=None):
    return certs.check_file(root, arg, list(names), ca, days)


def _codes(result):
    return [d.code for d in result[2]]


def test_good_chain_passes_and_says_what_it_did_not_verify(project_root, files):
    status, extra, details = _check(project_root, files(pem(cert(), INTERMEDIATE)))
    assert (status, details) == ("pass", [])
    assert extra["signatures_verified"] is False
    assert extra["checked_at"] == "2026-10-17T08:00:00+00:00"
    assert extra["certificates"][0] == {
        "role": "server", "not_before": "2026-09-01T00:00:00+00:00", "not_after": "2026-11-30T00:00:00+00:00",
        "days_left": 43, "public_key": "EC", "signature": "SHA-256", "names": [HOST]}


@pytest.mark.parametrize("end, code", [
    ("261017080001Z", "CERT_EXPIRING"), ("261017075959Z", "CERT_EXPIRED"), ("261017080000Z", "CERT_EXPIRING"),
    ("20261017075959Z", "CERT_EXPIRED"), ("20511017000000Z", None), ("99991231235959Z", None)])
def test_expiry_is_compared_in_utc(project_root, files, end, code):
    """Alle 10:00 di Roma sono le 08:00Z: due ore di differenza decidono."""
    result = _check(project_root, files(pem(cert(end=end), INTERMEDIATE)))
    assert _codes(result) == ([code] if code else [])


def test_utctime_century(project_root, files):
    """RFC 5280: 50-99 è il 1900, 00-49 il 2000."""
    assert _codes(_check(project_root, files(pem(cert(start="500101000000Z"), INTERMEDIATE)))) == []
    assert "CERT_EXPIRED" in _codes(_check(project_root, files(pem(cert(start="500101000000Z", end="991231000000Z"),
                                                                    INTERMEDIATE))))


def test_not_yet_valid(project_root, files):
    result = _check(project_root, files(pem(cert(start="261017080001Z"), INTERMEDIATE)))
    assert result[0] == "fail" and _codes(result) == ["CERT_NOT_YET_VALID"]


def test_threshold_follows_the_lifetime(project_root, files):
    """90 giorni di durata: avviso sotto i 22; un certificato di 6 giorni non è sempre in allarme."""
    def codes(start, end, days=None):
        return _codes(_check(project_root, files(pem(cert(start=start, end=end), INTERMEDIATE)), days=days))
    assert codes("260810000000Z", "261108000000Z") == ["CERT_EXPIRING"]
    assert codes("260812000000Z", "261110000000Z") == []
    assert codes("261015000000Z", "261021000000Z") == []
    assert codes("260812000000Z", "261110000000Z", days=30) == ["CERT_EXPIRING"]


@pytest.mark.parametrize("names, asked, ok", [
    (["*.example.test"], HOST, True), (["*.example.test"], "a.b.example.test", False),
    (["*.example.test"], "example.test", False), (["*.test"], "example.test", False), (["*"], "localhost", False),
    (["a*.example.test"], HOST, False), (["*.*.test"], HOST, False), ([HOST.upper()], HOST, True),
    ([HOST], HOST.upper() + ".", True), (["altro.example.test", HOST], HOST, True), (["example.test"], HOST, False)])
def test_names(project_root, files, names, asked, ok):
    result = _check(project_root, files(pem(cert(names=names), INTERMEDIATE)), [asked])
    assert _codes(result) == ([] if ok else ["CERT_NAME_MISMATCH"])


def test_every_asked_name_must_be_there(project_root, files):
    result = _check(project_root, files(pem(cert(names=[HOST]), INTERMEDIATE)), [HOST, "www.example.test"])
    assert _codes(result) == ["CERT_NAME_MISMATCH"] and "www.example.test" in result[2][0].message


def test_common_name_does_not_count(project_root, files):
    result = _check(project_root, files(pem(cert(names=()), INTERMEDIATE)))
    assert _codes(result) == ["CERT_NAME_MISMATCH"]


def test_ip_address(project_root, files):
    arg = files(pem(cert(names=["10.0.0.6"], ips=["10.0.0.5", "fd00::1"]), INTERMEDIATE))
    assert _codes(_check(project_root, arg, ["10.0.0.5", "FD00:0::1"])) == []
    assert _codes(_check(project_root, arg, ["10.0.0.6"])) == ["CERT_NAME_MISMATCH"]


def test_missing_intermediate(project_root, files):
    result = _check(project_root, files(pem(cert())))
    assert result[0] == "fail" and _codes(result) == ["CERT_CHAIN_INVALID"] and "intermedi" in result[2][0].message


@pytest.mark.parametrize("usage, severity", [
    ((), None), ((SERVER_AUTH,), None), ((CLIENT_AUTH, SERVER_AUTH), None), ((CLIENT_AUTH,), "error"),
    (("1.3.6.1.5.5.7.3.4",), "error"), ((ANY,), "error")])
def test_a_certificate_must_be_for_servers(project_root, files, usage, severity):
    result = _check(project_root, files(pem(cert(usage=usage), INTERMEDIATE)))
    assert result[0] == ("fail" if severity == "error" else "pass")
    assert [(d.code, d.severity) for d in result[2]] == ([("CERT_USAGE_INVALID", severity)] if severity else [])


def test_an_issuer_limited_to_other_uses(project_root, files):
    mail = cert("CA intermedia", "CA radice", "240101000000Z", "340101000000Z", (), ca=True, key=b"intermedia",
                signer=b"radice", usage=("1.3.6.1.5.5.7.3.4",))
    result = _check(project_root, files(pem(cert(), mail)))
    assert result[0] == "fail" and "intermedio" in result[2][0].message


@pytest.mark.parametrize("change, shown, severity", [
    ({"public": rsa(1024)}, "RSA di 1024 bit", "error"), ({"public": rsa(2040)}, "RSA di 2040 bit", "error"),
    ({"hashed": SHA1}, "SHA-1", "error"), ({"hashed": "1.2.840.10045.4.1"}, "SHA-1", "error"),
    ({"hashed": "1.2.840.113549.1.1.4"}, "MD5", "error"),
    ({"public": _tlv(0x30, _tlv(0x30, _oid("1.2.3.4")), _tlv(3, b"\x00"))}, "chiave di tipo non riconosciuto", "warning"),
    ({"hashed": "1.2.840.113549.1.1.10"}, "firma di tipo non riconosciuto", "warning")])
def test_weak_algorithms_fail_and_unknown_ones_are_declared(project_root, files, change, shown, severity):
    """`openssl verify` rifiuta i deboli; di un tipo che non si riconosce non si può dire né sì né no."""
    status, _, details = _check(project_root, files(pem(cert(**change), INTERMEDIATE)))
    assert status == ("fail" if severity == "error" else "pass")
    assert [(d.code, d.severity) for d in details] == [("CERT_ALGORITHM", severity)]
    assert shown in details[0].message


def test_good_algorithms(project_root, files):
    good = cert(public=rsa(2048), hashed="1.2.840.113549.1.1.11")
    status, extra, details = _check(project_root, files(pem(good, INTERMEDIATE)))
    assert (status, details) == ("pass", [])
    shown = extra["certificates"][0]
    assert (shown["public_key"], shown["signature"]) == ("RSA 2048", "SHA-256")
    old_root = cert("CA radice", "CA radice", "200101000000Z", "400101000000Z", (), ca=True, key=b"radice",
                    signer=b"radice", hashed=SHA1)  # la firma di una radice su sé stessa non la controlla nessuno
    files(pem(old_root), "ca.pem")
    assert _check(project_root, files(pem(good, INTERMEDIATE, old_root)))[2] == []


def test_unknown_root_is_not_a_pass(project_root, files):
    result = _check(project_root, files(pem(cert(), INTERMEDIATE)), ca=None)
    assert result[0] == "not_run" and _codes(result) == ["CERT_CHAIN_INVALID"] and "--ca" in result[2][0].message


def test_self_signed_server(project_root, files):
    own = cert(issuer=HOST, signer=b"foglia")
    result = _check(project_root, files(pem(own)))
    assert result[0] == "fail" and "autofirmato" in result[2][0].message
    files(pem(own), "ca.pem")
    assert _check(project_root, "server.pem")[0] == "pass"


def test_same_issuer_name_but_other_key(project_root, files):
    result = _check(project_root, files(pem(cert(signer=b"vecchia intermedia"), INTERMEDIATE)))
    assert result[0] == "fail" and _codes(result) == ["CERT_CHAIN_INVALID"]


def test_issuer_that_is_not_a_ca(project_root, files):
    fake = cert("CA intermedia", "CA radice", key=b"intermedia", signer=b"radice", end="340101000000Z")
    assert _codes(_check(project_root, files(pem(cert(), fake)))) == ["CERT_CHAIN_INVALID"]


def test_expired_intermediate(project_root, files):
    old = cert("CA intermedia", "CA radice", "240101000000Z", "260101000000Z", (), ca=True, key=b"intermedia",
               signer=b"radice")
    result = _check(project_root, files(pem(cert(), old)))
    assert result[0] == "fail" and _codes(result) == ["CERT_EXPIRED"] and "intermedio" in result[2][0].message


def test_order(project_root, files):
    result = _check(project_root, files(pem(cert(), ROOT, INTERMEDIATE)))
    assert result[0] == "pass" and _codes(result) == ["CERT_CHAIN_INVALID"] and result[2][0].severity == "warning"
    first = _check(project_root, files(pem(INTERMEDIATE, cert())))
    assert first[0] == "fail" and "primo" in " ".join(d.message for d in first[2])


def test_issuers_in_a_circle(project_root, files):
    a = cert("A", "B", names=(), ca=True, key=b"a", signer=b"b", end="340101000000Z")
    b = cert("B", "A", names=(), ca=True, key=b"b", signer=b"a", end="340101000000Z")
    assert _check(project_root, files(pem(cert(issuer="A", signer=b"a"), a, b)))[0] != "pass"


@pytest.mark.parametrize("label", ["PRIVATE KEY", "RSA PRIVATE KEY", "EC PRIVATE KEY", "ENCRYPTED PRIVATE KEY",
                                   "OPENSSH PRIVATE KEY"])
def test_a_private_key_is_reported_and_never_decoded(project_root, files, label, monkeypatch):
    seen, real = [], base64.b64decode
    monkeypatch.setattr(base64, "b64decode", lambda data, **kw: seen.append(data) or real(data, **kw))
    secret = base64.b64encode(b"materiale della chiave").decode()
    text = pem(cert(), INTERMEDIATE) + f"-----BEGIN {label}-----\n{secret}\n-----END {label}-----\n"
    result = _check(project_root, files(text))
    assert result[0] == "fail" and _codes(result) == ["PRIVATE_KEY_FOUND"]
    assert secret not in json.dumps([result[1], [d.message for d in result[2]]])
    assert not any(secret in str(item) for item in seen)


@pytest.mark.parametrize("text", ids=("incollata", "una riga", "json", "yaml"), argvalues=[
    pem(cert()).rstrip() + "-----BEGIN PRIVATE KEY-----\nc2VncmV0bw==\n-----END PRIVATE KEY-----\n",
    pem(cert()) + "chiave: -----BEGIN RSA PRIVATE KEY----- c2VncmV0bw== -----END RSA PRIVATE KEY-----\n",
    pem(cert()) + '{"key": "-----BEGIN PRIVATE KEY-----\\nc2VncmV0bw==\\n-----END PRIVATE KEY-----"}\n',
    'tls: "-----BEGIN EC PRIVATE KEY-----\\nc2VncmV0bw=="\n'])
def test_a_private_key_inside_a_line(project_root, files, text):
    name = files(text)
    try:
        status, extra, details = _check(project_root, name)
    except AvtError as exc:
        status, extra, details = exc.status, {}, [exc]
    assert status == "fail" and "PRIVATE_KEY_FOUND" in [d.code for d in details]
    assert "c2VncmV0bw" not in json.dumps([extra, [str(d) for d in details]])


@pytest.mark.parametrize("name", ["server.key", "SERVER.PFX", "store.p12", "store.jks", "k.ppk", "id_rsa"])
def test_key_files_are_not_even_opened(project_root, files, name, monkeypatch):
    files("contenuto", name)
    monkeypatch.setattr(certs.inputs, "read_text", lambda *a, **k: pytest.fail("letto"))
    with pytest.raises(AvtError) as err:
        certs.check_file(project_root, name, [HOST], None, None)
    assert err.value.code == "PRIVATE_KEY_FOUND" and err.value.status == "fail"


def test_der(project_root, files):
    result = _check(project_root, files(cert(end="20511017000000Z"), "server.cer"))
    assert _codes(result) == ["CERT_CHAIN_INVALID"] and result[1]["certificates"][0]["not_after"].startswith("2051")
    key = _tlv(0x30, _tlv(2, b"\x00"), _tlv(4, b"segreto"))
    with pytest.raises(AvtError) as err:
        _check(project_root, files(key, "server.der"))
    assert err.value.code == "PRIVATE_KEY_FOUND"


BAD = {"vuoto": "", "testo": "ciao", "base64": "-----BEGIN CERTIFICATE-----\n!!!\n-----END CERTIFICATE-----\n",
       "aperto": pem(cert())[:200], "troncato": pem(cert()[:80]), "coda": pem(cert() + b"\0"),
       "solo chiave pubblica": pem(b"\x30\x00", label="PUBLIC KEY"), "mese 13": pem(cert(end="261399000000Z")),
       "senza Z": pem(cert(end="2611300000001")), "utf-16": pem(cert()).encode("utf-16"),
       "annidati": "-----BEGIN CERTIFICATE-----\n" * 3 + pem(cert())}


@pytest.mark.parametrize("case", sorted(BAD))
def test_malformed(project_root, files, case):
    with pytest.raises(AvtError) as err:
        _check(project_root, files(BAD[case]))
    assert err.value.code == "INPUT_INVALID" and err.value.status == "fail"


def test_every_cut_and_every_flipped_byte_is_handled(project_root):
    good = cert()
    for at in range(len(good)):
        for data in (good[:at], good[:at] + bytes([good[at] ^ 0xFF]) + good[at + 1:]):
            try:
                certs.parse(data)
            except certs.Malformed:
                pass


def test_too_many_certificates(project_root, files):
    with pytest.raises(AvtError) as err:
        _check(project_root, files(pem(*[INTERMEDIATE] * (certs.MAX_CERTIFICATES + 1))))
    assert err.value.code == "INPUT_TOO_LARGE"


@pytest.mark.parametrize("name", ["", "https://app.example.test", "città.test", "a b", "*.example.test", "-x"])
def test_wrong_names(project_root, files, name):
    with pytest.raises(AvtError) as err:
        _check(project_root, files(pem(cert(), INTERMEDIATE)), [name])
    assert err.value.code == "ARGS_INVALID"


# ---- host: solo gli ambienti dichiarati

def _project(root, text):
    path = root / ".team-memory" / "config" / "project.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.mark.parametrize("text, env, code", [
    ("environments: {staging: 'https://s.test/'}\n", "staging", "TARGET_NOT_ALLOWED"),
    ("environments: {production: 'https://p.test/'}\ndast_allowlist: ['https://p.test/']\n", "production",
     "TARGET_NOT_ALLOWED"),
    ("environments: {staging: 'https://p.test/', production: 'https://p.test/'}\ndast_allowlist: ['https://p.test/']\n",
     "staging", "TARGET_NOT_ALLOWED"),
    ("environments: {staging: 'https://s.test/'}\n", "altro", "ARGS_INVALID")])
def test_hosts_not_allowed_are_never_contacted(project_root, monkeypatch, text, env, code):
    _project(project_root, text)
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("connessione"))
    with pytest.raises(AvtError) as err:
        certs.check_env(project_root, env, None, None)
    assert err.value.code == code


def test_plain_http_has_no_certificate(project_root, monkeypatch):
    _project(project_root, "environments: {staging: 'http://s.test/'}\ndast_allowlist: ['http://s.test/']\n")
    monkeypatch.setattr(socket, "create_connection", lambda *a, **k: pytest.fail("connessione"))
    assert certs.check_env(project_root, "staging", None, None)[0] == "not_run"


def _staging(root, port):
    _project(root, f"environments: {{staging: 'https://127.0.0.1:{port}/'}}\n"
                   f"dast_allowlist: ['https://127.0.0.1:{port}/']\n")


def test_unreachable_host(project_root):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    _staging(project_root, port)
    status, _, details = certs.check_env(project_root, "staging", None, None)
    assert status == "not_run" and details[0].code == "ENV_NOT_READY"


@pytest.mark.parametrize("problem, shown", [(socket.gaierror(11001, "x"), "non si risolve"),
                                            (ConnectionRefusedError(1, "x"), "rifiutata")])
def test_the_reason_is_readable(project_root, monkeypatch, problem, shown):
    def fail(*args):
        raise problem
    monkeypatch.setattr(certs, "_ask", fail)
    _staging(project_root, 1)
    assert shown in certs.check_env(project_root, "staging", None, None)[2][0].message


def test_silent_host_has_a_deadline(project_root, monkeypatch):
    monkeypatch.setattr(certs, "TIMEOUT_S", 0.5)
    with socket.create_server(("127.0.0.1", 0)) as server:
        _staging(project_root, server.getsockname()[1])
        assert certs.check_env(project_root, "staging", None, None)[0] == "not_run"


@pytest.fixture
def tls_server(tmp_path):
    """Un server TLS locale con una catena vera; le chiavi nascono e restano nella cartella temporanea."""
    openssl = shutil.which("openssl")
    if not openssl:
        pytest.skip("openssl assente")
    folder = tmp_path / "tls"
    folder.mkdir()

    def run(*args):
        subprocess.run([openssl, *args], cwd=folder, check=True, capture_output=True, timeout=30)

    (folder / "openssl.cnf").write_text(
        "[req]\ndistinguished_name=dn\n[dn]\n"
        "[ca]\nbasicConstraints=critical,CA:true\nsubjectKeyIdentifier=hash\n"
        "[server]\nsubjectAltName=IP:127.0.0.1\nauthorityKeyIdentifier=keyid\n", encoding="utf-8")
    ec = ("-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1", "-nodes", "-config", "openssl.cnf")
    run("req", "-x509", *ec, "-keyout", "root.key", "-out", "root.pem", "-subj", "/CN=Prova radice", "-days", "3650",
        "-extensions", "ca")
    run("req", *ec, "-keyout", "mid.key", "-out", "mid.csr", "-subj", "/CN=Prova intermedia")
    run("x509", "-req", "-in", "mid.csr", "-CA", "root.pem", "-CAkey", "root.key", "-CAcreateserial", "-days", "1000",
        "-extfile", "openssl.cnf", "-extensions", "ca", "-out", "mid.pem")
    run("req", *ec, "-keyout", "srv.key", "-out", "srv.csr", "-subj", "/CN=server")
    run("x509", "-req", "-in", "srv.csr", "-CA", "mid.pem", "-CAkey", "mid.key", "-CAcreateserial", "-days", "365",
        "-extfile", "openssl.cnf", "-extensions", "server", "-out", "srv.pem")
    run("x509", "-req", "-in", "srv.csr", "-CA", "mid.pem", "-CAkey", "mid.key", "-CAcreateserial", "-days", "300",
        "-extfile", "openssl.cnf", "-extensions", "server", "-out", "altro.pem")  # stessa chiave, altro certificato
    stop, servers = threading.Event(), []

    def start(*parts):
        chain = folder / "chain.pem"
        chain.write_text("".join((folder / p).read_text() for p in parts))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(chain, folder / "srv.key")
        server = socket.create_server(("127.0.0.1", 0))
        servers.append(server)

        def serve():
            while not stop.is_set():
                try:
                    client = server.accept()[0]
                    with context.wrap_socket(client, server_side=True):
                        pass
                except OSError:  # anche `SSLError`: un client che rifiuta la catena
                    continue
        threading.Thread(target=serve, daemon=True).start()
        return folder, server.getsockname()[1]
    yield start
    stop.set()
    for server in servers:
        server.close()


@pytest.fixture
def real_time(monkeypatch):
    monkeypatch.delenv("AVT_NOW")


def test_live_host(project_root, tls_server, real_time):
    folder, port = tls_server("srv.pem", "mid.pem")
    _staging(project_root, port)
    shutil.copy(folder / "root.pem", project_root / "ca.pem")
    status, extra, details = certs.check_env(project_root, "staging", "ca.pem", None)
    assert (status, details, extra["signatures_verified"]) == ("pass", [], True)
    assert certs.check_env(project_root, "staging", None, None)[0] != "pass"  # radice sconosciuta


def test_live_host_that_changes_certificate(project_root, tls_server, real_time, monkeypatch):
    """Si legge il certificato con una connessione e lo si verifica con un'altra: dev'essere lo stesso."""
    folder, first = tls_server("srv.pem", "mid.pem")
    second, connect = tls_server("altro.pem", "mid.pem")[1], socket.create_connection
    ports = iter((first, second))
    monkeypatch.setattr(socket, "create_connection", lambda address, **k: connect((address[0], next(ports)), **k))
    _staging(project_root, first)
    shutil.copy(folder / "root.pem", project_root / "ca.pem")
    result = certs.check_env(project_root, "staging", "ca.pem", None)
    assert result[0] == "fail" and _codes(result) == ["CERT_CHAIN_INVALID"] and "un altro certificato" in result[2][0].message
    assert result[1]["signatures_verified"] is False


def test_live_host_without_the_intermediate(project_root, tls_server, real_time):
    folder, port = tls_server("srv.pem")
    _staging(project_root, port)
    shutil.copy(folder / "root.pem", project_root / "ca.pem")
    result = certs.check_env(project_root, "staging", "ca.pem", None)
    assert result[0] == "fail" and _codes(result) == ["CERT_CHAIN_INVALID"]


def test_live_host_with_a_ca_that_only_shares_the_name(project_root, tls_server, real_time):
    """La firma decide: una radice con lo stesso nome e la stessa impronta dichiarata non basta."""
    folder, port = tls_server("srv.pem", "mid.pem")
    _staging(project_root, port)
    mid = certs.parse(certs.read_pem((folder / "mid.pem").read_text())[0])
    fake = cert("Prova radice", "Prova radice", "200101000000Z", "400101000000Z", (), ca=True, key=mid.signer,
                signer=mid.signer)
    (project_root / "ca.pem").write_text(pem(fake))
    result = certs.check_env(project_root, "staging", "ca.pem", None)
    assert result[0] != "pass"


def test_script(project_root, run_script):
    (project_root / "s.pem").write_text(pem(cert(), INTERMEDIATE))
    (project_root / "ca.pem").write_text(pem(ROOT))
    code, data = run_script(SCRIPT, "--file", "s.pem", "--name", HOST, "--ca", "ca.pem")
    assert code == 0 and "firme" in data["summary"] and data["checked_at"].startswith("2026-10-17T08:00")
    assert run_script(SCRIPT, "--file", "s.pem", "--name", "x.test", "--ca", "ca.pem")[0] == 1
    for args in ((), ("--file", "s.pem"), ("--env", "staging", "--file", "s.pem", "--name", HOST),
                 ("--env", "staging", "--name", HOST), ("--file", "s.pem", "--name", HOST, "--days", "0")):
        assert run_script(SCRIPT, *args)[1]["details"][0]["code"] == "ARGS_INVALID"
    assert run_script(SCRIPT, "--file", "../s.pem", "--name", HOST)[1]["details"][0]["code"] == "INPUT_OUTSIDE_ROOT"
