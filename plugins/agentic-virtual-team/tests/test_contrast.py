"""`contrast.py`: rapporto di contrasto WCAG 2.2 (1.4.3 e 1.4.11)."""
import json
import subprocess
import sys

import pytest

from avt import contrast

SCRIPT = "skills/review-accessibility/scripts/contrast.py"


def _codes(data):
    return [d["code"] for d in data["details"]]


def _pairs(root, data, name="coppie.yaml"):
    text = data if isinstance(data, str) else json.dumps(data)
    (root / name).write_text(text, encoding="utf-8")
    return name


def test_known_ratios():
    assert contrast.ratio("#000", "#fff") == pytest.approx(21)
    assert contrast.ratio("#fff", "#000") == contrast.ratio("#000", "#fff")
    assert contrast.ratio("#abc", "#aabbcc") == 1
    assert contrast.ratio("#777", "#fff") == pytest.approx(4.478, abs=0.001)
    assert contrast.ratio("rgb(118, 118, 118)", "#FFFFFF") == pytest.approx(4.542, abs=0.001)


@pytest.mark.parametrize("text,expected", [
    ("#0Fa", (0, 255, 170)), ("#102030", (16, 32, 48)), (" rgb(1,2,3) ", (1, 2, 3)),
    ("RGB( 255 0 7 )", (255, 0, 7))])
def test_colors_read(text, expected):
    assert contrast.parse_color(text) == expected


@pytest.mark.parametrize("text", [
    "", "#", "#ff", "#ffff", "#ffffff80", "#ggg", "fff", "white", "transparent", "currentColor",
    "rgba(0,0,0,.5)", "rgb(0,0,0,1)", "rgb(0 0 0 / 50%)", "rgb(256,0,0)", "rgb(10%,0%,0%)",
    "rgb(1.5,0,0)", "rgb(1,2 3)", "rgb(-1,0,0)", "rgb(٣,0,0)", "hsl(0 0% 0%)", "var(--x)",
    "oklch(0.5 0 0)", "#fff\n#000",
    pytest.param("rgb(" + " " * 200_000, id="spazi")])
def test_other_formats_are_unsupported(text):
    assert contrast.parse_color(text) is None


def test_ratio_is_not_rounded(project_root, run_script):
    # 4.4997...: a due decimali sembrerebbe 4.50
    close = min((contrast.ratio(f"rgb({r},{g},{b})", "#fff"), f"rgb({r},{g},{b})")
                for r in range(90, 150, 3) for g in range(100, 125) for b in range(80, 170, 5)
                if 4.495 <= contrast.ratio(f"rgb({r},{g},{b})", "#fff") < 4.5)
    low = max((contrast.ratio(f"rgb({r},{g},{b})", "#fff"), f"rgb({r},{g},{b})")
              for r in range(90, 150, 3) for g in range(100, 125) for b in range(80, 170, 5)
              if 4.495 <= contrast.ratio(f"rgb({r},{g},{b})", "#fff") < 4.5)
    for value, color in (close, low):
        code, data = run_script(SCRIPT, "--fg", color, "--bg", "#fff")
        assert (code, _codes(data)) == (1, ["CONTRAST_TOO_LOW"])
        assert data["results"][0]["ratio"] < 4.5 and "4.5:1" not in data["summary"]
        assert data["results"][0]["ratio"] <= value


@pytest.mark.parametrize("args,code", [
    (["--fg", "#777", "--bg", "#fff"], 1), (["--fg", "#777", "--bg", "#fff", "--large"], 0),
    (["--fg", "#777", "--bg", "#fff", "--component"], 0),
    (["--fg", "#959595", "--bg", "#fff", "--component"], 1),
    (["--fg", "#959595", "--bg", "#fff", "--large"], 1),
    (["--fg", "#000", "--bg", "#fff"], 0)])
def test_thresholds(project_root, run_script, args, code):
    got, data = run_script(SCRIPT, *args)
    assert got == code
    assert data["results"][0]["passes"] is (code == 0)


def test_black_on_white_is_21(project_root, run_script):
    assert run_script(SCRIPT, "--fg", "#000", "--bg", "#fff")[1]["results"][0]["ratio"] == 21


def test_unsupported_color_is_not_a_result(project_root, run_script):
    code, data = run_script(SCRIPT, "--fg", "rgba(0,0,0,.5)", "--bg", "#fff")
    assert (code, _codes(data), data["results"]) == (3, ["COLOR_UNSUPPORTED"], [])


@pytest.mark.parametrize("args", [
    [], ["--fg", "#000"], ["--bg", "#000"], ["--fg", "#000", "--bg", "#fff", "--pairs", "x"],
    ["--pairs", "x", "--large"], ["--fg", "#000", "--bg", "#fff", "--large", "--component"]])
def test_bad_arguments(project_root, run_script, args):
    code, data = run_script(SCRIPT, *args)
    assert (code, _codes(data)) == (2, ["ARGS_INVALID"])


def test_pairs(project_root, run_script):
    name = _pairs(project_root, [
        {"name": "testo", "fg": "#000", "bg": "#fff"},
        {"name": "titolo", "fg": "#777", "bg": "#fff", "kind": "large"},
        {"name": "bordo", "fg": "#777", "bg": "#fff", "kind": "component"}])
    code, data = run_script(SCRIPT, "--pairs", name)
    assert code == 0 and [r["name"] for r in data["results"]] == ["testo", "titolo", "bordo"]
    name = _pairs(project_root, "- {fg: '#777', bg: '#fff'}\n- {fg: red, bg: '#fff'}\n")
    code, data = run_script(SCRIPT, "--pairs", name)
    assert (code, _codes(data)) == (1, ["CONTRAST_TOO_LOW", "COLOR_UNSUPPORTED"])
    assert data["details"][0]["where"] == "coppie.yaml[0]"
    name = _pairs(project_root, "- {fg: '#000', bg: '#fff'}\n- {fg: red, bg: '#fff'}\n")
    assert run_script(SCRIPT, "--pairs", name)[0] == 3


@pytest.mark.parametrize("data", [
    "", "[]", "{}", "x", "[1]", "[", "- {fg: '#000'}", "- {fg: '#000', bg: 0}",
    "- fg: #000\n  bg: #fff\n",  # senza virgolette `#` apre un commento
    "- {fg: '#000', bg: '#fff', large: true}", "- {fg: '#000', bg: '#fff', kind: testo}",
    "- {fg: '#000', bg: '#fff', kind: [large]}",
    "- {fg: '#000', fg: '#777', bg: '#fff'}", "- {fg: '#000', bg: '#fff', 1: 2}",
    pytest.param("[" * 100_000, id="annidato")])
def test_bad_pairs(project_root, run_script, data):
    code, out = run_script(SCRIPT, "--pairs", _pairs(project_root, data))
    assert (code, _codes(out)) == (1, ["INPUT_INVALID"])


def test_pairs_file_limits(project_root, run_script, tmp_path):
    assert _codes(run_script(SCRIPT, "--pairs", "assente.yaml")[1]) == ["INPUT_NOT_FOUND"]
    (tmp_path / "fuori.yaml").write_text("[]", encoding="utf-8")
    code, data = run_script(SCRIPT, "--pairs", str(tmp_path / "fuori.yaml"))
    assert (code, _codes(data)) == (1, ["INPUT_OUTSIDE_ROOT"])
    name = _pairs(project_root, " " * (5 * 1024 * 1024 + 1))
    assert _codes(run_script(SCRIPT, "--pairs", name)[1]) == ["INPUT_TOO_LARGE"]


def test_many_pairs_are_capped(project_root):
    pairs = [{"fg": "#777", "bg": "#fff"}] * 3000
    status, extra, details = contrast.check(pairs)
    assert status == "fail" and extra["pairs"] == 3000
    assert len(extra["results"]) == 1000 and details[-1].code == "DETAILS_TRUNCATED"


def test_script_name_does_not_hide_the_module(project_root):
    """Lo script e il modulo si chiamano tutti e due contrast.py: vale quello del pacchetto."""
    from conftest import PLUGIN_ROOT
    folder = (PLUGIN_ROOT / SCRIPT).parent
    proc = subprocess.run([sys.executable, "contrast.py", "--root", str(project_root), "--fg",
                           "#000", "--bg", "#fff"], cwd=folder, capture_output=True, text=True)
    assert proc.returncode == 0 and json.loads(proc.stdout)["status"] == "pass"
