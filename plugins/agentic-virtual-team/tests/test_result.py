import argparse
import json
import subprocess
import sys
from pathlib import Path

from avt.errors import AvtError
from avt.result import Detail, Result, Status, run_cli


def test_result_json_shape(capsys):
    p = argparse.ArgumentParser()
    code = run_cli("demo", "1.0.0", p,
                   lambda a: Result("demo", "1.0.0", Status.FAIL, "1 problema",
                                    [Detail("X_BAD", "error", "male", "a.py")], extra={"items": [1]}),
                   argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 1
    assert out["status"] == "fail" and out["details"][0]["code"] == "X_BAD"
    assert out["details"][0]["where"] == "a.py"
    assert out["items"] == [1] and isinstance(out["duration_ms"], int)
    assert out["tool"] == "demo" and out["version"] == "1.0.0"


def test_avt_error_maps_to_status(capsys):
    def handler(a):
        raise AvtError("STATE_LOCKED", "stato bloccato")

    code = run_cli("demo", "1.0.0", argparse.ArgumentParser(), handler, argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 2
    assert out["status"] == "error"
    assert out["details"][0]["code"] == "STATE_LOCKED"
    assert out["details"][0]["message"] == "stato bloccato"


def test_avt_error_custom_status(capsys):
    def handler(a):
        raise AvtError("NOPE", "non eseguito", status="not_run")

    code = run_cli("demo", "1.0.0", argparse.ArgumentParser(), handler, argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 3 and out["status"] == "not_run"


def test_unexpected_exception_is_internal_error(capsys):
    def handler(a):
        raise ValueError("boom")

    code = run_cli("demo", "1.0.0", argparse.ArgumentParser(), handler, argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 2
    assert out["status"] == "error"
    assert out["details"][0]["code"] == "INTERNAL_ERROR"


def test_bad_arguments_are_args_invalid(capsys):
    p = argparse.ArgumentParser()
    p.add_argument("--name", required=True)
    called = []
    code = run_cli("demo", "1.0.0", p, lambda a: called.append(1), argv=[])
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert code == 2
    assert out["status"] == "error"
    assert out["details"][0]["code"] == "ARGS_INVALID"
    assert called == []


def test_not_run_exit_code(capsys):
    code = run_cli("demo", "1.0.0", argparse.ArgumentParser(),
                   lambda a: Result("demo", "1.0.0", Status.NOT_RUN, "niente"), argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 3 and out["status"] == "not_run"


def test_pass_exit_code_and_defaults_not_shared(capsys):
    r1 = Result("d", "1", Status.PASS, "ok")
    r2 = Result("d", "1", Status.PASS, "ok")
    r1.details.append(Detail("A", "info", "m"))
    r1.extra["k"] = 1
    assert r2.details == [] and r2.extra == {}
    code = run_cli("demo", "1.0.0", argparse.ArgumentParser(),
                   lambda a: Result("demo", "1.0.0", Status.PASS, "ok"), argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["details"] == []


def test_non_ascii_not_escaped(capsys):
    run_cli("demo", "1.0.0", argparse.ArgumentParser(),
            lambda a: Result("demo", "1.0.0", Status.PASS, "perché è così"), argv=[])
    raw = capsys.readouterr().out
    assert "perché è così" in raw


def test_subparser_error_is_args_invalid(capsys):
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    go = sub.add_parser("go")
    go.add_argument("--n", required=True)
    code = run_cli("demo", "1.0.0", p, lambda a: Result("demo", "1.0.0", Status.PASS, "ok"),
                   argv=["go"])
    out = json.loads(capsys.readouterr().out)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_missing_subcommand_is_args_invalid(capsys):
    p = argparse.ArgumentParser()
    p.add_subparsers(dest="cmd", required=True).add_parser("go")
    code = run_cli("demo", "1.0.0", p, lambda a: None, argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 2 and out["details"][0]["code"] == "ARGS_INVALID"


def test_handler_returning_none_is_internal_error(capsys):
    code = run_cli("demo", "1.0.0", argparse.ArgumentParser(), lambda a: None, argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 2 and out["details"][0]["code"] == "INTERNAL_ERROR"


def test_non_serializable_extra_does_not_crash(capsys):
    from pathlib import Path
    code = run_cli("demo", "1.0.0", argparse.ArgumentParser(),
                   lambda a: Result("demo", "1.0.0", Status.PASS, "ok", extra={"p": Path("a/b")}),
                   argv=[])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out["p"] == str(Path("a/b"))


def test_lone_surrogate_still_gives_json():
    lib = str(Path(__file__).resolve().parent.parent / "lib")
    program = (f"import sys, argparse; sys.path.insert(0, {lib!r})\n"
               "from avt.result import Result, Status, run_cli\n"
               "sys.exit(run_cli('demo', '1', argparse.ArgumentParser(),"
               " lambda a: Result('demo', '1', Status.FAIL, 'nome \\ud800 fine'), argv=[]))")
    done = subprocess.run([sys.executable, "-c", program], capture_output=True)
    assert done.returncode == 1
    assert json.loads(done.stdout.decode("utf-8"))["summary"] == "nome ? fine"


def test_unexpected_error_does_not_leak_text(capsys):
    """Il messaggio di un errore imprevisto può citare dati letti: su stderr solo tipo e posizioni,
    nel JSON il messaggio ripulito e corto."""
    def handler(args):
        try:
            raise ValueError("riga segreta del documento")
        except ValueError as exc:
            raise RuntimeError("password=Segreta123 " + "x" * 5000) from exc
    code = run_cli("demo", "1.0.0", argparse.ArgumentParser(), handler, argv=[])
    cap = capsys.readouterr()
    out = json.loads(cap.out)
    assert code == 2 and out["details"][0]["code"] == "INTERNAL_ERROR"
    assert "Segreta123" not in cap.out + cap.err and len(out["details"][0]["message"]) < 600
    assert "riga segreta" not in cap.err and "x" * 50 not in cap.err
    assert "RuntimeError" in cap.err and "ValueError" in cap.err and "test_result.py:" in cap.err
