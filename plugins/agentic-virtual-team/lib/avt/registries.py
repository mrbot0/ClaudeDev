"""`registry-check.py`: ultima versione stabile di un pacchetto, dal suo registro pubblico (P3).

Escono dal computer solo il registro scelto e il nome del pacchetto, verso gli host scritti qui, in
HTTPS e senza seguire reindirizzamenti. Un nome non trovato, una risposta che non si legge o una rete
assente danno `not_run`: mai una versione presunta. Quali nomi possono uscire lo decide
`pkgorigin`."""

import json
import re
import xml.etree.ElementTree as ElementTree
import zlib
from pathlib import Path

from avt import clock, deps, httpget, pkgorigin, versions
from avt.errors import AvtError
from avt.redact import redact
from avt.result import Detail
from avt.text import clip

ECOSYSTEMS = ("pypi", "npm", "crates", "go", "nuget", "maven")
MAX_UNPACKED_BYTES = 8 * 1024 * 1024
MAX_NAME_CHARS = 214
MAX_NUGET_PAGES = 5
_NUGET = "https://api.nuget.org/v3/registration5-gz-semver2/"
_PART = r"[A-Za-z0-9_-][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*"
_NAMES = {
    "pypi": re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?"),
    "npm": re.compile(r"(?:@[A-Za-z0-9~-][A-Za-z0-9._~-]*/)?[A-Za-z0-9~-][A-Za-z0-9._~-]*"),
    "crates": re.compile(r"[A-Za-z][A-Za-z0-9_-]*"),
    "go": re.compile(r"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+(?:/[A-Za-z0-9_~-][A-Za-z0-9._~-]*)*"),
    "nuget": re.compile(_PART),
    "maven": re.compile(rf"{_PART}:{_PART}"),
}


# ---------------------------------------------------------------- richieste
def invalid(message: str) -> AvtError:
    return AvtError("RESPONSE_INVALID", message, status="not_run")


def ask(url: str, missing: AvtError) -> tuple[bytes, bool]:
    """(corpo, è troncato) di `GET url`. 404 e 410 sollevano `missing`; ogni altra risposta diversa
    da 200, i reindirizzamenti e gli errori di rete danno `REGISTRY_UNREACHABLE`."""
    host = url.split("/")[2]
    try:
        answer = httpget.get(url, {"User-Agent": "avt-registry-check"})
    except httpget.RequestFailed as exc:
        raise AvtError("REGISTRY_UNREACHABLE", f"{host} non risponde: {clip(redact(str(exc)))}",
                       status="not_run") from exc
    if answer.status in (404, 410):
        raise missing
    if answer.status != 200:
        moved = " (reindirizzamento non seguito)" if 300 <= answer.status < 400 else ""
        raise AvtError("REGISTRY_UNREACHABLE", f"{host} ha risposto {answer.status}{moved}",
                       status="not_run")
    return answer.body, answer.truncated


def read_json(body: bytes, truncated: bool = False, keys: tuple[str, ...] = ()):
    """Il valore JSON di `body`. Una risposta troncata vale solo se è un oggetto con tutte le `keys`
    già complete: si tengono i membri interi letti prima del taglio."""
    try:
        text = body.decode("utf-8", errors="ignore" if truncated else "strict")
        if not truncated:
            return json.loads(text)
        decoder, found, at = json.JSONDecoder(), {}, text.index("{") + 1
        while not all(key in found for key in keys):
            name, at = decoder.raw_decode(text, _skip(text, at, ","))
            found[name], at = decoder.raw_decode(text, _skip(text, at, ":"))
        return found
    except (ValueError, RecursionError, TypeError):
        raise invalid("Risposta troncata o non leggibile: versione non verificata") from None


_BETWEEN = {mark: re.compile(rf"\s*{mark}?\s*") for mark in ",:"}


def _skip(text: str, at: int, mark: str) -> int:
    return _BETWEEN[mark].match(text, at).end()


def _part(data, key, kind):
    value = data.get(key) if isinstance(data, dict) else None
    if not isinstance(value, kind):
        raise invalid(f"Risposta senza `{key}`: versione non verificata")
    return value


def _day(value) -> str | None:
    """La data di un orario ISO 8601 del registro."""
    match = re.match(r"\d{4}-\d{2}-\d{2}(?=T|$)", value, re.A) if isinstance(value, str) else None
    return match[0] if match else None


# ---------------------------------------------------------------- registri
# Ogni funzione ritorna (indirizzo, versione stabile o None, altri dati).
def _missing(package: str, where: str) -> AvtError:
    return AvtError("PACKAGE_NOT_FOUND",
                    f"{clip(package)} non esiste su {where}: controlla il nome lettera per lettera",
                    status="not_run")


def _stable(ecosystem: str, version) -> str | None:
    """`version` se è stabile, `None` se è di prova; illeggibile -> `RESPONSE_INVALID`."""
    if not isinstance(version, str) or versions.parse(ecosystem, version) is None:
        raise invalid(f"Versione non riconosciuta: {clip(version)}")
    return None if versions.is_prerelease(ecosystem, version) else version


def _pypi(package: str):
    url = f"https://pypi.org/pypi/{deps.normalize(package)}/json"
    data = read_json(*ask(url, _missing(package, "PyPI")), keys=("info",))
    info = _part(data, "info", dict)
    version = _stable("python", info.get("version"))
    files = data.get("urls")
    first = files[0] if isinstance(files, list) and files and isinstance(files[0], dict) else {}
    return url, None if info.get("yanked") is True else version, {
        "license": info.get("license_expression") or info.get("license"),
        "released": _day(first.get("upload_time_iso_8601"))}


def _npm(package: str):
    url = f"https://registry.npmjs.org/{package.replace('/', '%2F')}/latest"
    data = read_json(*ask(url, _missing(package, "npm")), keys=("version",))
    return url, _stable("npm", _part(data, "version", str)), {
        "license": data.get("license"), "deprecated": data.get("deprecated"),
        "latest": data["version"]}


def _crates(package: str):
    url = f"https://crates.io/api/v1/crates/{package}"
    data = read_json(*ask(url, _missing(package, "crates.io")), keys=("crate",))
    crate = _part(data, "crate", dict)
    if "max_stable_version" not in crate:
        raise invalid("Risposta senza `max_stable_version`: versione non verificata")
    version = crate["max_stable_version"]
    version = None if version is None else _stable("cargo", version)
    every = data.get("versions")
    row = next((v for v in every if isinstance(v, dict) and v.get("num") == version),
               {}) if isinstance(every, list) else {}
    return url, version, {"license": row.get("license"), "released": _day(row.get("created_at"))}


def _go(package: str):
    escaped = re.sub(r"[A-Z]", lambda m: "!" + m[0].lower(), package)
    url = f"https://proxy.golang.org/{escaped}/@latest"
    data = read_json(*ask(url, _missing(package, "proxy.golang.org")))
    return url, _stable("go", _part(data, "Version", str)), {"released": _day(data.get("Time"))}


_QUALIFIER = re.compile(r"(\d{1,18}(?:\.\d{1,18}){0,9})(?:[.-]?([A-Za-z]+)[.-]?\d{0,18})?", re.A)
_STABLE_WORDS = {"", "final", "release", "ga", "jre", "android"}
_TEST_WORDS = {"alpha", "a", "beta", "b", "milestone", "m", "rc", "cr", "snapshot", "ea", "pre",
               "preview", "dev"}


def _numbers(text: str) -> tuple[int, ...]:
    found = [int(n) for n in text.split(".")]
    while len(found) > 1 and not found[-1]:
        found.pop()
    return tuple(found)


def _maven(package: str):
    group, artifact = package.split(":")
    url = f"https://repo1.maven.org/maven2/{group.replace('.', '/')}/{artifact}/maven-metadata.xml"
    body, truncated = ask(url, _missing(package, "Maven Central"))
    try:
        text = body.decode("utf-8")
        if truncated or "<!DOCTYPE" in text or "<!ENTITY" in text:
            raise ValueError
        tree = ElementTree.fromstring(text)
        found = [v.text or "" for v in tree.iterfind("versioning/versions/version")]
        release = tree.findtext("versioning/release")
    except (ValueError, ElementTree.ParseError):
        raise invalid("Risposta troncata o non leggibile: versione non verificata") from None
    if not found:
        raise invalid("Risposta senza versioni: versione non verificata")
    stable, unknown = [], []
    for position, version in enumerate(found):
        match = _QUALIFIER.fullmatch(version)
        word = (match[2] or "").lower() if match else None
        if word in _STABLE_WORDS:
            stable.append((_numbers(match[1]), position, version))
        elif word not in _TEST_WORDS:
            numbers = re.match(r"\d{1,18}(?:\.\d{1,18}){0,9}", version, re.A)
            unknown.append((_numbers(numbers[0]) if numbers else (0,), position, version))
    if len({_dated(v) for v in stable}) > 1:
        # numeri (`2.20.0`) e date (`20030203`) non si confrontano: decide il registro
        chosen = next((v for v in stable if v[2] == release), None)
        if chosen is None:
            raise invalid("Versioni a data e a numero insieme, senza un rilascio indicato: leggi la "
                          "pagina del progetto")
        stable = [v for v in stable if _dated(v) == _dated(chosen)]
        unknown = [v for v in unknown if _dated(v) == _dated(chosen)]
        if max(stable)[0] != chosen[0]:
            raise invalid(f"Il registro indica {clip(release)}, ma c'è {clip(max(stable)[2])}: leggi "
                          "la pagina del progetto")
    best = max(stable, default=((-1,), 0, None))
    doubtful = max(unknown, default=((-2,), 0, None))
    if doubtful[0] > best[0]:  # potrebbe essere la stabile più recente: non si indovina
        raise invalid(f"Non so se {clip(doubtful[2])} è una versione stabile: leggi la pagina del "
                      "progetto")
    return url, best[2], {}


def _dated(version: tuple) -> bool:
    return version[0][0] >= 1000


def _unpacked(body: bytes, truncated: bool) -> bytes:
    if truncated or body[:2] != b"\x1f\x8b":
        return body
    try:
        reader = zlib.decompressobj(31)
        data = reader.decompress(body, MAX_UNPACKED_BYTES)
    except zlib.error:
        raise invalid("Risposta compressa non leggibile: versione non verificata") from None
    if not reader.eof:
        raise invalid(f"Risposta oltre {MAX_UNPACKED_BYTES} byte o incompleta: versione non "
                      "verificata")
    return data


def _nuget(package: str):
    base = f"{_NUGET}{package.lower()}/"
    url = f"{base}index.json"

    def read(address: str):
        body, truncated = ask(address, _missing(package, "NuGet"))
        return read_json(_unpacked(body, truncated), truncated, keys=("items",))

    pages, seen = _part(read(url), "items", list), False
    for page in list(reversed(pages))[:MAX_NUGET_PAGES]:  # dalla pagina con le versioni più alte
        items = page.get("items") if isinstance(page, dict) else None
        if items is None:
            address = _part(page, "@id", str)
            if not re.fullmatch(re.escape(base) + r"page/[A-Za-z0-9.+/-]+\.json", address):
                raise invalid("Pagina di versioni con un indirizzo non previsto: non richiesta")
            items = _part(read(address), "items", list)
        stable, seen = [], seen or bool(items)
        for item in items if isinstance(items, list) else [None]:
            entry = _part(item, "catalogEntry", dict)
            version = _part(entry, "version", str).split("+")[0]
            match = re.fullmatch(r"(\d{1,18}(?:\.\d{1,18}){0,3})(-[A-Za-z0-9.-]+)?", version, re.A)
            if match is None:
                raise invalid(f"Versione non riconosciuta: {clip(version)}")
            if entry.get("listed") is not False and not match[2]:
                stable.append((_numbers(match[1]), version, entry))
        if stable:
            _, version, entry = max(stable, key=lambda s: s[0])
            old = entry.get("deprecation")
            message = old.get("message") if isinstance(old, dict) else None
            return url, version, {
                "license": entry.get("licenseExpression"), "released": _day(entry.get("published")),
                "deprecated": message or "segnato come deprecato" if old else None}
    if len(pages) > MAX_NUGET_PAGES:
        raise invalid(f"Nessuna versione stabile nelle ultime {MAX_NUGET_PAGES} pagine: le altre non "
                      "sono state lette")
    if not seen:
        raise invalid("Risposta senza versioni: versione non verificata")
    return url, None, {}


_REGISTRIES = {"pypi": _pypi, "npm": _npm, "crates": _crates, "go": _go, "nuget": _nuget,
               "maven": _maven}


def check(root: Path, ecosystem: str, package: str, public: bool = False
          ) -> tuple[str, list[Detail], dict]:
    """(stato, rilievi, dati) di un pacchetto. `public`: chi chiama dichiara che il nome è
    pubblico. Solleva `AvtError` se non si è potuto verificare."""
    if len(package) > MAX_NAME_CHARS or not _NAMES[ecosystem].fullmatch(package):
        raise AvtError("ARGS_INVALID", f"Nome di pacchetto {ecosystem} non valido: {clip(package)}")
    reason, details = pkgorigin.refusal(root, ecosystem, package, public)
    if reason:
        raise AvtError("PRIVATE_REGISTRY", f"{clip(package)} non è stato cercato: {reason}",
                       status="not_run")
    url, version, more = _REGISTRIES[ecosystem](package)
    if more.get("deprecated") is True:
        more["deprecated"] = "segnato come deprecato nel registro"
    if isinstance(more.get("license"), dict):  # forma vecchia di npm
        more["license"] = more["license"].get("type")
    texts = {k: clip(redact(more[k][:10_000])) if isinstance(more.get(k), str) and more[k] else None
             for k in ("license", "deprecated")}
    if version is None:
        details.append(Detail("NO_STABLE_VERSION", "error", f"{clip(package)}: " + (
            f"l'etichetta latest è una versione di prova ({clip(more['latest'])})" if ecosystem == "npm"
            else "solo versioni di prova o ritirate")))
    if texts["deprecated"]:
        details.append(Detail("PACKAGE_DEPRECATED", "warning",
                              f"{clip(package)}: {texts['deprecated']}"))
    return "fail" if version is None else "pass", details, {
        "ecosystem": ecosystem, "package": package, "latest_stable": version,
        "released": more.get("released"), "license": texts["license"],
        "deprecated": bool(texts["deprecated"]), "checked": clock.now().date().isoformat(),
        "source_url": url}
