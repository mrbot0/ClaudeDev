"""Cartelle di `.team-memory` che git non deve vedere.

`.team-memory` e versionata, ma alcuni file prodotti dagli strumenti (rapporti, risultati) possono
contenere dati dell'applicazione: la loro cartella ha un `.gitignore` che esclude tutto, se stesso
compreso."""
import os
from pathlib import Path

from avt.errors import AvtError
from avt.links import is_link
from avt.locking import create_exclusive
from avt.result import Detail
from avt.text import clip

_CONTENT = "*\n"


def ignored_folder(root: Path, folder: Path) -> list[Detail]:
    """Crea `folder` (dentro `root`) con un `.gitignore` che esclude tutto; da chiamare prima di
    scriverci. Un collegamento nel percorso o una cartella fuori dalla radice -> `CONFIG_INVALID`
    (`error`), senza scrivere nulla. Un `.gitignore` diverso resta com'e: si restituisce l'avviso
    `FOLDER_NOT_IGNORED`; altrimenti la lista e vuota."""
    root = Path(os.path.abspath(root))
    folder = Path(os.path.abspath(folder))
    if not folder.is_relative_to(root):
        raise AvtError("CONFIG_INVALID", f"Cartella fuori dal progetto: {clip(folder)}")
    current = root
    for part in folder.relative_to(root).parts:
        current = current / part
        if is_link(current):
            raise AvtError("CONFIG_INVALID", f"Collegamento non ammesso nel percorso: {clip(current)}")
    path = folder / ".gitignore"
    if is_link(path):
        same = False
    elif create_exclusive(path, _CONTENT):
        return []
    else:
        try:
            with open(path, "rb") as handle:
                same = handle.read(16).strip() == b"*"
        except OSError:
            same = False
    if same:
        return []
    shown = path.relative_to(root).as_posix()
    return [Detail("FOLDER_NOT_IGNORED", "warning", f"{shown} esiste con un altro contenuto: controlla che "
                   "git ignori la cartella, i suoi file possono contenere dati dell'applicazione", shown)]
