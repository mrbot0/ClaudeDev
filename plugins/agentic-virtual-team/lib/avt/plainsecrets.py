"""Segreti scritti in chiaro in pipeline e manifest: nei valori, negli script, nei commenti.

Regola chiusa. Un valore si giudica solo se il suo nome **finisce** con una parola da segreto (`DB_PASSWORD`,
`STRIPE_KEY`; non `TOKEN_URL`, `MAX_TOKENS`) e vale come riferimento solo se lo è per intero; un valore misto
si dichiara. Un rilievo ha la riga e il nome, mai il valore. Non è un cercatore di segreti completo: per
quello c'è gitleaks (`gitleaks-adapter.py`)."""
import re
from dataclasses import dataclass

import yaml

from avt.iacstructure import _SECRET_TEXT, _SETTINGS
from avt.yamldocs import pairs

# in fondo a un nome non cambiano ciò che contiene: `API_KEY_2`, `DB_PASSWORD_PROD`, `SECRET_KEY_BASE`
_TAIL = {"db", "value", "base", "prod", "production", "live", "staging", "test", "dev", "old", "new", "current", "previous"}
_SECRET_WORD = re.compile(r"\w*(?:passwords?|passwd|passphrases?|pwd|token|secret|apikeys?)|pass|pgpass|creds|credentials?")
# `key` da sola non dice nulla (`cache-key`, `topologyKey`, `projectKey`): è un segreto solo dopo una di queste
_KEYS = {"api", "access", "private", "secret", "encryption", "decryption", "signing", "signature", "hmac", "cipher", "aes",
         "rsa", "ssh", "gpg", "pgp", "deploy", "auth", "jwt", "session", "cookie", "master", "admin", "app", "service",
         "role", "account", "storage", "webhook", "license", "stripe", "sendgrid", "mailgun", "twilio", "openai",
         "anthropic", "datadog", "algolia"}
_IGNORED_VALUES = _SETTINGS | {"read", "write", "none", "inherit", "true", "false", "null"}
_FILE = re.compile(r"~/[\w.@/-]{1,300}|(?:~|\.{1,2})?/[\w.@/-]{0,300}\.\w{1,8}|/(?:run|var|etc|tmp|mnt|home)/[\w.@/-]{0,300}")
_TOKEN = re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}|\bgithub_pat_[A-Za-z0-9_]{60}|\bglpat-[\w-]{20}"
                    r"|\bxox[abprs]-[\w-]{10}|\bsk_live_[A-Za-z0-9]{16}|\bnpm_[A-Za-z0-9]{36}|\bAIza[\w-]{35}")
_URL = re.compile(r"""\b[a-z][a-z0-9+.-]{1,20}://[^/\s:@"']{0,100}:([^\s@"']{1,200})@""", re.I)
_REFERENCES = re.compile(rf"\$?\{{\{{[^}}\n]{{0,500}}(?:\}}\}})?|\$\((?:[^()\n]|\([^()\n]{{0,300}}\)){{0,500}}\)?"
                         rf"|\$\{{\w{{1,200}}(?::?[?#%/^,][^}}\n]{{0,200}})?\}}|\$[0-9@*?]|\$\[[^\]\n]{{0,500}}\]?|\$env:\w{{1,200}}"
                         r"|%[A-Z_][A-Z0-9_]{0,99}%|`[^`\n]{0,500}`?")
_BARE = re.compile(r"\$([A-Za-z_]\w{0,199})")
# nomi assegnati nel file: `x: 1`, `x=1`, `$x = 1`, `for x in`, `read x`
_DECLARED = re.compile(r"(?<![\w$])([A-Za-z_]\w{0,199})[\"']?[ \t]{0,3}[:=]|\$([A-Za-z_]\w{0,199})[ \t]{1,3}=[ \t]"
                       r"|\b(?:for|read)[ \t]{1,3}([A-Za-z_]\w{0,199})")
# riferimenti a un deposito di segreti: valgono solo se sono interi, il solo inizio lascia il dubbio
_STORE_START = re.compile(r"(?:op|vault|awssm|gcpsm|azkv|keyvault)[:+]|arn:[\w-]+:|projects/[^/\s]+/secrets/", re.I)
_STORE = re.compile(r"op://[^/\s]{1,200}/[^/\s]{1,200}/[^\s]{1,300}"
                    r"|(?:vault|awssm|gcpsm|azkv|keyvault)(?::|\+\w{1,20}:)(?://)?[\w.-]{1,200}(?:/[\w.-]{1,200}){0,20}[/#][\w.-]{1,200}"
                    r"|arn:[\w-]{1,20}:[\w-]{1,40}:[\w-]{0,40}:\d{0,12}:[\w+=,.@:/-]{1,500}"
                    r"|projects/[\w.:-]{1,100}/secrets/[\w-]{1,255}(?:/versions/\w{1,20})?", re.I)
_SCHEME = re.compile(r"(?:bearer|basic|token)\s+(?=\S)", re.I)
_FALLBACK = re.compile(r"\$\{\{[^}\n]{0,300}?\|\|\s{0,3}'([^'\n]{1,200})'")

_VALUE = (r"""\\?"[^"\\\n]{0,200}|'[^'\n]{0,200}|(?:\$\{\{[^}\n]{0,200}\}\}|\$\((?:[^()\n]|\([^()\n]{0,100}\)){0,200}\)"""
          r"""|\$\{[^{}\n]{0,200}\}|[^\s"'\\;&|,)}]){1,200}""")
_ASSIGN = re.compile(rf"""(?:(?<!\$\{{)(?<![\w.$])|(?<=\$env:))([A-Za-z_][\w.-]{{0,80}})(\\?["'])?(\s{{0,3}}[:=]\s{{0,3}})(?=({_VALUE}))""")
# riga di un file di configurazione dentro un manifest: lì `password: parola` non è prosa
_SETTING = re.compile(rf"""^[ \t-]{{0,100}}["']?([A-Za-z_][\w.-]{{0,80}})["']?[ \t]{{0,3}}[:=][ \t]{{0,3}}(?=({_VALUE}))""", re.M)
_OPTION = re.compile(rf"(?<![\w-])--?([A-Za-z][\w-]{{0,60}})[ \t]{{1,3}}(?=({_VALUE}))")
_DEFAULT = re.compile(r"\$\{(\w{1,80}):?[-=]([^}\n]{1,200})\}")
# `aws configure set nome valore`, `npm config set nome valore`
_CONFIG = re.compile(rf"\b(?:config|configure|npm)[ \t]{{1,3}}set[ \t]{{1,3}}(?:-[\w-]{{1,30}}[ \t]{{1,3}}){{0,3}}"
                     rf"([^\s=]{{1,200}})[ \t]{{1,3}}(?=({_VALUE}))")
_NAME = re.compile(r"(?:[a-z0-9][a-z0-9-]{0,62}/)?[a-z0-9][a-z0-9.-]{0,252}")  # di un oggetto di Kubernetes, anche `spazio/nome`
# nomi che dicono quale segreto si usa, con qualunque prefisso prima di un punto (`auth.existingSecret`)
_WHICH = {"secret", "existingsecret"}
_SOPS = re.compile(r"ENC\[AES256_GCM,[^\]\n]{1,100000}\]")  # cifrato da SOPS
_SEALED = re.compile(r"Ag[A-D][A-Za-z0-9+/=]{16,}")  # cifrato da Sealed Secrets: comincia con la lunghezza della chiave
_HEADER = re.compile(rf"""(?i)\bauthorization\\?["']?\s{{0,2}}[:=]\s{{0,2}}\\?["']?(?:bearer|basic|token)\s{{1,3}}(?=({_VALUE}))""")
# opzioni corte: solo dopo i programmi che le usano per la password
_LOGIN = re.compile(rf"\blogin\b[^\n]{{0,300}}?[ \t]-p[ \t=]?(?=({_VALUE}))|\bsshpass[ \t]{{1,3}}-p[ \t]?(?=({_VALUE}))"
                    rf"|\b(?:mysql|mysqldump|mariadb)\b[^\n]{{0,300}}?[ \t]-p(?=({_VALUE}))"
                    rf"|\bredis-cli\b[^\n]{{0,300}}?[ \t]-a[ \t]{{1,3}}(?=({_VALUE}))"
                    rf"|\b(?:echo|printf)[ \t]{{1,3}}(?=({_VALUE}))[^\n|]{{0,300}}\|[^\n]{{0,300}}--password-stdin"
                    rf"|\bsqlcmd\b[^\n]{{0,300}}?[ \t]-P[ \t]?(?=({_VALUE}))")
_CURL = re.compile(rf"\bcurl\b[^\n]{{0,300}}?[ \t](?:-u|--user)[ \t=]?(?=({_VALUE}))")


@dataclass(frozen=True, order=True)
class Found:
    line: int
    name: str
    sure: bool = True  # falso: il valore unisce testo e riferimenti, o può essere il nome di un segreto


def _secret_word(name: str) -> str:
    """La parola da segreto con cui finisce il nome, o vuoto."""
    # il primo finisce nel codice del browser, il secondo è la cartella corrente
    if name.upper().startswith("NEXT_PUBLIC_") or name in ("PWD", "OLDPWD"):
        return ""
    words = re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+", name[-200:])
    words = [w.lower() for w in words]
    while words and (words[-1] in _TAIL or words[-1].isdigit()):
        words.pop()
    if words and words[-1] in ("key", "keys"):
        return "key" if len(words) > 1 and words[-2] in _KEYS else ""
    return words[-1] if words and _SECRET_WORD.fullmatch(words[-1]) else ""


def names_secret(name: str) -> bool:
    return bool(_secret_word(name))


def declared(text: str) -> frozenset[str]:
    return frozenset(name for names in _DECLARED.findall(text) for name in names if name)


def literal(value: str, known: frozenset[str] = frozenset()) -> bool | None:
    """`True` se il valore è scritto per esteso, `False` se è vuoto o tutto un riferimento, `None` se è misto.
    `$nome` senza graffe è un riferimento se è tutto maiuscolo o tra i nomi dichiarati (`known`)."""
    value = value.strip().lstrip("\\").strip("\"'").strip()
    fallback = _FALLBACK.search(value)
    if fallback:
        return bool(re.search(r"\w", fallback.group(1)))
    default = _DEFAULT.fullmatch(value)
    if default:
        return literal(default.group(2), known)
    if _STORE.fullmatch(value) or _SOPS.fullmatch(value):
        return False
    if _STORE_START.match(value):
        return None
    rest = _REFERENCES.sub("", _SCHEME.sub("", value, count=1))
    rest = _BARE.sub(lambda m: "" if m.group(1).isupper() or m.group(1) in known else m.group(), rest)
    if not any(c.isalnum() for c in rest):
        return False
    return True if not re.search(r"[$%`<{]", value) else None


def judge(value: str, known: frozenset[str] = frozenset()) -> bool | None:
    """Come `literal`, per il valore di una chiave da segreto: numeri, `true`, percorsi di file non lo sono."""
    bare = value.strip().strip("\"'").strip()
    if bare.casefold() in _IGNORED_VALUES or bare.isdigit() or _FILE.fullmatch(bare):
        return False
    return literal(value, known)


def _verdict(name: str, value: str, known: frozenset[str], manifest: bool) -> bool | None:
    """Come `judge`, ma `CREDENTIALS: aws-prod`, `--secret=db-password`, e in un manifest `auth-secret: spazio/nome`
    o `secretKey: password`, di solito dicono quale segreto si usa: con un valore che può essere un nome il dubbio
    si dichiara."""
    found = judge(value, known)
    if found and _NAME.fullmatch(value.strip().lstrip("\\").strip("\"'")):
        word = _secret_word(name)
        last = re.sub(r"[-_]", "", name.rpartition(".")[2]).casefold()
        if word.startswith("cred") or last in _WHICH or manifest and (word == "secret" or last == "secretkey"):
            return None
    return found


def in_script(text: str, settings: bool = False, known: frozenset[str] = frozenset(), manifest: bool = False
              ) -> list[Found]:
    """Segreti scritti in un comando o in uno script, o con `settings` in un file di configurazione; le righe
    partono da zero."""
    text = text.replace("\\\n", "  ")
    out: list[tuple[int, str, bool | None]] = []

    def add(match: re.Match, name: str, value: str) -> None:
        verdict = _verdict(name, value, known, manifest)
        if verdict is not False:
            out.append((match.start(), name, verdict))

    for match in _ASSIGN.finditer(text):
        name, quote, sep, value = match.groups()
        if not names_secret(name):
            continue
        plain = value[0] not in "\"'\\"
        if ":" in sep and not quote and plain and not (len(value) >= 8 and re.search(r"\d", value)):
            continue  # prosa: `echo "token: assente"`
        if value.startswith("="):
            continue
        add(match, name, value)
    for match in _SETTING.finditer(text) if settings else ():
        if names_secret(match.group(1)):
            add(match, match.group(1), match.group(2))
    for match in _OPTION.finditer(text):
        # `docker build --secret id=x` dice dove sta
        if names_secret(match.group(1)) and not re.match(r"-|(?:id|type)=", match.group(2)):
            add(match, match.group(1), match.group(2))
    for match in _CONFIG.finditer(text):
        if names_secret(match.group(1)):
            add(match, match.group(1), match.group(2))
    for match in _DEFAULT.finditer(text):
        if names_secret(match.group(1)):
            add(match, match.group(1), match.group(2))
    for match in _HEADER.finditer(text):
        add(match, "Authorization", match.group(1))
    for match in _LOGIN.finditer(text):
        add(match, "password", next(g for g in match.groups() if g))
    for match in _CURL.finditer(text):
        user, colon, password = match.group(1).partition(":")
        if colon:
            add(match, "password", password)
    found, line, last = [], 0, 0
    for start, name, verdict in sorted(out, key=lambda item: item[0]):
        line, last = line + text.count("\n", last, start), start
        found.append(Found(line, name, verdict is True))
    return found


def in_raw(text: str, known: frozenset[str] = frozenset()) -> list[Found]:
    """Credenziali riconoscibili da sole, ovunque nel file: anche nei commenti."""
    found = []
    for pattern in (_SECRET_TEXT, _TOKEN, _URL):
        line, last = 1, 0
        for match in pattern.finditer(text):
            line, last = line + text.count("\n", last, match.start()), match.start()
            # `https://host:8080/a@b` ha una porta, non una password
            verdict = pattern is not _URL or (not re.match(r"\d{1,5}/", match.group(1)) and literal(match.group(1), known))
            if verdict is not False:
                found.append(Found(line, "credenziale", verdict is True))
    return found


def _text(node) -> str | None:
    if isinstance(node, yaml.ScalarNode) and node.tag not in ("tag:yaml.org,2002:bool", "tag:yaml.org,2002:null"):
        return node.value
    return None


def in_nodes(nodes: list[yaml.Node], known: frozenset[str] = frozenset(), manifest: bool = False) -> list[Found]:
    """Segreti nei valori e negli script dei documenti. Ogni coppia si guarda una volta, anche se il
    valore è un alias."""
    found: list[Found] = []
    scanned: set[int] = set()

    def value(name: str, node, line: int) -> None:
        text = _text(node)
        header = text is not None and _SCHEME.match(text) and re.search(r"(?i)auth(?:orization)?$", name)
        if text is not None and (names_secret(name) or header) and (
                verdict := _verdict(name, text, known, manifest)) is not False:
            found.append(Found(line, name, verdict is True))

    def script(node) -> None:
        text = _text(node)
        if text is None or id(node) in scanned:
            return
        scanned.add(id(node))
        first = node.start_mark.line + (2 if node.style in ("|", ">") else 1)
        found.extend(Found(first + f.line, f.name, f.sure) for f in in_script(text, known=known, manifest=manifest))

    def scripts(nodes) -> None:
        for child in nodes:
            if isinstance(child, yaml.SequenceNode) and id(child) not in scanned:
                scanned.add(id(child))
                for item, after in zip(child.value, [*child.value[1:], None]):
                    script(item)
                    option = re.fullmatch(r"--?([A-Za-z][\w-]{0,60})", _text(item) or "")
                    if option and not (_text(after) or "-").startswith("-"):  # `['--password', 'x']`
                        value(option.group(1), after, item.start_mark.line + 1)
                    if isinstance(item, yaml.SequenceNode):
                        scripts([item])
            else:
                script(child)

    scripts(nodes)
    sealed = {id(child) for mapping in pairs(nodes) for key, child in mapping.value
              if manifest and isinstance(key, yaml.ScalarNode) and key.value == "encryptedData"}
    for mapping in pairs(nodes):
        fields = {key.value: child for key, child in mapping.value if isinstance(key, yaml.ScalarNode)}
        for key, child in mapping.value:
            if not isinstance(key, yaml.ScalarNode):
                continue
            line = key.start_mark.line + 1
            if id(mapping) in sealed and _SEALED.fullmatch(_text(child) or ""):
                continue
            value(key.value, child, line)
            if isinstance(child, yaml.MappingNode):
                inner = {k.value: v for k, v in child.value if isinstance(k, yaml.ScalarNode)}
                for field in ("value", "default"):  # `X: {value: ...}`
                    if field in inner and "name" not in inner:
                        value(key.value, inner[field], inner[field].start_mark.line + 1)
                if key.value.casefold() in ("secrets", "passwords"):
                    for name, item in inner.items():
                        text = _text(item)
                        if text is not None and judge(text, known):
                            found.append(Found(item.start_mark.line + 1, name))
            scripts([child])
        name = _text(fields.get("name"))
        for field in ("value", "default"):  # `- name: X` e `value: ...`
            if name and field in fields:
                value(name, fields[field], fields[field].start_mark.line + 1)
    return found


def scan(text: str, nodes: list[yaml.Node], manifest: bool = False) -> list[Found]:
    """I rilievi di un file, uno per riga e nome; quelli certi vincono."""
    best: dict[tuple[int, str], Found] = {}
    known = declared(text)
    for item in in_raw(text, known) + in_nodes(nodes, known, manifest):
        key = (item.line, item.name)
        if key not in best or item.sure:
            best[key] = item
    return sorted(best.values())
