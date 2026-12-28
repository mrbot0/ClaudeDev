"""Firma del codice di un programma Windows o macOS (piano 2F, S12). La firma di un artefatto con cosign
è un'altra cosa: sta in `signature.py`.

Due domande separate. **C'è?** Si legge nel file, su qualunque sistema: tabella dei certificati di un PE,
`LC_CODE_SIGNATURE` di un Mach-O con una firma CMS dentro. Una firma «ad hoc», che il linker di Apple
mette da solo, non dice chi ha firmato: vale come assente. **È valida, e di chi?** Lo dice solo il
sistema per cui il file è fatto: altrove l'esito è `not_run`, mai `pass`.

    desktop:
      signer:
        windows: 'CN="Ordini S.r.l.", O="Ordini S.r.l.", L=Milano, C=IT'
        macos: "Developer ID Application: Ordini S.r.l. (AB12CD34EF)"

Il firmatario si confronta per intero e lo dichiara il progetto, non chi lancia il comando. Su macOS il
confronto lo fa codesign, con un requisito sul nome del certificato e sull'autorità di Apple: le righe che
codesign stampa ripetono testi scelti da chi ha fatto il file. Per la stessa ragione un nome o un
identificativo con caratteri non stampabili si rifiuta.

Formati: «PE Format» di Microsoft; `mach-o/loader.h` e `cs_blobs.h` di XNU. codesign e spctl seguono le loro
pagine di manuale e «Code Signing Requirement Language» di Apple: **non sono stati provati su un Mac**. Dal file si leggono pochi byte per volta,
qualunque sia la sua dimensione."""

import json
import os
import plistlib
import struct
import sys
from pathlib import Path
from xml.parsers.expat import ExpatError

from avt import flows, inputs, pkgtools, tools
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import clip

TIMEOUT_S = 300.0  # la verifica può scaricare gli elenchi dei certificati revocati
SIGNER_SYSTEMS = ("windows", "macos")
_MAX_CERTIFICATES = 64
_MAX_ARCHS = 40  # da 45 in su i quattro byte dopo CAFEBABE sono la versione di una classe Java
_MAX_COMMANDS = 1024 * 1024
_MAX_BLOBS = 1000
_MAX_PLIST = 1024 * 1024
_PKCS7 = 2
_MAX_NAME = 1024
_CPUS = {7: "i386", 12: "arm", 0x01000007: "x86_64", 0x0100000C: "arm64"}
_THIN = {b"\xce\xfa\xed\xfe": ("<", 28), b"\xcf\xfa\xed\xfe": ("<", 32),
         b"\xfe\xed\xfa\xce": (">", 28), b"\xfe\xed\xfa\xcf": (">", 32)}
_FAT = {b"\xca\xfe\xba\xbe": ">IIIII", b"\xca\xfe\xba\xbf": ">IIQQII"}
_OLE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"  # il contenitore di un .msi
_SCRIPT = ("$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding $false; "
           "$s = Get-AuthenticodeSignature -LiteralPath $env:AVT_CODESIGN_FILE; $c = $s.SignerCertificate; "
           "[pscustomobject]@{status = [string]$s.Status; signer = $(if ($c) { $c.Subject } else { $null }); "
           "timestamped = [bool]$s.TimeStamperCertificate} | ConvertTo-Json -Compress")
_REFUSED = {"HashMismatch": "il file è cambiato dopo la firma",
            "NotTrusted": "il certificato non è di un'autorità riconosciuta da questo sistema",
            "UnknownError": "Windows non la accetta: certificato di prova, scaduto senza marca temporale o catena "
                            "incompleta",
            "NotSigned": "Windows non la riconosce come firma"}
_UNJUDGED = {"NotSupportedFileFormat", "Incompatible"}
_STATUS = {"SIGNATURE_MISSING": "fail", "CODESIGN_INVALID": "fail", "CODESIGN_OTHER_SIGNER": "fail",
           "TOOL_ERROR": "error", "TOOL_TIMEOUT": "error", "CODESIGN_NOT_VERIFIED": "not_run",
           "TOOL_NOT_INSTALLED": "not_run", "FORMAT_UNSUPPORTED": "not_run"}


class _Broken(Exception):
    """La firma dichiarata dal file non si può leggere: nessun sistema la accetterebbe."""


class _Unsupported(Exception):
    pass


def current_system() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def desktop_section(root: Path, key: str, systems: tuple[str, ...]) -> dict:
    """`desktop.<key>` di project.yaml: una mappa sistema -> valore, `{}` se manca."""
    desktop = flows.load_project_or_empty(root).get("desktop")
    if desktop is None:
        return {}
    if not isinstance(desktop, dict) or not set(desktop) <= {"signer", "installer"}:
        raise AvtError("CONFIG_INVALID", "desktop ammette solo signer e installer")
    raw = desktop.get(key)
    if raw is None:
        return {}
    if not isinstance(raw, dict) or not set(raw) <= set(systems):
        raise AvtError("CONFIG_INVALID", f"desktop.{key} deve essere una mappa con {', '.join(systems)}")
    return raw


# ---------------------------------------------------------------- lettura del file

def _bytes(handle, offset: int, size: int, end: int) -> bytes:
    """`size` byte da `offset`, tutti prima di `end`."""
    if offset + size > end:
        raise ValueError("il file finisce prima di quanto dichiara")
    handle.seek(offset)
    data = handle.read(size)
    if len(data) != size:
        raise ValueError("il file finisce prima di quanto dichiara")
    return data


def _der_size(handle, offset: int, end: int) -> int:
    """Byte della sequenza DER che comincia a `offset`, tutti prima di `end`."""
    head = _bytes(handle, offset, 2, end)
    if head[0] != 0x30:
        raise ValueError
    width = max(0, head[1] - 0x80)
    if head[1] == 0x80 or width > 4:
        raise ValueError
    size = 2 + width + (int.from_bytes(_bytes(handle, offset + 2, width, end), "big") if width else head[1])
    if offset + size > end:
        raise ValueError
    return size


def _pe_signed(handle, size: int) -> tuple[bool, int]:
    """(firmato, byte nella tabella dei certificati che la firma non copre)."""
    start = struct.unpack("<I", _bytes(handle, 0x3C, 4, size))[0]
    header = _bytes(handle, start, 4, size)
    if header[:2] in (b"NE", b"LE", b"LX"):
        raise _Unsupported
    if header != b"PE\0\0":
        raise ValueError("manca l'intestazione PE")
    optional_size = struct.unpack("<H", _bytes(handle, start + 20, 2, size))[0]
    top = start + 24 + optional_size
    optional = _bytes(handle, start + 24, optional_size, size)
    base = {b"\x0b\x01": 96, b"\x0b\x02": 112}.get(optional[:2])
    if base is None or len(optional) < base:
        raise ValueError("intestazione opzionale sconosciuta")
    if struct.unpack_from("<I", optional, base - 4)[0] <= 4:
        return False, 0  # la tabella dei certificati è la quinta voce
    if len(optional) < base + 40:
        raise ValueError("intestazione opzionale più corta di quanto dichiara")
    offset, length = struct.unpack_from("<II", optional, base + 32)  # un offset nel file, non un RVA
    if not offset and not length:
        return False, 0
    end = offset + length
    if offset < top or not length or end > size:
        raise _Broken("la tabella dei certificati non sta nel file")
    signed, loose = False, 0
    for _ in range(_MAX_CERTIFICATES):
        if offset >= end:
            return signed, loose
        try:
            declared, _, kind = struct.unpack("<IHH", _bytes(handle, offset, 8, end))
            after = offset + declared
            if declared < 8 or after > end:
                raise ValueError
            covered = 0
            if kind == _PKCS7:
                covered = _der_size(handle, offset + 8, after)
                signed = True
            rest = declared - 8 - covered
            # fino a 7 zeri portano la voce a un multiplo di 8
            loose += rest if rest > 7 or any(_bytes(handle, after - rest, rest, end)) else 0
        except ValueError:
            if signed:  # dopo una firma leggibile il resto non è una voce: Windows lo ignora, qui si conta
                return True, loose + end - offset
            raise _Broken("la tabella dei certificati è troncata o rovinata") from None
        offset += -(-declared // 8) * 8
    if signed:
        return True, loose + max(0, end - offset)
    raise _Broken(f"oltre {_MAX_CERTIFICATES} certificati")


def _check_name(handle, start: int, end: int) -> None:
    """L'identificativo del CodeDirectory tra `start` e `end`: codesign lo stampa così com'è."""
    at = start + struct.unpack(">I", _bytes(handle, start + 20, 4, end))[0]
    name, stop, _ = _bytes(handle, at, min(_MAX_NAME, max(0, end - at)), end).partition(b"\0")
    if not stop:
        raise ValueError
    try:
        if not name.decode("utf-8").isprintable():
            raise ValueError
    except ValueError:
        raise _Broken("l'identificativo contiene caratteri non stampabili") from None


def _cms_signed(handle, start: int, size: int) -> bool:
    """`True` se il blocco della firma contiene una firma CMS non vuota: senza, è «ad hoc»."""
    end = start + size
    magic, length, count = struct.unpack(">III", _bytes(handle, start, 12, end))
    if magic != 0xFADE0CC0 or length > size or count > _MAX_BLOBS:
        raise ValueError
    index, signed = _bytes(handle, start + 12, 8 * count, start + length), False
    for kind, offset in struct.iter_unpack(">II", index):
        magic, blob = struct.unpack(">II", _bytes(handle, start + offset, 8, start + length))
        if blob < 8 or offset + blob > length or (kind == 0x10000 and magic != 0xFADE0B01):
            raise ValueError
        if magic == 0xFADE0C02:
            _check_name(handle, start + offset, start + offset + blob)
        signed |= kind == 0x10000 and blob > 8
    return signed


def _macho_signed(handle, start: int, size: int) -> tuple[str, bool]:
    """(architettura, firmata) del Mach-O tra `start` e `start + size`."""
    end = start + size
    order, head = _THIN.get(_bytes(handle, start, 4, end), (None, 0))
    if order is None:
        raise ValueError("un'architettura non è un Mach-O")
    cpu, _, _, count, length = struct.unpack(order + "IIIII", _bytes(handle, start + 4, 20, end))
    name = _CPUS.get(cpu, f"cpu {cpu:#x}")
    if length > _MAX_COMMANDS or count > length // 8:
        raise ValueError("comandi di caricamento fuori misura")
    commands, at = _bytes(handle, start + head, length, end), 0
    for _ in range(count):
        if at + 8 > length:
            raise ValueError("comandi di caricamento troncati")
        command, width = struct.unpack_from(order + "II", commands, at)
        if width < 8 or at + width > length:
            raise ValueError("comando di caricamento rovinato")
        if command == 0x1D:
            if width < 16:
                raise _Broken(f"{name}: comando della firma rovinato")
            offset, block = struct.unpack_from(order + "II", commands, at + 8)
            try:
                if offset + block > size:
                    raise ValueError
                return name, _cms_signed(handle, start + offset, block)
            except ValueError:
                raise _Broken(f"{name}: il blocco della firma è troncato o rovinato") from None
        at += width
    return name, False


def _fat_unsigned(handle, size: int, layout: str) -> list[str]:
    count, width = struct.unpack(">I", _bytes(handle, 4, 4, size))[0], struct.calcsize(layout)
    if count > _MAX_ARCHS:
        raise _Unsupported
    table, out = _bytes(handle, 8, count * width, size), []
    if not count:
        raise ValueError("nessuna architettura")
    for _, _, offset, length, *_ in struct.iter_unpack(layout, table):
        if offset < 8 + len(table) or offset + length > size:
            raise ValueError("un'architettura è fuori dal file")
        name, signed = _macho_signed(handle, offset, length)
        out += [] if signed else [name]
    return out


def _read(path: Path) -> tuple[str, bool | None, str, int]:
    """(formato, firma presente, che cosa non è firmato, byte che la firma non copre); presenza `None` se il
    formato non la dice."""
    with open(path, "rb") as handle:
        size = os.fstat(handle.fileno()).st_size
        magic = handle.read(8)
        if magic[:2] == b"MZ":
            signed, loose = _pe_signed(handle, size)
            return "pe", signed, "", loose
        if magic[:4] in _THIN:
            return "macho", _macho_signed(handle, 0, size)[1], "", 0
        if magic[:4] in _FAT:
            unsigned = _fat_unsigned(handle, size, _FAT[magic[:4]])
            return "macho", not unsigned, ", ".join(unsigned), 0
        if magic == _OLE and path.suffix.lower() == ".msi":
            return "msi", None, "", 0
    raise _Unsupported


def _main_program(root: Path, app: Path) -> Path:
    """Il programma principale di un pacchetto `.app`, dal suo `Info.plist`."""
    base = app.relative_to(root).as_posix()
    plist = inputs.resolve(root, f"{base}/Contents/Info.plist", kind="file", label="Info.plist",
                           missing_code="INPUT_NOT_FOUND")[1]
    with open(plist, "rb") as handle:
        raw = handle.read(_MAX_PLIST + 1)
    if len(raw) > _MAX_PLIST:
        raise AvtError("INPUT_TOO_LARGE", f"Info.plist supera {_MAX_PLIST} byte", status="fail")
    try:
        name = plistlib.loads(raw)["CFBundleExecutable"]
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError, RecursionError, MemoryError,
            struct.error, ExpatError):
        name = None
    if not isinstance(name, str) or not name.isprintable() or name in ("", ".", "..") or set(name) & set("/\\"):
        raise AvtError("INPUT_INVALID", "Info.plist non dice qual è il programma (CFBundleExecutable)", status="fail")
    return inputs.resolve(root, f"{base}/Contents/MacOS/{name}", kind="file", label="programma",
                          missing_code="INPUT_NOT_FOUND")[1]


# ---------------------------------------------------------------- che cosa dice il sistema

def _tool_fault(run: tools.ToolRun, name: str) -> Detail:
    found = pkgtools.broken(run, name, None, TIMEOUT_S)
    if found is not None and found.code != "REGISTRY_UNREACHABLE":
        return found
    return Detail("TOOL_ERROR", "error", f"{name} non ha dato una risposta leggibile: "
                                         f"{pkgtools.tail(run) or 'nessun messaggio'}")


def _signer_detail(found: str | None, expected: str) -> list[Detail]:
    if found == expected:
        return []
    return [Detail("CODESIGN_OTHER_SIGNER", "error",
                   f"la firma è valida ma di un altro: {_show(found) or 'nessun nome'}; atteso {_show(expected)}")]


def _show(text: str | None) -> str:
    return clip(redact(text[:2000]), 300) if text else ""


def _no_timestamp() -> Detail:
    return Detail("CODESIGN_NO_TIMESTAMP", "warning", "firma senza marca temporale: smette di valere quando scade il "
                                                      "certificato")


def _on_windows(root: Path, path: Path, expected: str, extra: dict) -> list[Detail]:
    folder = os.environ.get("SystemRoot", r"C:\Windows")
    program = os.path.join(folder, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")
    # il percorso passa dall'ambiente, così il nome del file non diventa codice; `PSModulePath` ereditato da
    # PowerShell 7 fa caricare il modulo sbagliato
    run = tools.run([program, "-NoProfile", "-NonInteractive", "-Command", _SCRIPT], root, TIMEOUT_S,
                    {"AVT_CODESIGN_FILE": str(path), "PSModulePath": None})
    try:
        answer = json.loads(run.stdout) if run.returncode == 0 else None
    except (ValueError, RecursionError):
        answer = None
    if isinstance(answer, dict) and answer.get("signer") == {}:  # il «niente» di PowerShell 5.1
        answer["signer"] = None
    if (not isinstance(answer, dict) or set(answer) != {"status", "signer", "timestamped"}
            or not isinstance(answer["signer"], (str, type(None))) or not isinstance(answer["timestamped"], bool)):
        return [_tool_fault(run, "Get-AuthenticodeSignature")]
    status, signer = answer["status"], answer["signer"]
    extra["signer"] = _show(signer) or None
    if status == "NotSigned" and extra["signature_present"] is None:
        extra.update(signature_present=False, signature_valid=False)
        return [Detail("SIGNATURE_MISSING", "error", "il file non è firmato")]
    if status == "Valid":
        extra.update(signature_present=True, signature_valid=True)
        return _signer_detail(signer, expected) + ([] if answer["timestamped"] else [_no_timestamp()])
    if status in _UNJUDGED:
        return [Detail("CODESIGN_NOT_VERIFIED", "warning", f"Windows non sa controllare questa firma ({status})")]
    if status not in _REFUSED:
        return [_tool_fault(run, "Get-AuthenticodeSignature")]
    extra.update(signature_present=extra["signature_present"] or (True if signer else None), signature_valid=False)
    return [Detail("CODESIGN_INVALID", "error", f"firma non valida ({status}): {_REFUSED[status]}")]


def _requirement(signer: str) -> str:
    """Un certificato con quel nome, rilasciato da Apple: il nome da solo può stare anche in uno fatto in casa."""
    name = signer.replace("\\", "\\\\").replace('"', '\\"')
    return f'anchor apple generic and certificate leaf[subject.CN] = "{name}"'


def _on_macos(root: Path, path: Path, expected: str, extra: dict) -> list[Detail]:
    def codesign(*options: str) -> tools.ToolRun:
        return tools.run(["/usr/bin/codesign", *options, str(path)], root, TIMEOUT_S)

    run = codesign("--verify", "--deep", "--strict", "--verbose=2")
    ours = codesign("--verify", f"-R={_requirement(expected)}") if run.returncode == 0 else run
    if ours.returncode == 1:
        extra["signature_valid"] = False
        return [Detail("CODESIGN_INVALID", "error", f"codesign rifiuta la firma: {pkgtools.tail(ours)}")]
    if ours.returncode not in (0, 3) or run.returncode != 0:
        return [_tool_fault(ours, "codesign")]
    run = codesign("--display", "--verbose=2")
    shown = [line.partition("=") for line in pkgtools.text_of(run).splitlines()[:1000]]
    signer = next((value for key, _, value in shown if key == "Authority"), None)  # solo da mostrare
    extra.update(signer=_show(signer) or None, signature_valid=True)
    if ours.returncode == 3:
        return [Detail("CODESIGN_OTHER_SIGNER", "error", f"la firma è integra ma il certificato non è quello di Apple per "
                                                         f"{_show(expected)}: {_show(signer) or 'nessun nome'}")]
    if run.returncode != 0:
        return [_tool_fault(run, "codesign")]
    extra["signer"] = _show(expected)
    details = [] if any(key == "Timestamp" for key, _, _ in shown) else [_no_timestamp()]
    if path.suffix != ".app":
        return [*details, Detail("GATEKEEPER_NOT_CHECKED", "warning", "spctl giudica solo un pacchetto .app: la "
                                                                      "notarizzazione di questo file non è controllata")]
    run = tools.run(["/usr/sbin/spctl", "--assess", "--type", "execute", "--verbose=2", str(path)], root, TIMEOUT_S)
    if run.returncode == 3:
        extra["signature_valid"] = False
        return [Detail("CODESIGN_INVALID", "error", "Gatekeeper rifiuta l'app, di solito perché non è notarizzata: "
                                                    f"{pkgtools.tail(run)}")]
    return details if run.returncode == 0 else [_tool_fault(run, "spctl")]


_SYSTEMS = {"windows": ("Windows", _on_windows), "macos": ("macOS", _on_macos)}


def _expected_signer(root: Path, system: str) -> str:
    signer = desktop_section(root, "signer", SIGNER_SYSTEMS).get(system)
    if (not isinstance(signer, str) or not 3 <= len(signer) <= 1000 or not signer.isprintable() or "*" in signer
            or signer != signer.strip()):
        raise AvtError("CONFIG_INVALID", f"desktop.signer.{system} in project.yaml: serve il nome intero di chi deve "
                                         "aver firmato, senza caratteri jolly")
    return signer


def _identity(path: Path) -> tuple:
    info = os.stat(path)
    return info.st_size, info.st_mtime_ns, info.st_ino


def check(root: Path, file_arg: str) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, extra) di `file_arg`: un programma, un `.msi` o un pacchetto `.app`. In `extra`,
    `signature_present` e `signature_valid` sono separati e valgono `None` quando non si sa."""
    root, path = inputs.resolve(Path(root), file_arg, kind="any", label="--file", missing_code="INPUT_NOT_FOUND")
    extra: dict = {"format": None, "platform": None, "signature_present": None, "signature_valid": None,
                   "signer": None}
    try:
        program = path
        if path.is_dir():
            if path.suffix != ".app":
                raise AvtError("INPUT_INVALID", "--file: serve un file o un pacchetto .app", status="fail")
            program = _main_program(root, path)
        if not program.relative_to(root).as_posix().isprintable():
            raise AvtError("INPUT_INVALID", "--file: il nome contiene caratteri non stampabili", status="fail")
        before = _identity(program)
        details = _check(root, path, program, extra)
        if _identity(program) != before:
            raise AvtError("INPUT_UNREADABLE", f"{clip(file_arg)} è cambiato durante il controllo: ripeti a "
                                               "compilazione finita", status="fail")
    except OSError as exc:
        raise AvtError("INPUT_UNREADABLE", f"--file illeggibile: {clip(file_arg)} ({exc.strerror})",
                       status="fail") from None
    return next((_STATUS[d.code] for d in details if d.code in _STATUS), "pass"), details, extra


def _check(root: Path, path: Path, program: Path, extra: dict) -> list[Detail]:
    try:
        extra["format"], present, unsigned, loose = _read(program)
    except _Unsupported:
        return [Detail("FORMAT_UNSUPPORTED", "warning", "non è un programma Windows (PE), un .msi o un Mach-O: firma non "
                                                        "controllata")]
    except _Broken as exc:
        extra.update(signature_present=True, signature_valid=False)
        return [Detail("CODESIGN_INVALID", "error", f"il file dichiara una firma che non si può leggere: {exc}")]
    except ValueError as exc:
        raise AvtError("INPUT_INVALID", f"--file rovinato: {exc}", status="fail") from None
    system = "macos" if extra["format"] == "macho" else "windows"
    label, verify = _SYSTEMS[system]
    extra.update(platform=system, signature_present=present)
    if present is False:
        extra["signature_valid"] = False
        return [Detail("SIGNATURE_MISSING", "error", "nessuna firma con un firmatario nel file"
                                                     f"{f' per {unsigned}' if unsigned else ''}")]
    expected = _expected_signer(root, system)
    notes = [Detail("CODESIGN_EXTRA_DATA", "warning", f"{loose} byte nella tabella dei certificati fuori dalla firma: si "
                    "possono cambiare senza romperla. Verifica chi li ha messi")] if loose else []
    if current_system() != system:
        known = "la firma c'è, ma" if present else "se la firma c'è e"
        return [Detail("CODESIGN_NOT_VERIFIED", "warning", f"{known} se è valida, e di chi, lo dice solo {label}: ripeti "
                                                           "il controllo là"), *notes]
    return verify(root, path, expected, extra) + notes
