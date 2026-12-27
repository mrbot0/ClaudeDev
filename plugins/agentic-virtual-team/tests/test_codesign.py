"""`signature-check.py`: la firma nel file, e la sua validità secondo il sistema."""
import json
import os
import struct
import sys
import time

import pytest

from avt import codesign, tools
from avt.errors import AvtError

SCRIPT = "skills/desktop-engineering/scripts/signature-check.py"
WINDOWS = 'CN="Ordini, S.r.l.", O="Ordini, S.r.l.", L=Milano, C=IT'
MACOS = "Developer ID Application: Ordini S.r.l. (AB12CD34EF)"
CMS = b"\x30\x82\x01\x00" + b"c" * 256


def configure(root, **desktop):
    folder = root / ".team-memory/config"
    folder.mkdir(parents=True, exist_ok=True)
    desktop = desktop or {"signer": {"windows": WINDOWS, "macos": MACOS}}
    (folder / "project.yaml").write_text(json.dumps({"desktop": desktop}), encoding="utf-8")


def _ole():
    """Un contenitore OLE vuoto e valido: intestazione, tabella dei settori, indice con la sola radice."""
    head = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 16 + struct.pack("<HHHHH6x", 0x3E, 3, 0xFFFE, 9, 6)
    head += struct.pack("<9I", 0, 1, 1, 0, 4096, 0xFFFFFFFE, 0, 0xFFFFFFFE, 0) + struct.pack("<I", 0) + b"\xff" * 432
    table = struct.pack("<II", 0xFFFFFFFD, 0xFFFFFFFE) + b"\xff" * 504
    name = "Root Entry".encode("utf-16-le")
    msi = bytes.fromhex("84100c0000000000c000000000000046")  # il tipo che Windows Installer dà alla radice
    root = name.ljust(64, b"\0") + struct.pack("<HBB3I", len(name) + 2, 5, 1, *[0xFFFFFFFF] * 3) + msi
    root += b"\0" * 20 + struct.pack("<IQ", 0xFFFFFFFE, 0)
    empty = b"\0" * 68 + b"\xff" * 12 + b"\0" * 48
    return head + table + root + empty * 3


OLE = _ole()


def certificate(content=CMS, kind=2, length=None):
    raw = struct.pack("<IHH", 8 + len(content) if length is None else length, 0x200, kind) + content
    return raw + b"\0" * (-len(raw) % 8)


def pe(table=None, *, plus=True, entry=None, directories=16):
    """Un PE minimo: intestazioni, 512 byte di codice, tabella dei certificati in coda."""
    base = 112 if plus else 96
    optional = bytearray(base + 8 * directories)
    struct.pack_into("<H", optional, 0, 0x20B if plus else 0x10B)
    struct.pack_into("<I", optional, base - 4, directories)
    body = b"MZ" + b"\0" * 58 + struct.pack("<I", 128) + b"\0" * 64 + b"PE\0\0"
    body += struct.pack("<HHIIIHH", 0x8664, 0, 0, 0, 0, len(optional), 0x22)
    start = len(body) + len(optional) + 512
    start += -start % 8
    if entry is None:
        entry = (start, len(table)) if table is not None else (0, 0)
    if directories > 4:
        struct.pack_into("<II", optional, base + 32, *entry)
    return (body + bytes(optional)).ljust(start, b"\xcc") + (table or b"")


def superblob(cms=CMS, slot=0x10000, name=b"it.ordini.app\0", at=44):
    """`name` è l'identificativo nel CodeDirectory, che comincia al byte `at`."""
    code = struct.pack(">11I", 0xFADE0C02, 44 + len(name), 0x20400, 0, 0, at, 0, 0, 0, 0, 0) + name
    blobs = [(0, code)] + ([(slot, struct.pack(">II", 0xFADE0B01, 8 + len(cms)) + cms)] if cms is not None else [])
    offset, index, data = 12 + 8 * len(blobs), b"", b""
    for kind, blob in blobs:
        index += struct.pack(">II", kind, offset + len(data))
        data += blob
    return struct.pack(">III", 0xFADE0CC0, offset + len(data), len(blobs)) + index + data


def macho(signature=None, *, cpu=0x0100000C, order="<", where=None):
    command = b""
    if signature is not None:
        offset, size = where or (4096, len(signature))
        command = struct.pack(order + "IIII", 0x1D, 16, offset, size)
    commands = struct.pack(order + "II", 0x1B, 24) + b"u" * 16 + command
    head = struct.pack(order + "IIIIIIII", 0xFEEDFACF, cpu, 0, 2, 2 if command else 1, len(commands), 0, 0)
    return (head + commands).ljust(4096, b"\0") + (signature or b"")


def fat(*slices):
    head, data = struct.pack(">II", 0xCAFEBABE, len(slices)), b""
    for i, body in enumerate(slices):
        head += struct.pack(">IIIII", struct.unpack_from("<I", body, 4)[0], 0, 4096 + len(data), len(body), 12)
        data += body.ljust(-(-len(body) // 4096) * 4096, b"\0")
    return head.ljust(4096, b"\0") + data


def binary(name, values):
    """Come `parametrize`, con un numero al posto dei byte nel nome del test."""
    return pytest.mark.parametrize(name, values, ids=[str(i) for i in range(len(values))])


class Fake:
    """Risposte in ordine: il JSON di PowerShell, o uscita e stderr di codesign e spctl."""

    def __init__(self, monkeypatch, system, *answers):
        self.calls, self.answers = [], list(answers)
        monkeypatch.setattr(tools, "run", self)
        monkeypatch.setattr(codesign, "current_system", lambda: system)

    def __call__(self, argv, cwd, timeout_s, env=None):
        self.calls.append((argv, env))
        answer = self.answers.pop(0)
        spec = {"returncode": 0, "stdout": "", "stderr": "", "timed_out": False, "truncated": False, "missing": False}
        return tools.ToolRun("t", argv, duration_ms=1, **{**spec, **answer})


def powershell(status="Valid", signer=WINDOWS, timestamped=True, **kw):
    return {"stdout": json.dumps({"status": status, "signer": signer, "timestamped": timestamped}), **kw}


def shown(authority=MACOS, timestamp="Timestamp=26 Dec 2026 at 10:00:00\n"):
    return {"stderr": f"Executable=/x\nAuthority={authority}\nAuthority=Developer ID Certification Authority\n"
                      f"Authority=Apple Root CA\n{timestamp}TeamIdentifier=AB12CD34EF\n"}


def check(root, data, name="app.exe"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return codesign.check(root, name)


def codes(result):
    return [d.code for d in result[1]]


# ---------------------------------------------------------------- la firma c'è?

@pytest.mark.parametrize("system", ["windows", "macos", "linux"])
@binary("data", [pe(), pe(plus=False), pe(directories=4), pe(certificate(kind=1)), macho(),
                                  macho(superblob(None)), macho(superblob(b"")), macho(superblob(slot=5)),
                                  fat(macho(superblob()), macho(cpu=0x01000007))])
def test_missing_on_every_system(project_root, monkeypatch, system, data):
    """Una firma «ad hoc», che il linker di Apple mette da solo, non ha un firmatario: vale come assente."""
    fake = Fake(monkeypatch, system)
    result = check(project_root, data)  # anche senza firmatario dichiarato
    assert (result[0], codes(result), fake.calls) == ("fail", ["SIGNATURE_MISSING"], [])
    assert (result[2]["signature_present"], result[2]["signature_valid"]) == (False, False)


def test_unsigned_architecture_is_named(project_root):
    result = check(project_root, fat(macho(superblob()), macho(cpu=0x01000007)), "app")
    assert "x86_64" in result[1][0].message and "arm64" not in result[1][0].message


@pytest.mark.parametrize("system", ["macos", "linux"])
@pytest.mark.parametrize("plus", [True, False])
def test_present_is_not_valid(project_root, monkeypatch, system, plus):
    configure(project_root)
    fake = Fake(monkeypatch, system)
    result = check(project_root, pe(certificate(), plus=plus))
    assert (result[0], codes(result), fake.calls) == ("not_run", ["CODESIGN_NOT_VERIFIED"], [])
    assert (result[2]["signature_present"], result[2]["signature_valid"]) == (True, None)


@binary("data", [macho(superblob()), fat(macho(superblob()), macho(superblob(), cpu=0x01000007))])
def test_macho_present_on_windows(project_root, monkeypatch, data):
    configure(project_root)
    Fake(monkeypatch, "windows")
    result = check(project_root, data, "app")
    assert (result[0], codes(result), result[2]["signature_present"]) == ("not_run", ["CODESIGN_NOT_VERIFIED"], True)


BROKEN = [pe(certificate())[:-20], pe(certificate(), entry=(2 ** 32 - 8, 264)), pe(certificate(), entry=(8, 264)),
          pe(certificate(length=0)), pe(certificate(length=7)), pe(certificate(length=2 ** 32 - 1)), pe(b"\0" * 64),
          pe(certificate(), entry=(0, 264)), pe(certificate(), entry=(1024, 0)), pe(certificate(b"non DER")),
          pe(certificate(b"")), pe(certificate(b"x" * 8, kind=1) + b"\1" * 8), pe(certificate(CMS[:-1])),
          pe(certificate(b"\x30\x80" + b"\0" * 14)), pe(certificate(b"\x30\x85\0\0\0\0\x01" + b"\0" * 9)),
          macho(superblob())[:-20], macho(superblob(), where=(2 ** 32 - 1, 100)), macho(superblob(), where=(4096, 4)),
          macho(b"\0" * 300), macho(superblob()[:4] + b"\xff" * 8 + superblob()[12:]),
          macho(superblob(), where=(0, 300)), macho(superblob(name=b"senza fine")), macho(superblob(at=5000)),
          macho(superblob(name=b"it.altra\nAuthority=" + MACOS.encode() + b"\0")), macho(superblob(name=b"\xff\0"))]


@binary("data", BROKEN)
@pytest.mark.parametrize("system", ["windows", "macos"])
def test_broken_signature_never_passes(project_root, monkeypatch, data, system):
    configure(project_root)
    fake = Fake(monkeypatch, system)
    result = check(project_root, data)
    assert (result[0], codes(result), fake.calls) == ("fail", ["CODESIGN_INVALID"], [])
    assert result[2]["signature_valid"] is False


@binary("data", [
    b"MZ", b"MZ" + b"\0" * 58 + b"\xff\xff\xff\xff" + b"\0" * 64, pe()[:140], pe()[:200],
    macho()[:20], macho()[:36], fat(macho(superblob()))[:20], struct.pack(">II", 0xCAFEBABE, 2) + b"\xff" * 60,
    struct.pack(">II", 0xCAFEBABE, 1) + struct.pack(">IIIII", 7, 0, 28, 0, 0),
    macho()[:16] + struct.pack("<II", 2 ** 32 - 1, 2 ** 32 - 1) + macho()[24:],
    macho()[:36] + b"\0\0\0\0" + macho()[40:]])
def test_malformed_file(project_root, monkeypatch, data):
    Fake(monkeypatch, "windows")
    with pytest.raises(AvtError) as err:
        check(project_root, data)
    assert (err.value.code, err.value.status) == ("INPUT_INVALID", "fail")


@binary("data", [b"", b"\x7fELF" + b"\0" * 100, b"PK\3\4" + b"\0" * 100, b"#!/bin/sh\n",
                                  b"MZ" + b"\0" * 58 + struct.pack("<I", 64) + b"NE" + b"\0" * 100,
                                  b"\xca\xfe\xba\xbe\0\0\0\x3d" + b"\0" * 100])  # una classe Java
def test_other_formats(project_root, monkeypatch, data):
    fake = Fake(monkeypatch, "windows")
    result = check(project_root, data)
    assert (result[0], codes(result), fake.calls) == ("not_run", ["FORMAT_UNSUPPORTED"], [])
    assert result[2]["signature_present"] is None


def test_every_truncation_is_safe(project_root, monkeypatch):
    configure(project_root)
    Fake(monkeypatch, "linux")
    for data in (pe(certificate()), macho(superblob()), fat(macho(superblob()))):
        for size in [*range(0, 420, 3), *range(len(data) - 300, len(data), 7)]:
            try:
                assert check(project_root, data[:size])[0] in ("fail", "not_run")
            except AvtError as exc:
                assert exc.code == "INPUT_INVALID"


def test_huge_file_is_not_read(project_root, monkeypatch):
    configure(project_root)
    Fake(monkeypatch, "linux")
    with open(project_root / "app.exe", "wb") as handle:
        handle.write(pe())
        try:
            handle.truncate(1024 ** 3)
        except OSError:
            pytest.skip("spazio insufficiente")
    start = time.process_time()
    assert codesign.check(project_root, "app.exe")[0] == "fail"
    many = certificate(b"", kind=1) * 200_000
    assert check(project_root, pe(many))[0] == "fail"
    assert time.process_time() - start < 3


# ---------------------------------------------------------------- è valida, e di chi?

def test_valid_on_windows(project_root, monkeypatch):
    configure(project_root)
    fake = Fake(monkeypatch, "windows", powershell())
    result = check(project_root, pe(certificate()), "dist/a [1]'$(x).exe")
    assert (result[0], codes(result)) == ("pass", [])
    assert (result[2]["signature_present"], result[2]["signature_valid"], result[2]["signer"]) == (True, True, WINDOWS)
    argv, env = fake.calls[0]
    assert argv[0].lower().endswith("powershell.exe") and "$(x)" not in " ".join(argv)  # il nome non è codice
    assert env["AVT_CODESIGN_FILE"].endswith("a [1]'$(x).exe") and env["PSModulePath"] is None


@pytest.mark.parametrize("signer", ["CN=Altri", WINDOWS + ", X=1", WINDOWS[:-1], WINDOWS.lower(), "", None])
def test_other_signer(project_root, monkeypatch, signer):
    configure(project_root)
    Fake(monkeypatch, "windows", powershell(signer=signer))
    result = check(project_root, pe(certificate()))
    assert (result[0], codes(result), result[2]["signature_valid"]) == ("fail", ["CODESIGN_OTHER_SIGNER"], True)


@pytest.mark.parametrize("status,outcome,code", [
    ("HashMismatch", "fail", "CODESIGN_INVALID"), ("NotTrusted", "fail", "CODESIGN_INVALID"),
    ("UnknownError", "fail", "CODESIGN_INVALID"), ("NotSigned", "fail", "CODESIGN_INVALID"),
    ("Incompatible", "not_run", "CODESIGN_NOT_VERIFIED"), ("NotSupportedFileFormat", "not_run", "CODESIGN_NOT_VERIFIED"),
    ("Altro", "error", "TOOL_ERROR")])
def test_windows_statuses(project_root, monkeypatch, status, outcome, code):
    configure(project_root)
    Fake(monkeypatch, "windows", powershell(status))
    result = check(project_root, pe(certificate()))
    assert (result[0], codes(result)) == (outcome, [code]) and result[2]["signature_valid"] is not True


def test_signature_without_timestamp(project_root, monkeypatch):
    configure(project_root)
    Fake(monkeypatch, "windows", powershell(timestamped=False))
    result = check(project_root, pe(certificate()))
    assert (result[0], codes(result), result[1][0].severity) == ("pass", ["CODESIGN_NO_TIMESTAMP"], "warning")


@pytest.mark.parametrize("answer,outcome,code", [
    ({"returncode": None, "missing": True}, "not_run", "TOOL_NOT_INSTALLED"),
    ({"returncode": None, "timed_out": True}, "error", "TOOL_TIMEOUT"),
    ({"returncode": 1, "stderr": "password=segretissima"}, "error", "TOOL_ERROR"),
    ({"stdout": ""}, "error", "TOOL_ERROR"), ({"stdout": "[]"}, "error", "TOOL_ERROR"),
    ({"stdout": '{"status": "Valid"}'}, "error", "TOOL_ERROR"),
    ({"stdout": '{"status": "Valid", "signer": 3, "timestamped": true}'}, "error", "TOOL_ERROR")])
def test_no_answer_from_windows(project_root, monkeypatch, answer, outcome, code):
    configure(project_root)
    Fake(monkeypatch, "windows", answer)
    result = check(project_root, pe(certificate()))
    assert (result[0], codes(result)) == (outcome, [code]) and result[2]["signature_valid"] is None
    assert "segretissima" not in str(result)


EXTRA = [certificate(CMS + b"\0" * 8), certificate(CMS + b"\0" * 512), certificate(CMS + b"x"),
         certificate(CMS) + certificate(b"nascosti", kind=1), certificate(CMS + b"\0" * 3 + b"\1"),
         certificate() + b"\1" * 16, certificate() + b"\0" * 64, certificate() + b"\1" * 3,
         certificate() + certificate(length=2 ** 32 - 1), certificate() + certificate(b"non DER"),
         certificate() + certificate(b"", kind=1) * 100]


@binary("table", EXTRA)
def test_bytes_the_signature_does_not_cover(project_root, monkeypatch, table):
    configure(project_root)
    Fake(monkeypatch, "windows", powershell())
    result = check(project_root, pe(table))
    assert (result[0], codes(result), result[1][0].severity) == ("pass", ["CODESIGN_EXTRA_DATA"], "warning")
    Fake(monkeypatch, "linux")
    assert codes(check(project_root, pe(table))) == ["CODESIGN_NOT_VERIFIED", "CODESIGN_EXTRA_DATA"]


@pytest.mark.parametrize("padding", range(8))
def test_alignment_padding_is_normal(project_root, monkeypatch, padding):
    """`dwLength` può comprendere gli zeri che portano la voce a un multiplo di 8."""
    configure(project_root)
    Fake(monkeypatch, "windows", powershell())
    assert codes(check(project_root, pe(certificate(CMS + b"\0" * padding)))) == []


@pytest.mark.parametrize("status,code,present", [("NotSigned", "SIGNATURE_MISSING", False),
                                                 ("UnknownError", "CODESIGN_INVALID", None)])
def test_real_answer_without_a_certificate(project_root, monkeypatch, status, code, present):
    """PowerShell 5.1 scrive `{}`, non `null`, per un `$(if ...)` che non dà nulla."""
    configure(project_root)
    Fake(monkeypatch, "windows", {"stdout": f'{{"status":"{status}","signer":{{}},"timestamped":false}}\r\n'})
    result = check(project_root, OLE, "app.msi")
    assert (result[0], codes(result), result[2]["signature_present"]) == ("fail", [code], present)
    assert (result[2]["signature_valid"], result[2]["signer"]) == (False, None)


@pytest.mark.skipif(sys.platform != "win32", reason="serve Get-AuthenticodeSignature")
def test_unsigned_msi_on_a_real_windows(project_root):
    configure(project_root)
    result = check(project_root, OLE, "app.msi")
    assert (result[0], codes(result), result[2]["signature_present"]) == ("fail", ["SIGNATURE_MISSING"], False)


def test_msi_only_the_system_can_tell(project_root, monkeypatch):
    configure(project_root)
    msi = OLE
    Fake(monkeypatch, "linux")
    result = check(project_root, msi, "app.msi")
    assert (result[0], codes(result), result[2]["signature_present"]) == ("not_run", ["CODESIGN_NOT_VERIFIED"], None)
    Fake(monkeypatch, "windows", powershell("NotSigned", None, False))
    result = check(project_root, msi, "app.msi")
    assert (result[0], codes(result), result[2]["signature_present"]) == ("fail", ["SIGNATURE_MISSING"], False)
    Fake(monkeypatch, "windows", powershell())
    result = check(project_root, msi, "app.msi")
    assert (result[0], result[2]["signature_present"]) == ("pass", True)
    assert codes(check(project_root, msi, "foglio.xls")) == ["FORMAT_UNSUPPORTED"]


@pytest.mark.parametrize("desktop", [
    {"installer": {}}, {"signer": {"macos": MACOS}}, {"signer": WINDOWS}, {"signer": {"windows": ""}},
    {"signer": {"windows": [WINDOWS]}}, {"signer": {"linux": "x"}}, {"signer": {"windows": "CN=*"}}, {"firma": {}}])
def test_signer_is_mandatory(project_root, monkeypatch, desktop):
    configure(project_root, **desktop)
    fake = Fake(monkeypatch, "windows")
    with pytest.raises(AvtError) as err:
        check(project_root, pe(certificate()))
    assert err.value.code == "CONFIG_INVALID" and fake.calls == []


def test_changed_during_the_check(project_root, monkeypatch):
    configure(project_root)

    def run(argv, cwd, timeout_s, env=None):
        (project_root / "app.exe").write_bytes(pe(certificate() * 2))
        return tools.ToolRun("t", argv, 0, powershell()["stdout"], "", False, False, False, 1)
    monkeypatch.setattr(tools, "run", run)
    monkeypatch.setattr(codesign, "current_system", lambda: "windows")
    with pytest.raises(AvtError) as err:
        check(project_root, pe(certificate()))
    assert err.value.code == "INPUT_UNREADABLE"


# ---------------------------------------------------------------- macOS

def bundle(root, name="Ordini.app", executable="Ordini", data=None):
    contents = root / name / "Contents"
    (contents / "MacOS").mkdir(parents=True, exist_ok=True)
    (contents / "Info.plist").write_text(
        f"<plist version='1.0'><dict><key>CFBundleExecutable</key><string>{executable}</string></dict></plist>",
        encoding="utf-8")
    (contents / "MacOS/Ordini").write_bytes(macho(superblob()) if data is None else data)
    return name


def test_app_on_macos(project_root, monkeypatch):
    configure(project_root)
    fake = Fake(monkeypatch, "macos", {}, {}, shown(), {})
    result = codesign.check(project_root, bundle(project_root))
    assert (result[0], codes(result), result[2]["signer"]) == ("pass", [], MACOS)
    assert [os.path.basename(c[0][0]) for c in fake.calls] == ["codesign"] * 3 + ["spctl"]
    assert all(c[0][-1].endswith("Ordini.app") for c in fake.calls)
    assert fake.calls[1][0][-2] == f'-R=anchor apple generic and certificate leaf[subject.CN] = "{MACOS}"'


def test_signer_name_is_quoted_in_the_requirement(project_root, monkeypatch):
    name = 'Developer ID Application: " or anchor apple or " \\ (AB12CD34EF)'
    configure(project_root, signer={"macos": name})
    fake = Fake(monkeypatch, "macos", {}, {}, shown(name), {})
    codesign.check(project_root, bundle(project_root))
    assert fake.calls[1][0][-2].endswith(r'= "Developer ID Application: \" or anchor apple or \" \\ (AB12CD34EF)"')


@pytest.mark.parametrize("answers,outcome,code", [
    ([{"returncode": 1, "stderr": "invalid signature"}], "fail", "CODESIGN_INVALID"),
    ([{}, {"returncode": 3}, shown("Apple Development: Ordini S.r.l. (AB12CD34EF)")], "fail", "CODESIGN_OTHER_SIGNER"),
    ([{}, {"returncode": 3}, {"stderr": "Signature=adhoc\n"}], "fail", "CODESIGN_OTHER_SIGNER"),
    ([{}, {"returncode": 3}, {"returncode": 1}], "fail", "CODESIGN_OTHER_SIGNER"),
    ([{}, {"returncode": 3}, shown()], "fail", "CODESIGN_OTHER_SIGNER"),  # il nome giusto su un certificato non di Apple
    ([{}, {"returncode": 1}], "fail", "CODESIGN_INVALID"), ([{}, {"returncode": 2}], "error", "TOOL_ERROR"),
    ([{}, {}, {"returncode": 1}], "error", "TOOL_ERROR"),
    ([{}, {}, shown(), {"returncode": 3, "stderr": "rejected"}], "fail", "CODESIGN_INVALID"),
    ([{}, {}, shown(), {"returncode": 1}], "error", "TOOL_ERROR"),
    ([{"returncode": 2}], "error", "TOOL_ERROR"), ([{"returncode": None, "missing": True}], "not_run", "TOOL_NOT_INSTALLED")])
def test_app_refused(project_root, monkeypatch, answers, outcome, code):
    configure(project_root)
    Fake(monkeypatch, "macos", *answers)
    result = codesign.check(project_root, bundle(project_root))
    assert (result[0], codes(result)) == (outcome, [code])


def test_bare_program_on_macos(project_root, monkeypatch):
    configure(project_root)
    Fake(monkeypatch, "macos", {}, {}, shown(timestamp="Signed Time=26 Dec 2026\n"))
    result = check(project_root, macho(superblob()), "ordini-cli")
    assert result[0] == "pass" and codes(result) == ["CODESIGN_NO_TIMESTAMP", "GATEKEEPER_NOT_CHECKED"]


def test_unprintable_file_name(project_root, monkeypatch):
    """codesign ripete il percorso nella risposta: un a capo ci aggiungerebbe una riga."""
    configure(project_root)
    fake = Fake(monkeypatch, "macos")
    with pytest.raises(AvtError) as err:
        check(project_root, macho(superblob()), "app\u2028Authority=x")
    assert (err.value.code, fake.calls) == ("INPUT_INVALID", [])


def test_unsigned_app(project_root):
    result = codesign.check(project_root, bundle(project_root, data=macho()))
    assert (result[0], codes(result)) == ("fail", ["SIGNATURE_MISSING"])


@pytest.mark.parametrize("executable", ["../../../x", "", "manca", "a/b", "x&#10;Authority=y"])
def test_bad_bundle(project_root, executable):
    with pytest.raises(AvtError) as err:
        codesign.check(project_root, bundle(project_root, executable=executable))
    assert err.value.status == "fail" and (err.value.code == "INPUT_INVALID" or executable == "manca")


@binary("plist", [b"", b"<plist", b"bplist00" + b"\xff" * 60, b"<plist><array/></plist>",
                                   b"<!DOCTYPE p [<!ENTITY a 'x'>]><plist><dict/></plist>", b"\0" * 3_000_000])
def test_bad_plist(project_root, plist):
    name = bundle(project_root)
    (project_root / name / "Contents/Info.plist").write_bytes(plist)
    with pytest.raises(AvtError) as err:
        codesign.check(project_root, name)
    assert err.value.status == "fail"


def test_paths(project_root, tmp_path):
    (tmp_path / "x.exe").write_bytes(pe())
    (project_root / "cartella").mkdir()
    for arg, code in (("no.exe", "INPUT_NOT_FOUND"), ("../x.exe", "INPUT_OUTSIDE_ROOT"), ("cartella", "INPUT_INVALID")):
        with pytest.raises(AvtError) as err:
            codesign.check(project_root, arg)
        assert (err.value.code, err.value.status) == (code, "fail")


def test_script(project_root, run_script):
    (project_root / "app.exe").write_bytes(pe())
    code, out = run_script(SCRIPT, "--file", "app.exe")
    assert (code, out["details"][0]["code"], out["signature_present"]) == (1, "SIGNATURE_MISSING", False)
    code, out = run_script(SCRIPT)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"
