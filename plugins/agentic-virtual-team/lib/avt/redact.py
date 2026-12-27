"""Credenziali tolte da un testo che uno script mostra (uscita di un comando, messaggi dei test).

Si applica sempre prima di tagliare: un taglio a meta renderebbe il segreto irriconoscibile."""

import os
import re

_MIN_SECRET_CHARS = 6
_TOKEN = re.compile(r"\S+")
_AUTHORITY_END = re.compile(r"[/?#]")
_QUOTED = r""""[^"\\\n]*(?:\\.[^"\\\n]*)*"|'[^'\\\n]*(?:\\.[^'\\\n]*)*'"""
_PASSWORD = r"(?:password|passwd|passphrase|pwd)"
_SECRET = r"(?:secret|token|signature|(?<![a-z])sig|(?:api|access|private|account)[_-]?key)"
_ASSIGN = r"""[\w-]{0,30}["']?\s{0,3}[:=]\s{0,3}"""
# una password senza virgolette puo avere spazi: si copre fino a `;`, `&` o a fine riga
_PASSWORD_VALUE = re.compile(rf"(?i)({_PASSWORD}{_ASSIGN})(?:{_QUOTED}|[^;&\n]*)")
_SECRET_VALUE = re.compile(rf"(?i)({_SECRET}{_ASSIGN})(?:{_QUOTED}|[^\s;&,]*)")
_SQL_PASSWORD = re.compile(rf"(?i)((?:{_PASSWORD}|identified\s{{1,3}}by)\s{{1,3}})(?:{_QUOTED})")
_OPTION = re.compile(rf"(?i)(--?(?:{_PASSWORD}|{_SECRET})\s{{1,3}})\S+")
_BEARER = re.compile(r"(?i)((?:bearer|basic)\s{1,3})[\w.~+/=-]{8,}(?::[\w.~+/=-]+)*")
_PASSWORD_IS = re.compile(rf"(?i)({_PASSWORD}\s{{1,3}}is\s{{1,3}})\S+")
# italiano: "la password (per il portale) è X", "password X". Dopo queste forme viene spesso una
# parola comune ("è scaduta"): si copre solo cio che ha l'aspetto di una credenziale.
_ITALIAN = rf"(?:\b{_PASSWORD}|\bparola d['’]ordine)"
_IS = r"(?:è|é|\be(?:['’`]|\b)|\bsarà|\bdiventa)"
_VALUE_CHARS = r"[^\s,;:=()\[\]{}<>\"']"
# il valore finisce allo spazio: la punteggiatura in mezzo ne fa parte, quella in coda no
_TO_SPACE = r"(?:\S*[^\s,;:.()\"'])?"
_STRONG = (rf"(?:{_QUOTED}|[\"']?(?={_VALUE_CHARS}{{0,99}}\d)(?={_VALUE_CHARS}{{0,99}}[^\W\d_])"
           rf"{_VALUE_CHARS}{{6}}{_TO_SPACE}"
           r"|\d{4,}(?![\w/.-]))")
_PASSWORD_E = re.compile(
    rf"(?i)({_ITALIAN}(?:[ \t]{{1,3}}(?!{_IS}\s)[\w'’-]{{1,20}}){{0,5}}[ \t]{{0,3}}"
    rf"(?:{_IS}[ \t]{{0,3}}:?|:)[ \t]{{0,3}}){_STRONG}")
_PASSWORD_E_COLON = re.compile(rf"(?i)({_ITALIAN}[ \t]{{0,3}}(?:{_IS}[ \t]{{0,3}})?:[ \t]{{0,3}})(?:{_QUOTED}|\S+)")
# «password dell'utente: gatto»: con i due punti anche una parola comune è il valore
_PASSWORD_OF = re.compile(
    rf"(?i)({_ITALIAN}[ \t]{{1,3}}(?:d(?:i|el|ello|ella|ei|egli|elle)[ \t]{{1,3}}|dell['’][ \t]?|per[ \t]{{1,3}}|al[ \t]{{1,3}})"
    rf"[\w'’-]{{1,30}}(?:[ \t]{{1,3}}[\w'’-]{{1,30}}){{0,2}}[ \t]{{0,3}}:[ \t]{{0,3}})(?:{_QUOTED}|\S+)")
_PASSWORD_SPACE = re.compile(
    rf"((?i:{_ITALIAN})[ \t]{{1,3}})(?![=:])[\"']?(?:(?=[^\s/(]{{0,99}}[a-z])(?=[^\s/(]{{0,99}}[A-Z])(?=[^\s/(]{{0,99}}\d)"
    r"[^\s/().,;:]{8}|(?=[^\s/(]{0,99}[A-Za-z])(?=[^\s/(]{0,99}\d)(?=[^\s/(]{0,99}[!$%&*#@])"
    r"[^\s/(),;:]{6})" + _TO_SPACE)
_PIN = re.compile(r"(?i)(\bpin[ \t]{0,3}(?:[:=]|è|e['’`])[ \t]{0,3})\d{4,8}(?!\w)")
_XML = re.compile(rf"(?i)(<(?:{_PASSWORD}|{_SECRET})\b[^<>\n]{{0,100}}>)[^<]*")
_PRIVATE_KEY = re.compile(r"(-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----).*?(?=-----END|\Z)", re.S)
_AWS_KEY = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
_AWS_SECRET = re.compile(r"(?i)(secret_access_key\s{1,3})[^\s:=]\S*")
_NPM_AUTH = re.compile(rf"""(?i)(_auth["']?\s{{0,3}}[:=]\s{{0,3}})(?:{_QUOTED}|\S+)""")
# gettoni con una forma propria: si coprono anche senza un nome davanti
_KNOWN = re.compile(
    r"(?:"
    # JWT: il secondo pezzo è un altro JSON, o vuoto o lungo se è cifrato; `eyJ….txt` è un nome di file
    r"(?<![\w-])eyJ[\w-]{8,}\.(?:eyJ[\w-]{5,}|\.[\w-]{8,}|[\w-]{20,})(?:\.[\w-]*){0,3}"
    r"|(?<![A-Za-z0-9])(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,}|xox[abprs]-[\w-]{10,}|glpat-[\w-]{16,}"
    r"|npm_[A-Za-z0-9]{30,}|hf_[A-Za-z0-9]{30,}|AIza[\w-]{30,}|SG\.[\w-]{16,}\.[\w-]{16,})"
    r"|(?<![A-Za-z0-9])[sr]k_(?:live|test)_[A-Za-z0-9]{10,}"
    # `sk-` comincia anche nomi di classi CSS: serve una cifra e una maiuscola, o una serie lunga
    r"|(?<![\w-])sk-(?=[\w-]{0,200}\d)(?=[\w-]{0,200}(?:[A-Z]|[A-Za-z0-9]{20}))[\w-]{16,})"
    r"(?:[/+=~:][\w.~+/=:%-]*)?")  # attaccato al gettone: può esserne la coda
# un'intestazione, non la parola «cookie» in una frase: dopo i due punti c'è `nome=valore`
_COOKIE_NAME = r"(?=[\w.%$!~*-]{1,99}=(?!=))"
_COOKIE = re.compile(rf"""(?i)(\bcookie["']?\s{{0,3}}:[ \t]{{0,3}})(?:"{_COOKIE_NAME}[^"\n]*|'{_COOKIE_NAME}[^'\n]*"""
                     rf"|{_COOKIE_NAME}[^\n]*)")
_SESSION = re.compile(r"""(?i)((?:sess(?:ion)?_?id|\bconnect\.sid)["']?\s{0,3}[:=]\s{0,3}["']?)([\w%+/.=:~-]{8,})""")
_CODE_PATH = re.compile(r"[A-Za-z_]+(?:\.[A-Za-z_]\w*)+")
# opzioni corte: solo sulle righe dei programmi che le usano per la password
_CLIENT_LINE = re.compile(r"(?i)\b(?:mysql|mariadb|sqlcmd|bcp|osql)[^\n]*")
_SHORT_OPTION = re.compile(r"(?<!\S)(-p(?=\S)|-P\s{0,3})\S+")
_URL_PASSWORD = re.compile(r"\A[^\s:/]{1,30}://[^\s:/@]{0,200}:(\S+)@")
_SECRET_NAME = re.compile(
    r"(?i)pass|pwd|secret|token|credential|(?:api|access|private|account)_?key|database_url|dsn"
    r"|conn(?:ection)?_?str|__auth$")


def _hide_userinfo(match: re.Match) -> str:
    """Credenziali di un URL, anche con `@` o `/` non codificati o con l'URL troncato."""
    token = match.group()
    start = token.find("://")
    if start < 0:
        oracle = token.lower().find("jdbc:oracle:")  # jdbc:oracle:thin:utente/password@host
        slash, at = token.find("/", oracle), token.rfind("@")
        return f"{token[:slash + 1]}***{token[at:]}" if 0 <= oracle < slash < at else token
    start += 3
    at = token.rfind("@")
    if at >= start:
        return f"{token[:start]}***{token[at:]}"
    end = _AUTHORITY_END.search(token, start)
    authority = token[start:end.start() if end else len(token)]
    user, colon, rest = authority.partition(":")
    if colon and not authority.startswith("[") and not (rest.isdigit() and len(rest) <= 5):
        return f"{token[:start]}{user}:***"
    return token


def _hide_session(match: re.Match) -> str:
    """Un identificativo di sessione ha almeno una cifra; `req.session.id2` è codice."""
    value = match.group(2)
    call = match.string[match.end():match.end() + 1] == "("
    plain = not any(c.isdigit() for c in value) or _CODE_PATH.fullmatch(value)
    return match.group() if call or plain else match.group(1) + "***"


def redact(text: str) -> str:
    """`text` senza le credenziali riconoscibili: valori di variabili d'ambiente segrete, URL con
    utente e password, `password=...`, token, cookie, chiavi private. Costo lineare."""
    values = {v for k, v in os.environ.items()
              if len(v) >= _MIN_SECRET_CHARS and k.upper() not in ("PWD", "OLDPWD")
              and _SECRET_NAME.search(k)}
    for value in list(os.environ.values()):  # la password di un indirizzo, anche da sola
        found = _URL_PASSWORD.match(value)
        if found and len(found.group(1)) >= _MIN_SECRET_CHARS:
            values.add(found.group(1))
    for value in sorted(values, key=len, reverse=True):
        text = text.replace(value, "***")
    text = _PRIVATE_KEY.sub(r"\1***", text)
    text = _CLIENT_LINE.sub(lambda m: _SHORT_OPTION.sub(r"\1***", m.group()), text)
    text = _TOKEN.sub(_hide_userinfo, text)
    # prima gli schemi che riconoscono il valore intero, poi quelli italiani, che vanno a indizi
    for pattern in (_PASSWORD_VALUE, _SECRET_VALUE, _SQL_PASSWORD, _OPTION, _BEARER,
                    _PASSWORD_IS, _XML, _AWS_SECRET, _NPM_AUTH,
                    _PASSWORD_E, _PASSWORD_E_COLON, _PASSWORD_OF, _PASSWORD_SPACE, _PIN):
        text = pattern.sub(r"\1***", text)
    text = _AWS_KEY.sub("***", text)
    # per ultime le forme proprie: prima toglierebbero solo l'inizio di un valore più lungo, e la coda resterebbe
    return _KNOWN.sub("***", _SESSION.sub(_hide_session, _COOKIE.sub(r"\1***", text)))
