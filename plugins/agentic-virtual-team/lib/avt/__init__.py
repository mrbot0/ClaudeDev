"""Libreria degli script. Senza PyYAML nessuno script puo leggere la configurazione: lo si dice con
il contratto di uscita (`not_run`), non con un traceback che varrebbe `fail`."""
import importlib.util
import json
import sys
from pathlib import Path

__version__ = "0.1.0"

if importlib.util.find_spec("yaml") is None:
    _message = "Manca la libreria PyYAML per questo Python: python -m pip install PyYAML"
    print(json.dumps({"tool": Path(sys.argv[0]).stem, "version": __version__, "status": "not_run",
                      "summary": _message, "details": [{"code": "LIBRARY_MISSING", "severity": "error",
                                                        "message": _message, "where": sys.executable}],
                      "duration_ms": 0}))
    sys.exit(3)
