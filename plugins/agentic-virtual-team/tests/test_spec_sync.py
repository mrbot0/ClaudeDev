"""La specifica e il codice devono dire le stesse cose: codici, parametri, script, prefissi."""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from avt import defaults, ids

PLUGIN = Path(__file__).resolve().parents[1]
SPECS = PLUGIN.parents[1] / "docs" / "specs"
MAIN = SPECS / "2026-10-17-software-engineering-team-design.md"
FORMATS = SPECS / "agentic-virtual-team" / "00-formati-e-configurazione.md"
CODE = re.compile(r"[A-Z][A-Z0-9_]+")

pytestmark = pytest.mark.skipif(not SPECS.is_dir(), reason="specifica non distribuita con il plugin")


def _spec_text() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(SPECS.rglob("*.md")))


def _section(path: Path, start: str, end: str) -> str:
    text = path.read_text(encoding="utf-8")
    begin = text.index(f"\n{start}")
    return text[begin:text.index(f"\n{end}", begin)]


def _emitted_codes() -> dict[str, str]:
    found: dict[str, str] = {}
    for base in ("lib", "skills"):
        for path in sorted((PLUGIN / base).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call) or not node.args:
                    continue
                name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                first = node.args[0]
                if (name in ("Detail", "AvtError") and isinstance(first, ast.Constant)
                        and isinstance(first.value, str) and CODE.fullmatch(first.value)):
                    found.setdefault(first.value, path.name)
    return found


def test_every_code_is_documented():
    codes = _emitted_codes()
    assert len(codes) > 200, "estrazione dei codici rotta"
    documented = {code for span in re.findall(r"`([^`\n]+)`", _spec_text()) for code in CODE.findall(span)}
    missing = [f"{code} ({where})" for code, where in sorted(codes.items()) if code not in documented]
    assert not missing, "codici assenti dalla specifica: " + ", ".join(missing)


def test_parameters_match_defaults():
    rows = dict(re.findall(r"^\| `([^`]+)` \| ([^|]+?) \|", _section(FORMATS, "### 12.2", "### 12.3"), re.M))
    params = defaults.DEFAULT_PARAMETERS
    wildcards = tuple(key[:-1] for key in rows if key.endswith(".*"))
    assert [k for k in params if k not in rows and not k.startswith(wildcards)] == []
    assert [k for k in rows if k not in params and not k.endswith(".*")] == []
    different = []
    for key, cell in rows.items():
        if key.endswith(".*") or isinstance(params[key], (list, dict)):
            continue
        value, shown = params[key], cell.split(" ")[0]
        same = float(shown) == value if isinstance(value, (int, float)) else shown == value
        if not same:
            different.append(f"{key}: specifica {shown}, codice {value}")
    assert not different


def test_every_script_is_documented():
    spec = _spec_text()
    scripts = sorted((PLUGIN / "skills").glob("*/scripts/*.py"))
    assert scripts
    assert [p.name for p in scripts if not re.search(rf"(?<![\w-]){re.escape(p.name)}", spec)] == []


def test_every_id_prefix_is_documented():
    section = _section(FORMATS, "### 1.2", "### 1.3")
    prefixes = set(ids.PROJECT_PREFIXES) | set(ids.GENERAL_PREFIXES)
    assert sorted(p for p in prefixes if not re.search(rf"`{p}\b", section)) == []


def test_version_and_gaps():
    text = MAIN.read_text(encoding="utf-8")
    assert "**Versione:** 5.0.0" in text
    register = text[text.index("\n### 15.5"):text.index("\n## 16.")]
    assert [f"G{n}" for n in range(1, 26) if not re.search(rf"^\| G{n} \|", register, re.M)] == []
