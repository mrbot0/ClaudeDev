"""JSON con commenti e virgole finali (`tsconfig.json`, `devcontainer.json`)."""

import json
import re

# testi (anche non chiusi: nessuna posizione si rilegge), commenti e virgole prima di una chiusura
_TOKEN = re.compile(r'"(?:[^"\\\n]|\\.)*"?|//[^\n]*|/\*(?:[^*]|\*(?!/))*(?:\*/)?')


def loads(text: str):
    """Il valore di un testo JSONC; `ValueError` o `RecursionError` se non è valido."""
    plain = _TOKEN.sub(lambda m: m[0] if m[0][0] == '"' else " ", text)
    out: list[str] = []
    comma = -1  # posto dell'ultima virgola, finché dopo ci sono solo spazi
    for part in re.findall(r'"(?:[^"\\\n]|\\.)*"?|\s+|.', plain, re.S):
        if part == ",":
            comma = len(out)
        elif part in "]}" and comma >= 0:
            out[comma] = ""
            comma = -1
        elif not part.isspace():
            comma = -1
        out.append(part)
    return json.loads("".join(out))
