"""Brief di task e pacchetti di revisione (skill wave-execution)."""
import re
import subprocess
from pathlib import Path

from avt import paths, tools, waves
from avt.errors import AvtError
from avt.locking import atomic_write_text
from avt.result import Detail

_SAFE_TASK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _relative(root: Path, path: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _check_task_name(task: str, code: str, status: str) -> None:
    if not _SAFE_TASK.match(task):
        raise AvtError(code, f"ID del task non valido: {task!r}", status=status)


def write_brief(root: Path, wave_file: Path, task_id: str) -> tuple[Path, list[Detail]]:
    """Scrive `stato/wave/<task>.brief.md`; task assente → TASK_NOT_FOUND."""
    root = Path(root)
    wave_file = Path(wave_file)
    if not wave_file.is_absolute():
        wave_file = root / wave_file
    wave = waves.parse_wave(wave_file)
    task = wave.tasks.get(task_id)
    if task is None:
        raise AvtError("TASK_NOT_FOUND",
                       f"Il task {task_id} non è nel file di wave {wave.id}.", status="fail")
    _check_task_name(task_id, "TASK_NOT_FOUND", "fail")

    wave_dir = paths.area_path(root, "wave", create=True)
    practice = sorted(p for p in wave_dir.glob(f"{wave.id}-buone-pratiche-*.md") if p.is_file())
    details: list[Detail] = []
    if practice:
        practice_lines = [f"- {_relative(root, p)}" for p in practice]
    else:
        practice_lines = ["- nessuno"]
        details.append(Detail("NO_PRACTICE_BRIEF", "warning",
                              f"Nessun brief delle buone pratiche per {wave.id}.",
                              _relative(root, wave_dir)))

    parts = [
        f"# Brief del task {task_id}",
        "",
        f"Wave: {wave.id} · File di wave: {_relative(root, wave_file)}",
        "",
        task.text,
        "",
        "## Vincoli globali",
        wave.sections.get("Vincoli globali", ""),
        "",
        "## Riceve dalle wave precedenti",
        wave.sections.get("Riceve dalle wave precedenti", ""),
        "",
        "## Brief delle buone pratiche",
        *practice_lines,
    ]
    out = wave_dir / f"{task_id}.brief.md"
    atomic_write_text(out, "\n".join(parts) + "\n")
    return out, details


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    git = tools.which("git")
    if git is None:
        raise AvtError("GIT_MISSING", "git non è installato.", status="not_run")
    return subprocess.run([git, "-C", str(root), *args], capture_output=True)


def _text(proc: subprocess.CompletedProcess) -> str:
    return proc.stdout.decode("utf-8", errors="replace").strip("\n")


def _resolve(root: Path, ref: str, label: str) -> str:
    if ref.startswith("-"):
        raise AvtError("BASE_INVALID", f"Riferimento {label} non valido: {ref}", status="fail")
    proc = _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    if proc.returncode != 0:
        raise AvtError("BASE_INVALID", f"Riferimento {label} non valido: {ref}", status="fail")
    return _text(proc)


def _run(root: Path, *args: str) -> str:
    proc = _git(root, *args)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise AvtError("GIT_FAILED", f"git {args[0]} non riuscito: {err}")
    return _text(proc)


def write_package(root: Path, base: str, head: str, task: str) -> tuple[Path, dict]:
    """Scrive `stato/wave/<task>-<head7>.package.md`; restituisce percorso e conteggi."""
    root = Path(root)
    _check_task_name(task, "TASK_ID_INVALID", "fail")
    base_sha = _resolve(root, base, "base")
    head_sha = _resolve(root, head, "head")
    if _git(root, "merge-base", "--is-ancestor", base_sha, head_sha).returncode != 0:
        raise AvtError("BASE_INVALID", "La base non è un antenato di head.", status="fail")
    rng = f"{base_sha}..{head_sha}"
    stat = _run(root, "diff", "--no-color", "--no-ext-diff", "--stat", rng)
    if not stat.strip():
        raise AvtError("EMPTY_DIFF", f"Nessuna differenza tra {base_sha[:7]} e {head_sha[:7]}.",
                       status="fail")
    log = _run(root, "log", "--oneline", rng)
    files = _run(root, "diff", "--no-color", "--no-ext-diff", "--name-only", rng)
    diff = _run(root, "diff", "--no-color", "--no-ext-diff", "-U10", rng)
    text = (f"# Pacchetto di revisione {task}\n\n- base: {base_sha}\n- head: {head_sha}\n\n"
            f"## Commit\n```\n{log}\n```\n\n## Statistiche\n```\n{stat}\n```\n\n"
            f"## Diff\n```diff\n{diff}\n```\n")
    out = paths.area_path(root, "wave", create=True) / f"{task}-{head_sha[:7]}.package.md"
    atomic_write_text(out, text)
    return out, {"commits": len(log.splitlines()),
                 "files": len([f for f in files.splitlines() if f.strip()])}
