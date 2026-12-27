"""Confronto vecchio/nuovo e rapporto delle differenze (Q9, Q10, Q12)."""
import json
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
import yaml

from avt import equivalence, normalize
from avt.errors import AvtError
from avt.paths import area_path

HARNESS = "skills/port-equivalence/scripts/diff-harness.py"
REPORT = "skills/port-equivalence/scripts/diff-report.py"
APPROVAL = "skills/user-checkpoint/scripts/approval.py"
DOUBLE = "import sys\nprint(int(sys.stdin.read()) * 2)\n"


class Port:
    def __init__(self, root, run_script):
        self.root, self.run = root, run_script
        self.keys = {}
        self.cases("1", "2", "3")

    def cases(self, *texts):
        folder = self.root / "casi"
        folder.mkdir(exist_ok=True)
        for path in folder.iterdir():
            path.unlink()
        for i, text in enumerate(texts, 1):
            (folder / f"c{i}.txt").write_bytes(text if isinstance(text, bytes) else text.encode())

    def code(self, old=DOUBLE, new=DOUBLE):
        for name, text in (("old", old), ("new", new)):
            (self.root / f"{name}.py").write_text(text, encoding="utf-8")

    def config(self, **keys):
        module = {"old": [sys.executable, "old.py"], "new": [sys.executable, "new.py"], **self.keys, **keys}
        module = {k: v for k, v in module.items() if v is not None}
        path = area_path(self.root, "config", create=True) / "project.yaml"
        path.write_text(yaml.safe_dump({"schema_version": 1, "porting": {"modules": {"m": module}}}), encoding="utf-8")

    def harness(self, *args):
        self.config()
        return self.run(HARNESS, "--module", "m", "--inputs", "casi", *args)

    def report(self, classes=None, results=".team-memory/stato/porting/m.json"):
        args = []
        if classes is not None:
            (self.root / "classi.yaml").write_text(yaml.safe_dump({"module": "m", "differences": classes}),
                                                   encoding="utf-8")
            args = ["--classification", "classi.yaml"]
        return self.run(REPORT, "--results", results, *args)


@pytest.fixture
def port(project_root, run_script):
    return Port(project_root, run_script)


def codes(data):
    return {d["code"] for d in data["details"]}


# ---------------------------------------------------------------- esecuzione

def test_equivalent(port):
    port.code()
    code, data = port.harness()
    assert code == 0, data
    assert {"FEW_INPUTS", "NOT_COMPARED"} <= codes(data) and data["cases"]["equal"] == 3
    code, data = port.report()
    assert code == 0, data
    assert {"FEW_INPUTS", "NOT_COMPARED"} <= codes(data)


def test_both_fail_the_same_way_is_not_equivalence(port):
    port.code("import manca_del_tutto\n", "import manca_del_tutto\n")
    code, data = port.harness()
    assert code == 3 and "RUN_FAILED" in codes(data)
    assert port.report()[0] == 3


def test_same_output_different_exit_code(port):
    port.code(new=DOUBLE + "sys.exit(4)\n")
    code, data = port.harness()
    assert code == 1 and "OUTPUT_DIFFERS" in codes(data)
    assert data["cases"]["different"] == 3


def test_different_output(port):
    port.code(new=DOUBLE.replace("* 2", "* 2 + (3 == 3)"))
    code, data = port.harness()
    assert code == 1 and "OUTPUT_DIFFERS" in codes(data)


def test_silent_common_failure_is_not_compared(port):
    """Una dipendenza che manca in quasi tutti i casi fallisce uguale dai due lati."""
    lazy = "import sys\ns = sys.stdin.read()\nif s == '0':\n    print('uso')\n    sys.exit()\nimport manca_{}\n"
    port.cases("0", "1", "2")
    port.code(lazy.format("a"), lazy.format("b"))
    code, data = port.harness()
    assert code == 3 and data["cases"] == {"equal": 1, "not_comparable": 2}, data
    assert any(d["code"] == "NOT_COMPARED" and "2 casi" in d["message"] for d in data["details"])
    port.keys["compare_stderr"] = True  # il motivo si confronta, e qui è diverso
    assert port.harness()[0] == 1


def test_failures_with_the_same_text_are_declared(port):
    port.cases("1", "2", "x")
    text = ("import sys\ntry:\n    print(int(sys.stdin.read()) * 2)\n"
            "except ValueError:\n    print('errore')\n    sys.exit(1)\n")
    port.code(text, text)
    code, data = port.harness()
    assert code == 0
    assert any("uscita diversa da zero" in d["message"] for d in data["details"])


def test_stderr_only_if_declared(port):
    port.code(new=DOUBLE + "print('attenzione', file=sys.stderr)\n")
    assert port.harness()[0] == 0
    port.keys["compare_stderr"] = True
    assert port.harness()[0] == 1


def test_old_not_stable(port):
    port.code(old="import sys, os\nprint(sys.stdin.read(), os.urandom(8).hex())\n")
    code, data = port.harness()
    assert code == 3 and "OLD_NOT_STABLE" in codes(data)
    assert port.report()[0] == 3


def test_new_that_matches_only_once(port):
    port.code(new=DOUBLE + "import pathlib\np = pathlib.Path('conta' + str(sys.argv))\n"
                  "f = pathlib.Path('visto')\nif f.exists(): print('altro')\nf.write_text('x')\n")
    port.cases("1")
    code, data = port.harness()
    assert code == 1 and "OUTPUT_DIFFERS" in codes(data)


def test_output_that_ignores_the_input(port):
    port.code("print('uso: programma FILE')\n", "print('uso: programma FILE')\n")
    code, data = port.harness()
    assert code == 3 and "INPUT_NOT_EXERCISED" in codes(data)
    port.cases("1")
    port.code("pass\n", "pass\n")
    assert port.harness()[0] == 3


def test_no_cases(port):
    port.code()
    port.cases()
    code, data = port.harness()
    assert code == 3 and "NO_FILES" in codes(data)


def test_command_not_declared(port):
    port.code()
    port.keys["new"] = None
    code, data = port.harness()
    assert code == 3 and "NO_CHECKS_CONFIGURED" in codes(data)


@pytest.mark.parametrize("keys", [{"new": ["python", ""]}, {"new": {"a": 1}}, {"comando": "x"}, {"timeout_s": 0},
                                  {"compare_stderr": "si"}, {"sources": "src"}, {"sources": ["old.py", "new.py"]},
                                  {"sources": []}, {"sources": {"old": ["old.py"]}},
                                  {"sources": {"old": ["old.py"], "new": []}},
                                  {"sources": {"old": ["old.py"], "new": ["new.py"], "altro": ["casi"]}},
                                  {"sources": {"old": ["old.py"], "new": ["vuota"]}}])
def test_bad_configuration(port, keys):
    port.code()
    (port.root / "vuota").mkdir()
    port.keys.update(keys)
    code, data = port.harness()
    assert code == 2 and codes(data) == {"CONFIG_INVALID"}


@pytest.mark.parametrize("same", ["old.py", "./old.py", "casi/../old.py"])
def test_same_command_twice(port, same):
    port.code()
    port.keys["new"] = [sys.executable, same]
    code, data = port.harness()
    assert code == 2 and codes(data) == {"CONFIG_INVALID"}


def test_missing_program(port):
    port.code()
    port.keys["new"] = ["programma-che-non-esiste-avt"]
    code, data = port.harness()
    assert code == 3 and "TOOL_NOT_INSTALLED" in codes(data)


def test_timeouts(port):
    slow = "import time\ntime.sleep(30)\n"
    port.keys["timeout_s"] = 1
    port.cases("1")
    port.code(old=slow)
    assert port.harness()[0] == 3
    port.code(new=slow)
    code, data = port.harness()
    assert code == 1 and "RUN_FAILED" in codes(data)


def test_output_over_the_cap_is_not_equal(port):
    big = "import sys\nsys.stdin.read()\nprint('x' * 3_000_000)\n"
    port.cases("1")
    port.code(big, big)
    code, data = port.harness()
    assert code == 3 and "RUN_FAILED" in codes(data)


def test_binary_output_is_compared_byte_by_byte(port):
    write = "import sys\nn = sys.stdin.buffer.read()\nsys.stdout.buffer.write(n + b'\\x{}')\n"
    port.code(write.format("e8"), write.format("e9"))
    assert port.harness()[0] == 1
    port.code(write.format("e8"), write.format("e8"))
    assert port.harness()[0] == 0


def test_isolated_surrogate_in_json(port):
    (port.root / "regole.yaml").write_text("whitespace: true\n", encoding="utf-8")
    port.code("import sys\nprint('[\"\\\\ud800\", %s]' % sys.stdin.read())\n",
              "import sys\nprint('[\"\\\\ud801\",  %s]' % sys.stdin.read())\n")
    code, data = port.harness("--normalize", "regole.yaml")
    assert code == 1 and "OUTPUT_DIFFERS" in codes(data), data


def test_timeout_leaves_no_process(port):
    port.keys["timeout_s"] = 2
    port.cases("1")
    port.code(old="import sys, time, pathlib\nfor i in range(60):\n"
                  "    pathlib.Path('vivo').write_text(str(i))\n    time.sleep(0.2)\n")
    port.harness()
    first = (port.root / "vivo").read_text()
    time.sleep(1)
    assert (port.root / "vivo").read_text() == first


def test_rule_that_hides_a_stable_difference_is_declared(port):
    line = "import sys\nprint(sys.stdin.read(), '2026-01-0{}T10:00:00Z')\n"
    port.code(line.format(1), line.format(2))
    assert port.harness()[0] == 1
    (port.root / "regole.yaml").write_text("timestamps: true\nuuids: true\n", encoding="utf-8")
    code, data = port.harness("--normalize", "regole.yaml")
    assert code == 3 and data["cases"] == {"not_comparable": 3}, data


UUID = "import sys, uuid\nprint(sys.stdin.read(), uuid.uuid4())\n"
CLOCK = "import sys, datetime\nprint(sys.stdin.read(), datetime.datetime.now().isoformat(timespec='{}'))\n"
FIXED = "import sys\nprint(sys.stdin.read(), '{}')\n"


@pytest.mark.parametrize("old, new, expected", [
    (UUID, UUID, 0), (UUID, FIXED.format("11111111-1111-4111-8111-111111111111"), 3),
    (FIXED.format("11111111-1111-4111-8111-111111111111"), UUID, 3),
    (CLOCK.format("seconds"), CLOCK.format("seconds"), 0),  # due avvii nello stesso secondo non bastano a dire "fisso"
    (CLOCK.format("microseconds"), FIXED.format("1970-01-01T00:00:00.000000"), 3)])
def test_normalized_value_that_varies_on_one_side_only(port, old, new, expected):
    port.code(old, new)
    (port.root / "regole.yaml").write_text("timestamps: true\nuuids: true\n", encoding="utf-8")
    code, data = port.harness("--normalize", "regole.yaml")
    assert code == expected, data
    assert port.report()[0] == expected
    if expected:
        assert any(d["code"] == "NOT_COMPARED" and "3 casi" in d["message"] and "regola" in d["message"]
                   for d in data["details"])


PAIR = """import sys, json, uuid, datetime
d = json.load(sys.stdin)
now = lambda h=0: (datetime.datetime.now() + datetime.timedelta(hours=h)).isoformat()
new = lambda: str(uuid.uuid4())
print(json.dumps({}))
"""
IDS = [f"{i}1111111-1111-4111-8111-111111111111" for i in range(6)]


def _pair(port, old, new, rules):
    port.cases(*(json.dumps({"a": f"2024-01-0{i}T10:00:00.000000", "b": f"2024-02-0{i}T10:00:00.000000",
                             "u": IDS[i - 1], "v": IDS[i + 2]}) for i in (1, 2, 3)))
    port.code(PAIR.replace("{}", old), PAIR.replace("{}", new))
    (port.root / "r.yaml").write_text(yaml.safe_dump(rules), encoding="utf-8")
    return port.harness("--normalize", "r.yaml")


@pytest.mark.parametrize("old, new, rules", [
    ('{"creato": d["a"], "scade": d["b"]}', '{"creato": d["b"], "scade": d["a"]}', {"timestamps": True}),
    ('{"creato": d["a"], "scade": d["b"]}', '{"creato": d["b"], "scade": d["a"]}', {"timestamps": ["/*"]}),
    ('{"id": d["u"], "padre": d["v"]}', '{"id": d["v"], "padre": d["u"]}', {"uuids": True}),
    ('{"id": d["u"], "padre": new()}', '{"id": new(), "padre": d["u"]}', {"uuids": True}),  # fisso e variabile
    ('[{"creato": d["a"], "scade": d["b"]}]', '[{"creato": d["b"], "scade": d["a"]}]',
     {"timestamps": True, "unordered": ["/"]})])
def test_swapped_fixed_values(port, old, new, rules):
    code, data = _pair(port, old, new, rules)
    assert code == 3 and data["cases"] == {"not_comparable": 3}, data
    assert port.report()[0] == 3


def test_unordered_values_have_no_position_and_it_is_declared(port):
    code, data = _pair(port, '[{"n": 1, "u": d["u"], "t": d["a"]}, {"n": 2, "t": d["b"]}]',
                       '[{"n": 2, "t": d["b"]}, {"n": 1, "u": d["u"], "t": d["a"]}]', {"timestamps": True, "unordered": ["/"]})
    assert code == 0, data
    assert any("senza ordine" in d["message"] and d["code"] == "NOT_COMPARED" for d in data["details"])


@pytest.mark.parametrize("old, new, rules", [
    ('{"t": now()}', '{"t": now(2)}', {"timestamps": True}),
    ('[now(), now()]', '[now(2), now()]', {"timestamps": True, "unordered": ["/"]})])
def test_clocks_far_apart_are_not_comparable(port, old, new, rules):
    code, data = _pair(port, old, new, rules)
    assert code == 3 and data["cases"] == {"not_comparable": 3}, data
    assert any(d["code"] == "NOT_COMPARED" and "120 minuti" in d["message"] for d in data["details"])
    assert port.report()[0] == 3


def _at(hour, run):
    return f"2024-01-01T{hour}:00:{run:02d}"


@pytest.mark.parametrize("old, new, rules, refused", [
    (lambda n: f"eseguito {_at(10, n)}\n", lambda n: f"avvio {_at(10, n)}\neseguito {_at(12, n)}\n", True, True),
    (lambda n: json.dumps({"t": _at(10, n)}), lambda n: json.dumps({"a": _at(10, n), "t": _at(12, n)}), True, True),
    (lambda n: json.dumps({"t": _at(10, n)}), lambda n: json.dumps({"a": 1, "t": _at(10, n)}), True, False),
    (lambda n: json.dumps({"t": _at(10, n)}), lambda n: json.dumps({"a": 1, "t": _at(10, n)}), ["/t"], False)])
def test_one_more_clock_does_not_hide_another_gap(monkeypatch, tmp_path, old, new, rules, refused):
    """Un orario in più da un lato sposta gli altri: non si sa più quali confrontare, e nessuno può accettarlo."""
    record, _ = _record(monkeypatch, tmp_path, old, new, {"timestamps": rules})
    assert record["status"] == "different" and ("solo da un lato" in record.get("gap", "")) == refused, record


def test_results_can_always_be_read_again(port, monkeypatch):
    port.code(new="import sys\nprint(int(sys.stdin.read()) * 3, 1)\nprint('altro')\n")
    port.config()
    monkeypatch.setattr(equivalence, "MAX_SHOWN", 1)
    equivalence.run(port.root, "m", "casi", None)
    data = json.loads(equivalence.results_path(port.root, "m").read_text(encoding="utf-8"))
    assert [case["old_text"] == "(testo non conservato)" for case in data["cases"]] == [False, True, True]
    assert all(all(place == "…" for place in case["others"]) for case in data["cases"][1:])
    equivalence.report(port.root, ".team-memory/stato/porting/m.json", None)  # coerente
    before = equivalence.results_path(port.root, "m").read_bytes()
    monkeypatch.setattr(equivalence, "MAX_INPUT_BYTES", 500)
    with pytest.raises(AvtError, match="dividi i casi"):
        equivalence.run(port.root, "m", "casi", None)
    assert equivalence.results_path(port.root, "m").read_bytes() == before


def test_distance_that_cannot_be_computed_is_declared(port):
    value = '{"u": d["u"], "t": f"2024-02-30T10:00:00.{uuid.uuid4().int % 1000000:06d}"}'
    code, data = _pair(port, value, value, {"timestamps": True})
    assert code == 0, data
    assert any("distanza" in d["message"] and "non si calcola" in d["message"] for d in data["details"])


def test_second_look_waits_from_the_first_run_of_the_new(monkeypatch, tmp_path):
    """Solo la prima esecuzione del vecchio è lenta: le tre del nuovo cadrebbero nello stesso secondo."""
    now = [1000.0]
    monkeypatch.setattr(equivalence, "time", SimpleNamespace(
        monotonic=lambda: now[0], sleep=lambda s: now.__setitem__(0, now[0] + s)))

    def execute(root, command, case, module):
        out = f"2024-01-01T10:00:{int(now[0]) % 60:02d}".encode()
        now[0] += 1.2 if now[0] == 1000.0 else 0.05
        return equivalence.Execution(0, out)

    monkeypatch.setattr(equivalence, "_execute", execute)
    harness = equivalence._Harness(tmp_path, equivalence.Module("m", ["a"], ["b"]), (["a"], ["b"]),
                                   normalize.Rules(timestamps=True))
    assert harness.case(tmp_path)["status"] == "equal"


@pytest.mark.skipif(sys.platform != "win32", reason="job object di Windows")
def test_program_that_leaves_the_job(port):
    code = ("import sys, subprocess\ns = sys.stdin.read()\ntry:\n"
            "    subprocess.run([sys.executable, '-c', ''], creationflags=0x01000000)\n    print(s, 'ok')\n"
            "except OSError as e:\n    print(s, e.winerror)\n")
    port.code(code, "import sys\nprint(sys.stdin.read(), 'ok')\n")
    direct = subprocess.run([sys.executable, "old.py"], cwd=port.root, input="1", capture_output=True, text=True)
    if "ok" not in direct.stdout:
        pytest.skip("questo ambiente non lascia uscire dal job")
    code, data = port.harness()
    assert code == 0, data


def test_equal_only_after_normalization_is_declared(port):
    line = "import sys\nprint('{\"a\":%s%%s}' %% sys.stdin.read())\n"
    port.code(line % "", line % "  ")
    (port.root / "regole.yaml").write_text("whitespace: true\nuuids: true\n", encoding="utf-8")
    code, data = port.harness("--normalize", "regole.yaml")
    messages = [d["message"] for d in data["details"] if d["code"] == "NOT_COMPARED"]
    assert code == 0 and any("3 casi sono uguali solo dopo la normalizzazione" in m for m in messages)
    idle = [m for m in messages if "mai trovato nulla" in m]
    assert len(idle) == 1 and "uuids" in idle[0] and "whitespace" not in idle[0]


def test_empty_outputs_are_declared(port):
    text = "import sys\nif sys.stdin.read() != '1':\n    print('dispari')\n"
    port.code(text, text)
    code, data = port.harness()
    assert code == 0 and any("non stampano nulla" in d["message"] for d in data["details"])


def test_sources_per_side_with_test_programs_elsewhere(port):
    """I programmi di prova stanno in una cartella a parte: `sources` nomina il codice di ogni lato."""
    for side in ("vecchio", "nuovo"):
        (port.root / side).mkdir()
        (port.root / side / "m.py").write_text("def f(x):\n    return x * 2\n", encoding="utf-8")
        (port.root / "prove").mkdir(exist_ok=True)
        (port.root / "prove" / f"{side}.py").write_text(
            f"import sys\nsys.path.insert(0, '{side}')\nfrom m import f\nprint(f(int(sys.stdin.read())))\n",
            encoding="utf-8")
    port.keys.update(old=[sys.executable, "-B", "prove/vecchio.py"], new=[sys.executable, "-B", "prove/nuovo.py"])
    code, data = port.harness()
    assert code == 0 and any("`sources` non è dichiarato" in d["message"] for d in data["details"])
    port.keys["sources"] = {"old": ["vecchio"], "new": ["nuovo"]}
    code, data = port.harness()
    assert code == 0, data
    assert any("vecchio" in d["message"] and "nuovo" in d["message"] and "non si vede" in d["message"]
               for d in data["details"])
    assert port.report()[0] == 0
    program = port.root / "prove" / "nuovo.py"  # nominato solo dal comando
    text = program.read_text(encoding="utf-8")
    program.write_text(text + "# altro\n", encoding="utf-8")
    assert "RESULT_STALE" in codes(port.report()[1])
    program.write_text(text, encoding="utf-8")
    (port.root / "nuovo" / "m.py").write_text("def f(x):\n    return x * 3\n", encoding="utf-8")
    code, data = port.report()
    assert code == 3 and "RESULT_STALE" in codes(data)


def test_large_stderr_counts_only_if_compared(port):
    port.cases("1", "2")
    port.code(old=DOUBLE + "sys.stderr.write('x' * 3_000_000)\n")
    assert port.harness()[0] == 0
    port.keys["compare_stderr"] = True
    assert port.harness()[0] == 3


def test_detached_child_is_closed(port):
    child = "import pathlib,time\nfor i in range(40):\n    pathlib.Path('vivo').write_text(str(i)); time.sleep(0.2)\n"
    (port.root / "figlio.py").write_text(child, encoding="utf-8")
    port.cases("1", "2")
    port.code(old=DOUBLE + "import subprocess, time\nN = subprocess.DEVNULL\n"
                  "subprocess.Popen([sys.executable, 'figlio.py'], stdin=N, stdout=N, stderr=N)\ntime.sleep(0.6)\n")
    assert port.harness()[0] == 0
    first = (port.root / "vivo").read_text()
    time.sleep(1)
    assert (port.root / "vivo").read_text() == first


def test_module_name_and_unknown_module(port):
    port.code()
    port.config()
    code, data = port.run(HARNESS, "--module", "../m", "--inputs", "casi")
    assert code == 2 and codes(data) == {"ARGS_INVALID"}
    code, data = port.run(HARNESS, "--module", "altro", "--inputs", "casi")
    assert code == 3 and "NO_CHECKS_CONFIGURED" in codes(data)


# ---------------------------------------------------------------- rapporto

WRONG = DOUBLE.replace("* 2", "* 2 + 1")


def test_open_difference_and_bug(port):
    port.code(new=WRONG)
    port.harness()
    code, data = port.report()
    assert code == 1 and "DIFFERENCE_OPEN" in codes(data)
    code, data = port.report([{"cases": ["c1.txt", "c2.txt", "c3.txt"], "class": "bug nel nuovo", "reason": "x"}])
    assert code == 1 and "PORT_BUG" in codes(data)


def test_preserved_bug_needs_equal_outputs(port):
    entry = [{"cases": ["c1.txt"], "class": "bug del vecchio conservato", "reason": "arrotonda male"}]
    port.code(new=WRONG)
    port.harness()
    code, data = port.report(entry)
    assert code == 1 and "CLASSIFICATION_INVALID" in codes(data)
    port.code()
    port.harness()
    code, data = port.report(entry)
    assert code == 0 and "OLD_BUG_PRESERVED" in codes(data)


def _approve(port, line, answer="approve"):
    message = port.root / "msg.md"
    message.write_text("---\n" + yaml.safe_dump({
        "question": f"Accetti la differenza?\n{line}", "recommendation": "approve",
        "options": [{"id": "approve", "label": "Si", "consequences": "resta"},
                    {"id": "reject", "label": "No", "consequences": "si corregge"}]}) + "---\nTesto\n", encoding="utf-8")
    code, data = port.run(APPROVAL, "create", "--phase", "sviluppo", "--kind", "action", "--file", str(message))
    assert code == 0, data
    if answer:
        assert port.run(APPROVAL, "record", "--id", data["id"], "--answer", answer)[0] == 0
    return data["id"]


def _accepted(approval=None):
    entry = {"cases": ["c1.txt", "c2.txt", "c3.txt"], "class": "accettata", "reason": "voluta"}
    return [{**entry, "approval": approval} if approval else entry]


def test_accepted_difference(port):
    subprocess.run(["git", "init", "-q", str(port.root)], check=True)
    port.code(new=WRONG)
    port.harness()
    code, data = port.report(_accepted())
    assert code == 1 and "APPROVAL_NOT_FOUND" in codes(data)
    line = data["approval_lines"][0]
    assert line.startswith("accept difference: m sha256:")

    code, data = port.report(_accepted(_approve(port, line, None)))
    assert code == 1 and "APPROVAL_PENDING" in codes(data)
    code, data = port.report(_accepted(_approve(port, line, "reject")))
    assert code == 1 and "APPROVAL_NEGATIVE" in codes(data)
    code, data = port.report(_accepted(_approve(port, "accept difference: m sha256:" + "0" * 64)))
    assert code == 1 and "APPROVAL_MISMATCH" in codes(data)
    good = _approve(port, line)
    code, data = port.report(_accepted(good))
    assert code == 0, data
    assert "DIFFERENCE_ACCEPTED" in codes(data)

    git = ["git", "-C", str(port.root), "-c", "user.name=a", "-c", "user.email=a@example.com"]
    subprocess.run([*git, "add", "-f", ".team-memory/stato/approvazioni"], check=True)
    subprocess.run([*git, "commit", "-q", "-m", "x"], check=True)
    assert port.report(_accepted(good))[0] == 0  # l'accettazione resta valida dopo il commit

    port.code(new=DOUBLE.replace("* 2", "* 3 + 7"))  # un'altra differenza: il sì di prima non vale
    port.harness()
    code, data = port.report(_accepted(good))
    assert code == 1 and "APPROVAL_MISMATCH" in codes(data)


def test_new_that_does_not_finish_is_a_bug_not_an_unused_class(port):
    port.keys["timeout_s"] = 1
    port.code(new="import time\n" + DOUBLE.replace("print", "n = sys.stdin.read()\nif n == '2': time.sleep(9)\nprint")
              .replace("sys.stdin.read()) * 2", "n) * 2"))
    port.harness()
    entry = {"cases": ["c2.txt"], "class": "bug nel nuovo", "reason": "x"}
    code, data = port.report([entry])
    bug = [d["message"] for d in data["details"] if d["code"] == "PORT_BUG"]
    assert code == 1 and "CLASSIFICATION_UNUSED" not in codes(data) and "non finisce" in bug[0]
    code, data = port.report([{**entry, "class": "accettata"}])
    assert code == 1 and "CLASSIFICATION_INVALID" in codes(data)


def test_partial_classification_leaves_the_rest_open(port):
    port.code(new=WRONG)
    port.harness()
    code, data = port.report([{"cases": ["c1.txt"], "class": "bug nel nuovo", "reason": "x"}])
    assert code == 1 and {"PORT_BUG", "DIFFERENCE_OPEN"} <= codes(data)


@pytest.mark.parametrize("change", ["input", "extra", "code", "rules", "command", "sources"])
def test_stale_results(port, change):
    (port.root / "lib").mkdir()
    (port.root / "lib" / "x.py").write_text("a = 1\n", encoding="utf-8")
    (port.root / "regole.yaml").write_text("whitespace: true\n", encoding="utf-8")
    port.keys["sources"] = {"old": ["lib"], "new": ["new.py"]}
    port.code()
    assert port.harness("--normalize", "regole.yaml")[0] == 0
    assert port.report()[0] == 0
    if change == "input":
        (port.root / "casi" / "c1.txt").write_text("9", encoding="utf-8")
    elif change == "extra":
        (port.root / "casi" / "c9.txt").write_text("9", encoding="utf-8")
    elif change == "code":
        port.code(new=WRONG)
    elif change == "rules":
        (port.root / "regole.yaml").write_text("whitespace: true\nuuids: true\n", encoding="utf-8")
    elif change == "command":
        port.config(new=[sys.executable, "-B", "new.py"])
    else:
        (port.root / "lib" / "x.py").write_text("a = 2\n", encoding="utf-8")
    code, data = port.report()
    assert code == 3 and "RESULT_STALE" in codes(data), data


def test_edited_results_are_refused(port):
    port.code(new=WRONG)
    port.harness()
    path = area_path(port.root, "stato") / "porting" / "m.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["cases"] = data["cases"][:1]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert port.report()[0] == 3
    for change in ("status", "runs", "extra"):
        port.harness()
        data = json.loads(path.read_text(encoding="utf-8"))
        for case in data["cases"]:
            if change == "status":
                case["status"] = "equal"
            elif change == "runs":
                case.update(status="equal", runs={"old1": case["runs"]["old1"]})
            else:
                case.update(status="equal", tolerated=["new1", "new2"])
        path.write_text(json.dumps(data), encoding="utf-8")
        code, out = port.report()
        assert code == 1 and codes(out) == {"INPUT_INVALID"}, change
    path.write_text("{}", encoding="utf-8")
    code, out = port.report()
    assert code == 1 and codes(out) == {"INPUT_INVALID"}


@pytest.mark.parametrize("entry", [
    {"cases": ["c1.txt"], "class": "boh", "reason": "x"}, {"cases": [], "class": "accettata", "reason": "x"},
    {"cases": ["c1.txt"], "class": "bug nel nuovo"}, {"cases": ["c1.txt", "c1.txt"], "class": "bug nel nuovo", "reason": "x"},
    {"cases": ["c1.txt"], "class": "bug nel nuovo", "reason": "x", "approval": "APR-0001"}, "x"])
def test_bad_classification(port, entry):
    port.code(new=WRONG)
    port.harness()
    code, data = port.report([entry])
    assert code == 1 and codes(data) == {"CLASSIFICATION_INVALID"}


def test_output_with_secrets_is_not_shown(port):
    port.code(new="import sys\nprint(sys.stdin.read(), 'password=Segreta123 mario@azienda.it')\n")
    code, data = port.harness()
    assert code == 1
    stored = (area_path(port.root, "stato") / "porting" / "m.json").read_text(encoding="utf-8")
    for text in (json.dumps(data), stored):
        assert "Segreta123" not in text and "mario@" not in text


SECRET_VALUE = "Zk9vQ2rT"


@pytest.mark.parametrize("shape, rules", [
    ('{"n": n, "password": s}', {"timestamps": ["/x"]}), ('{"n": n, "password": s}', None),
    ('{"n": n, "utente": {"session_id": [s]}}', {"timestamps": ["/x"]}),
    ('{"n": n, "h": [{"name": "Cookie", "value": s}]}', {"timestamps": ["/x"]}),
    ('{"n": n, "h": ["Accept", "*/*", "Cookie", s]}', {"timestamps": ["/x"]}),
    ('{"n": n, "h": [["Cookie", [s]]]}', {"timestamps": ["/x"]}),
    ('{"n": n, "u": [{"session_id": s}]}', {"unordered": ["/u"]}),
    ('{"n": n, "x": json.dumps({"session_id": s})}', {"timestamps": ["/x"]})])
def test_difference_inside_a_secret_is_not_shown(port, shape, rules):
    code = "import sys, json\nn, s = int(sys.stdin.read()), {!r}\nprint(json.dumps({}))\n"
    port.code(code.format("Qw3rTy77", shape), code.format(SECRET_VALUE, shape))
    (port.root / "r.yaml").write_text(yaml.safe_dump(rules or {}), encoding="utf-8")
    exit_code, data = port.harness(*(["--normalize", "r.yaml"] if rules else []))
    assert exit_code == 1 and data["cases"] == {"different": 3}, data
    stored = (area_path(port.root, "stato") / "porting" / "m.json").read_text(encoding="utf-8")
    for text in (json.dumps(data), stored, json.dumps(port.report()[1])):
        assert SECRET_VALUE not in text and "Qw3rTy77" not in text


def test_difference_beside_a_secret_is_shown(port):
    code = 'import sys, json\nprint(json.dumps({"n": int(sys.stdin.read()) * %d, "token": "Zk9vQ2rT"}))\n'
    port.code(code % 2, code % 3)
    (port.root / "r.yaml").write_text("timestamps: [/x]\n", encoding="utf-8")
    for args in ((), ("--normalize", "r.yaml")):
        data = port.harness(*args)[1]
        first = data["differences"][0]
        assert "2" in first["old_text"] and "3" in first["new_text"] and SECRET_VALUE not in json.dumps(data)


HIDDEN = '{"saluto": "%s", "u": d["u"], "scade": d["%s"], "ora": now()}'


def test_acceptance_does_not_cover_what_a_rule_hides(port):
    """Il sì vale per la differenza che si vede: una data fissa diversa, nascosta da una regola, non passa con lei."""
    code, data = _pair(port, HIDDEN % ("ciao", "a"), HIDDEN % ("salve", "b"), {"timestamps": True})
    assert code == 1 and data["cases"] == {"different": 3}
    classes = [{"cases": ["c1.txt", "c2.txt", "c3.txt"], "class": "accettata", "reason": "voluta"}]
    code, data = port.report(classes)
    assert code == 1 and codes(data) >= {"CLASSIFICATION_INVALID"} and data["approval_lines"] == []
    assert any("regola" in d["message"] for d in data["details"] if d["code"] == "CLASSIFICATION_INVALID")


def test_acceptance_with_rules_that_hide_nothing_fixed(port):
    subprocess.run(["git", "init", "-q", str(port.root)], check=True)
    _pair(port, HIDDEN % ("ciao", "a"), HIDDEN % ("salve", "a"), {"timestamps": True})
    line = port.report(_accepted())[1]["approval_lines"][0]
    code, data = port.report(_accepted(_approve(port, line)))
    assert code == 0 and "DIFFERENCE_ACCEPTED" in codes(data), data


def test_acceptance_needs_the_repetition_that_finds_hidden_values(port):
    """Se il nuovo non riparte non si sa quali valori nascosti siano fissi."""
    port.keys["timeout_s"] = 2
    _pair(port, HIDDEN % ("ciao", "a"), HIDDEN % ("salve", "a"), {"timestamps": True})
    new = (port.root / "new.py").read_text(encoding="utf-8")
    (port.root / "new.py").write_text("import os, time\n" + new.replace(
        "d = json.load(sys.stdin)", "d = json.load(sys.stdin)\np = 'visto' + d['u'][0]\n"
        "if os.path.exists(p): time.sleep(9)\nopen(p, 'w').close()"), encoding="utf-8")
    code, data = port.harness("--normalize", "r.yaml")
    assert data["cases"] == {"different": 3}, data
    code, data = port.report(_accepted())
    assert code == 1 and "CLASSIFICATION_INVALID" in codes(data) and data["approval_lines"] == []


# ---------------------------------------------------------------- stato di un modulo, per il gate della wave

SOURCES = {"old": ["old.py"], "new": ["new.py"]}


def _standing(port, module="m"):
    found = equivalence.standing(port.root, module)
    if found is None:
        return None
    assert (found.code, found.severity, found.where) == ("EQUIVALENCE_NOT_PROVEN", "error", module)
    return found.message


def _classify(port, entries):
    path = equivalence.classes_path(port.root, "m")
    assert path == area_path(port.root, "stato") / "porting" / "m.classi.yaml"
    path.write_text(yaml.safe_dump({"module": "m", "differences": entries}), encoding="utf-8")


def test_code_that_changes_unseen_is_never_proven(port):
    """Il comando nomina solo il programma di prova: senza `sources` il modulo cambiato dopo non si vedrebbe."""
    port.code(new="import sys, modulo\nprint(modulo.doppio(int(sys.stdin.read())))\n")
    library = port.root / "modulo.py"
    library.write_text("def doppio(n): return n * 2\n", encoding="utf-8")
    assert port.harness()[0] == 0
    found, impossible = equivalence.proof(port.root, "m")
    assert "sources non è dichiarato" in found.message and "diff-harness.py --module m" in found.message
    assert not impossible  # basta dichiararlo: il sì dell'utente non serve
    port.keys["sources"] = {"old": ["old.py"], "new": ["new.py", "modulo.py"]}
    assert port.harness()[0] == 0 and _standing(port) is None
    library.write_text("def doppio(n): return n * 3\n", encoding="utf-8")
    assert "è cambiato il codice" in _standing(port)


def test_standing_follows_the_report(port):
    port.keys["sources"] = SOURCES
    subprocess.run(["git", "init", "-q", str(port.root)], check=True)
    port.code()
    port.config()
    message = _standing(port)
    assert "mai confrontato" in message and "diff-harness.py --module m" in message
    assert port.harness()[0] == 0 and _standing(port) is None
    port.code(new=WRONG)
    message = _standing(port)
    assert "risultati vecchi" in message and "è cambiato il codice" in message
    assert message.count("diff-harness.py") == 1 and "diff-harness.py --module m --inputs casi" in message

    assert port.harness()[0] == 1
    message = _standing(port)
    assert "3 differenze aperte" in message and "diff-report.py" in message and "m.classi.yaml" in message
    _classify(port, [{"cases": ["c1.txt", "c2.txt"], "class": "bug nel nuovo", "reason": "raddoppia male"}])
    message = _standing(port)
    assert "1 differenza aperta" in message and "2 casi con un bug nel nuovo" in message
    assert "Correggi il nuovo, poi diff-harness.py" in message
    _classify(port, _accepted())
    message = _standing(port)
    assert "approvazione" in message and "diff-report.py" in message
    line = port.report(_accepted())[1]["approval_lines"][0]
    _classify(port, _accepted(_approve(port, line, answer="reject")))
    assert "bug nel nuovo" in _standing(port) and "Correggi" in _standing(port)
    _classify(port, _accepted(_approve(port, line)))
    assert _standing(port) is None
    equivalence.classes_path(port.root, "m").write_text("x: [", encoding="utf-8")
    assert "diff-report.py" in _standing(port)


def test_only_a_comparison_that_cannot_be_made_is_impossible(port):
    """Solo allora il sì dell'utente può chiudere il modulo: differenze, bug e risultati vecchi restano errori."""
    subprocess.run(["git", "init", "-q", str(port.root)], check=True)
    port.keys["sources"] = SOURCES

    def impossible():
        found, flag = equivalence.proof(port.root, "m")
        assert found is not None
        return flag
    port.code()
    port.config()
    assert impossible()  # mai confrontato
    port.code(new=WRONG)
    port.harness()
    assert not impossible()  # differenze aperte
    _classify(port, [{"cases": ["c1.txt", "c2.txt", "c3.txt"], "class": "bug nel nuovo", "reason": "x"}])
    assert not impossible()
    _classify(port, _accepted())
    assert not impossible()  # manca solo l'approvazione
    port.code()
    assert not impossible()  # risultati vecchi
    port.code(new="import manca_del_tutto\n")
    port.harness()
    assert not impossible()  # il nuovo non parte: non è portato
    equivalence.classes_path(port.root, "m").unlink()
    port.code("import manca_del_tutto\n", "import manca_del_tutto\n")
    port.harness()
    assert impossible()  # il vecchio non parte più
    equivalence.results_path(port.root, "m").write_text("{", encoding="utf-8")
    assert not impossible()


def test_standing_says_why_a_comparison_proves_nothing(port):
    port.keys["sources"] = SOURCES
    port.code("import manca_del_tutto\n", "import manca_del_tutto\n")
    port.harness()
    message = _standing(port)
    assert "Il vecchio non riesce" in message and "diff-harness.py --module m --inputs casi" in message
    port.cases("1", "2")
    text = "import sys\nprint(len(sys.stdin.read()) * 0)\n"
    port.code(text, text)
    port.harness()
    _classify(port, [{"cases": ["c1.txt"], "class": "bug del vecchio conservato", "reason": "nota"}])
    assert "sempre la stessa uscita" in _standing(port)  # la nota sul bug conservato non è il motivo


def test_standing_never_raises_and_never_runs_the_programs(port, monkeypatch):
    port.keys["sources"] = SOURCES
    port.code()
    (port.root / "r.yaml").write_text("whitespace: true\n", encoding="utf-8")
    assert port.harness("--normalize", "r.yaml")[0] == 0
    monkeypatch.setattr(equivalence, "_execute", None)
    assert _standing(port) is None
    assert "altro" in _standing(port, "altro")
    for name in ("../m", "", "a b"):
        assert _standing(port, name)
    results = equivalence.results_path(port.root, "m")
    good = results.read_text(encoding="utf-8")
    port.keys["old"] = [sys.executable, "old.py", "--altro"]
    port.config()
    assert "--normalize r.yaml" in _standing(port)
    del port.keys["old"]
    (results.parent / "n.json").write_text(good, encoding="utf-8")
    path = area_path(port.root, "config") / "project.yaml"
    module = {"old": [sys.executable, "old.py"], "new": [sys.executable, "new.py"], "sources": SOURCES}
    path.write_text(yaml.safe_dump({"schema_version": 1, "porting": {"modules": {"m": module, "n": module}}}),
                    encoding="utf-8")
    assert "altro modulo" in _standing(port, "n")  # risultati copiati da `m`
    for text in ("{", "[]", '{"schema_version": 1}'):
        results.write_text(text, encoding="utf-8")
        assert "diff-harness.py --module m" in _standing(port)
    for text in ("porting: {modules: {m: {old: 3}}}", "porting: x", ": : :", ""):
        path.write_text(text, encoding="utf-8")
        assert _standing(port)
    path.unlink()
    assert _standing(port)


# ---------------------------------------------------------------- tutte le differenze di un caso

def _record(monkeypatch, tmp_path, old, new, rules=None, stderr=False):
    """Il record di un caso senza avviare programmi: `old` e `new` danno (codice, stdout, stderr) a ogni avvio."""
    runs = {"old": 0, "new": 0}

    def execute(root, command, case, module):
        side = command[0]
        runs[side] += 1
        value = {"old": old, "new": new}[side]
        value = value(runs[side]) if callable(value) else value
        if value is None:
            return equivalence.Execution(problem="non finisce")
        code, out, err = value if isinstance(value, tuple) else (0, value, "")
        return equivalence.Execution(code, out.encode(), err.encode())

    monkeypatch.setattr(equivalence, "_execute", execute)
    monkeypatch.setattr(equivalence, "_CLOCK_S", 0)
    module = equivalence.Module("m", ["old"], ["new"], compare_stderr=stderr)
    harness = equivalence._Harness(tmp_path, module, (["old"], ["new"]),
                                   normalize.parse_rules(rules or {}, 1e-9, "r"))
    record = harness.case(tmp_path)
    assert equivalence._coherent({"case": "c", "input": "x", **record}, stderr), record
    return record, runs


def _pretty(value):
    return json.dumps(value, indent=1) + "\n"


@pytest.mark.parametrize("old, new, rules, where, count, others", [
    ("a\nb\nc\nd\ne\nf\n", "a\nB\nC\nd\ne\nF\n", None, "riga 2, colonna 1", 3, ["riga 3", "riga 6"]),
    ("a\nb\nc\n", "a\nx\nb\nc\n", None, "riga 2", 1, []),  # una riga in più non sposta le altre
    ("1\n2\n3\n4\n", "5\n6\n7\n8\n", None, "riga 1, colonna 1", 4, ["righe 2-4"]),
    (_pretty({"a": 1, "b": 2, "c": [1, 2]}), _pretty({"a": 2, "b": 2, "c": [1, 3], "d": 0}), None, "/d", 3, ["/a", "/c/1"]),
    ('{"a": 1, "b": 2}', '{"a": 2, "b": 3}', {"timestamps": ["/x"]}, "/a", 2, ["/b"]),
    ('{"r": [1, 2, 3], "z": 1}', '{"r": [1, 9, 2, 3], "z": 2}', {"timestamps": ["/x"]}, "/r/1", 2, ["/z"]),
    ('{"r": [1, 2, 3, 4], "z": 1}', '{"r": [4, 9, 8, 1], "z": 2}', {"unordered": ["/r"]}, "/r/*", 3, ["/r/* (altri 1)", "/z"]),
    ('{"r": [1.5, 2.5], "z": 1.5}', '{"r": [2.5, 1.50000000000001, 7], "z": 2.5}',
     {"unordered": ["/r"], "float_tolerance": True}, "/r/*", 2, ["/z"]),
    ("\n".join("abcdefgh"), "\n".join("aXcXeXgX"), None, "riga 2, colonna 1", 4, ["riga 4", "riga 6", "riga 8"]),
    ("\n".join("a.b.c.d.e.f.g.h"), "\n".join("A.B.C.D.E.F.G.H"), None, "riga 1, colonna 1", 8,
     ["riga 3", "riga 5", "riga 7", "riga 9", "riga 11", "…"])])
def test_every_difference_of_a_case_is_counted(monkeypatch, tmp_path, old, new, rules, where, count, others):
    record, _ = _record(monkeypatch, tmp_path, old, new, rules)
    assert record["status"] == "different"
    assert (record["where"], record["count"], record["others"]) == (where, count, others)


def test_exit_code_does_not_hide_the_output(monkeypatch, tmp_path):
    record, _ = _record(monkeypatch, tmp_path, (0, "a\n", "x"), (3, "b\n", "y"), stderr=True)
    assert record["where"] == "codice d'uscita" and record["old_text"] == "0" and record["new_text"] == "3"
    assert record["count"] == 3 and record["others"] == ["riga 1, colonna 1", "stderr, riga 1, colonna 1"]


def test_same_json_written_differently(monkeypatch, tmp_path):
    record, _ = _record(monkeypatch, tmp_path, '{"a": 1, "b": 2}\n', '{"b": 2, "a": 1}\n')
    assert record["count"] == 1 and "stesso contenuto JSON" in record["where"] and '"b"' in record["new_text"]


def test_other_differences_reach_who_writes_the_question(port):
    subprocess.run(["git", "init", "-q", str(port.root)], check=True)
    code = "import sys, json\nn = int(sys.stdin.read())\nprint(json.dumps({}))\n"
    port.code(code.format('{"saluto": "ciao", "n": n, "totale": n * 2}'),
              code.format('{"saluto": "salve", "n": n, "totale": n * 3}'))
    _, data = port.harness()
    assert [(d["count"], d["others"]) for d in data["differences"]] == [(2, ["/totale"])] * 3
    assert any(d["code"] == "OUTPUT_DIFFERS" and "3 casi hanno più di una differenza" in d["message"]
               for d in data["details"])
    _, data = port.report()
    assert all("/totale" in d["message"] and "un'altra differenza" in d["message"]
               for d in data["details"] if d["code"] == "DIFFERENCE_OPEN")
    _, data = port.report(_accepted())
    shown = data["approval_differences"]
    assert [item["line"] for item in shown] == data["approval_lines"] and shown[0]["omitted"] == 0
    assert [(c["case"], c["where"], c["count"], c["others"]) for c in shown[0]["cases"]] == [
        (f"c{i}.txt", "/saluto", 2, ["/totale"]) for i in (1, 2, 3)]
    code, data = port.report(_accepted(_approve(port, data["approval_lines"][0])))
    assert code == 0 and any("6 differenze" in d["message"] and "/totale" in d["message"]
                             for d in data["details"] if d["code"] == "DIFFERENCE_ACCEPTED"), data


def test_counting_differences_is_linear():
    start = time.monotonic()
    for old, new, rules in (
            ("a\n" * 200_000, "b\n" * 200_001, {}),
            (json.dumps(list(range(150_000))), json.dumps([-1, *range(1, 150_001)]), {}),
            (json.dumps(list(range(150_000))), json.dumps(list(range(1, 150_000))), {"whitespace": True})):
        parsed = normalize.parse_rules(rules, 1e-9, "r")
        found = normalize.survey(*(normalize.prepare(x.encode(), parsed) for x in (old, new)), parsed)
        assert found.count and len(found.places) <= normalize.MAX_PLACES + 2
    assert time.monotonic() - start < 15


# ---------------------------------------------------------------- che cosa copre un sì

def _refused(port, *words):
    code, data = port.report(_accepted())
    messages = [d["message"] for d in data["details"] if d["code"] == "CLASSIFICATION_INVALID"]
    assert code == 1 and len(messages) == 3 and data["approval_lines"] == [], data
    assert all(word in message for message in messages for word in words), messages


def test_acceptance_does_not_cover_another_clock(port):
    """L'ora locale al posto di quella UTC non passa insieme a un testo cambiato."""
    _pair(port, '{"saluto": "ciao", "u": d["u"], "t": now()}', '{"saluto": "salve", "u": d["u"], "t": now(2)}',
          {"timestamps": True})
    _refused(port, "120 minuti")


def test_acceptance_needs_a_new_that_repeats_itself(port):
    port.code(new="import sys, os\nprint(sys.stdin.read(), os.urandom(8).hex())\n")
    assert port.harness()[0] == 1
    _refused(port, "non è stabile")


def test_refusal_on_text_says_how_to_get_out(port):
    port.cases("1", "2", "3")
    text = "import sys\nprint(sys.stdin.read(), '{}')\nprint('scade {}')\n"
    port.code(text.format("ciao", "2024-01-01T10:00:00"), text.format("salve", "2024-02-01T10:00:00"))
    (port.root / "r.yaml").write_text("timestamps: true\n", encoding="utf-8")
    port.harness("--normalize", "r.yaml")
    _refused(port, "fissi", "nei due programmi", "JSON")


@pytest.mark.parametrize("new, runs, refused", [
    ("b\n", {"old": 2, "new": 2}, None), (lambda n: "b\n" if n == 1 else None, {"old": 2, "new": 2}, "ripetuto"),
    (lambda n: f"b{n}\n", {"old": 2, "new": 2}, "stabile"), (lambda n: "a\n" if n == 1 else "b\n", {"old": 2, "new": 2}, "stabile")])
def test_new_is_repeated_before_a_difference_can_be_accepted(monkeypatch, tmp_path, new, runs, refused):
    record, done = _record(monkeypatch, tmp_path, "a\n", new)
    assert record["status"] == "different" and done == runs
    reason = equivalence._refusal(record)
    assert (reason is None) if refused is None else (refused in reason)


def test_new_repeats_within_the_tolerance(monkeypatch, tmp_path):
    new = lambda n: json.dumps({"a": 2, "x": 1.5 + n * 1e-13})  # noqa: E731
    record, _ = _record(monkeypatch, tmp_path, '{"a": 1, "x": 1.5}', new, {"float_tolerance": True})
    assert record["status"] == "different" and equivalence._refusal(record) is None


# ---------------------------------------------------------------- segreti nelle differenze

_NESTED = [lambda s: {"n": 1, "h": [{"name": "Cookie", "value": s}]}, lambda s: {"n": 1, "password": [s]},
           lambda s: {"h": ["Cookie", s]}, lambda s: {"session_id": {"a": 1, "id": s}},
           lambda s: {"x": 'risposta: {"h": [["Cookie", "%s"]]}' % s}, lambda s: {"x": f"Password:\n{s}"},
           lambda s: [{"value": s, "name": "X-Api-Key"}], lambda s: {"h": {"Cookie": {"valori": [s]}}}]


@pytest.mark.parametrize("wrap", [
    lambda text: (text, text), lambda text: (text, "errore\n"), lambda text: (f"risposta: {text}fine\n",) * 2,
    lambda text: (text.replace("\n", "").replace("  ", ""),) * 2, lambda text: (text, text.replace("\n", ""))])
@pytest.mark.parametrize("shape", _NESTED)
def test_secret_named_on_another_line_is_not_shown(monkeypatch, tmp_path, shape, wrap):
    old, new = wrap(_pretty(shape("Qw3rTy77")))[0], wrap(_pretty(shape(SECRET_VALUE)))[1]
    for pair in ((old, new), (new, old)):
        record, _ = _record(monkeypatch, tmp_path, *pair)
        assert record["status"] == "different"
        assert SECRET_VALUE not in json.dumps(record) and "Qw3rTy77" not in json.dumps(record), record


@pytest.mark.parametrize("old, new", [
    ("utente mario\nPassword:\nQw3rTy77\n", f"utente mario\nPassword:\n{SECRET_VALUE}\n"),
    ("password:\n  - Qw3rTy77\n", f"password:\n  - {SECRET_VALUE}\n"),
    ("utente;password\nmario;Qw3rTy77\n", f"utente;password\nmario;{SECRET_VALUE}\n"),
    ('LOG {"h":[["Cookie","Qw3rTy77"]]}\n', 'LOG {"h":[["Cookie","%s"]]}\n' % SECRET_VALUE),
    ('{"h":[["Cookie","Qw3rTy77"]]}\n{"n":1}\n', '{"h":[["Cookie","%s"]]}\n{"n":1}\n' % SECRET_VALUE)])
def test_secret_beside_its_name_in_a_text_is_not_shown(monkeypatch, tmp_path, old, new):
    record, _ = _record(monkeypatch, tmp_path, old, new)
    assert SECRET_VALUE not in json.dumps(record) and "Qw3rTy77" not in json.dumps(record), record
    assert "non mostrato" in record["old_text"]


@pytest.mark.parametrize("old, new, texts", [
    (_pretty({"n": 1, "password": "Qw3rTy77"}), _pretty({"n": 2, "password": "Qw3rTy77"}), ("1", "2")),
    (_pretty({"h": ["Cookie", "x"], "totale": 3}), _pretty({"h": ["Cookie", "x"], "totale": 4}), ("3", "4")),
    ("totale 3\ntoken: abc123\n", "totale 4\ntoken: abc123\n", ("totale 3", "totale 4")),
    ("riga\ntotale 3\n", "riga\ntotale 4\n", ("totale 3", "totale 4")),
    ("errore: token scaduto\n", "errore: token non valido\n", ("errore: token scaduto", "errore: token non valido")),
    ('{"n": 1}\n{"token": "abc"}\n', '{"n": 2}\n{"token": "abc"}\n', ('{"n": 1}', '{"n": 2}')),
    (_pretty({"n": 1}), "errore\n", ("{", "errore"))])
def test_what_cannot_be_a_secret_is_shown(monkeypatch, tmp_path, old, new, texts):
    record, _ = _record(monkeypatch, tmp_path, old, new)
    assert (record["old_text"], record["new_text"]) == texts
    assert "Qw3rTy77" not in json.dumps(record)


_BLOCK = ["-----BEGIN PRIVATE KEY-----", "MIIEvQ%s", "-----END PRIVATE KEY-----"]


@pytest.mark.parametrize("shape", [
    "\n".join, lambda rows: _pretty({"chiave": rows}), lambda rows: json.dumps({"testo": "\n".join(rows)}),
    lambda rows: "log: avvio\n" + "\n".join(rows) + "\nfine\n"])
@pytest.mark.parametrize("rules", [None, {"whitespace": True}])
def test_line_of_a_private_key_is_not_shown(monkeypatch, tmp_path, shape, rules):
    """La riga che cambia, da sola, è un testo qualunque: conta il blocco in cui sta."""
    old, new = (shape([row % value if "%" in row else row for row in _BLOCK]) for value in ("Qw3rTy77", SECRET_VALUE))
    record, _ = _record(monkeypatch, tmp_path, old, new, *([rules] if rules else []))
    assert record["status"] == "different"
    assert SECRET_VALUE not in json.dumps(record) and "Qw3rTy77" not in json.dumps(record), record


def test_command_written_as_text_does_not_show_its_password(port):
    port.keys["new"] = ["node nuovo.js --password Qw3rTy77 --modo x"]
    port.code()
    code, data = port.harness()
    message = json.dumps(data, ensure_ascii=False)
    assert code != 0 and "serve una lista" in message and "nuovo.js" in message and "Qw3rTy77" not in message


def test_value_named_only_on_the_other_side_is_not_shown(monkeypatch, tmp_path):
    """Il nuovo ha perso il nome accanto al valore: da solo non sembrerebbe un segreto."""
    old, new = json.dumps({"x": 'r: ["pin", "Qw3rTy77"]'}), json.dumps({"x": [32, "Qw3rTy77"]})
    for pair in ((old, new), (new, old)):
        record, _ = _record(monkeypatch, tmp_path, *pair)
        assert record["where"] == "/x" and "Qw3rTy77" not in json.dumps(record), record
    old, new = {"x": [["pin", "Qw3rTy77"]]}, {"x": [[32, "Zk9vQ2rT"]]}  # l'elemento si mostra intero
    record, _ = _record(monkeypatch, tmp_path, json.dumps(old), json.dumps(new), {"unordered": ["/x"]})
    assert record["where"] == "/x/*" and SECRET_VALUE not in json.dumps(record), record


def test_personal_data_is_searched_in_what_is_shown(monkeypatch, tmp_path):
    """Un segreto lungo, una volta coperto, porta nel testo mostrato ciò che gli stava dopo."""
    old = f"token={'x' * 6000} mario@acme.it a\n"
    record, _ = _record(monkeypatch, tmp_path, old, old.replace(" a\n", " b\n"))
    assert "acme" not in json.dumps(record) and "dati personali" in record["old_text"]


# ---------------------------------------------------------------- messaggi

@pytest.mark.parametrize("old", ["node prove/ordine_n.js", ["node prove/ordine_n.js"]])
def test_command_written_as_one_text(port, old):
    port.code()
    port.keys["old"] = old
    code, data = port.harness()
    assert code == 2 and codes(data) == {"CONFIG_INVALID"}
    assert "`[node, prove/ordine_n.js]`" in data["details"][0]["message"]


def test_new_that_always_fails_is_said(port):
    port.keys["sources"] = SOURCES
    port.code(new="import manca_del_tutto\n")
    code, data = port.harness()
    assert code == 1 and "OUTPUT_DIFFERS" in codes(data)
    said = [d for d in data["details"] if "fallisce in tutti i casi" in d["message"]]
    assert len(said) == 1 and "a mano" in said[0]["message"]
    assert any("fallisce in tutti i casi" in d["message"] for d in port.report()[1]["details"])
    assert "fallisce in tutti i casi" in _standing(port)
    port.code(new="import sys\nn = int(sys.stdin.read())\nprint(n * 2)\nsys.exit(n > 1)\n")
    assert not any("tutti i casi" in d["message"] for d in port.harness()[1]["details"])


@pytest.mark.parametrize("body", ["print(json.dumps({'n': n}, indent=1))", "print(n)"])
def test_line_ends_alone_do_not_raise_the_alarm(port, body):
    """Su Windows Python scrive CRLF e Node LF: se l'avviso esce sempre, si impara a ignorarlo."""
    code = "import sys, json\nsys.stdout.reconfigure(newline='{}')\nn = int(sys.stdin.read())\n"
    port.code(*(code.format(end) + body + "\n" for end in ("\\r\\n", "\\n")))
    (port.root / "r.yaml").write_text("whitespace: true\n", encoding="utf-8")
    code, data = port.harness("--normalize", "r.yaml")
    assert code == 0 and data["rules"].get("whitespace"), data
    messages = [d["message"] for d in data["details"]]
    assert not any("nascondano una differenza vera" in m for m in messages)
    assert any("3 casi" in m and "fine riga" in m for m in messages)  # ma si dichiara
