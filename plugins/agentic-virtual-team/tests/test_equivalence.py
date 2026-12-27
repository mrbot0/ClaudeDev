"""Confronto vecchio/nuovo e rapporto delle differenze (Q9, Q10, Q12)."""
import json
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest
import yaml

from avt import equivalence, normalize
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
