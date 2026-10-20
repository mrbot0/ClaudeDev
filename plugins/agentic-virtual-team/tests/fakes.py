"""Sostituto di `avt.tools.run` per i test: nessuno strumento esterno vero parte.

Uso:
    fake = FakeRunner(monkeypatch)            # installa al posto di avt.tools.run
    fake.set("mypy", returncode=1, stdout="a.py:1: error")
    ... codice che chiama tools.run ...
    fake.calls   # [(argv, cwd), ...]
    fake.argvs("mypy")

Lo strumento si riconosce dal nome di argv[0] senza cartella ne estensione (`C:/x/mypy.exe` ->
`mypy`). Uno strumento senza risposta preparata risulta mancante (`missing=True`).
"""

from pathlib import Path

from avt import tools


def tool_name(argv) -> str:
    return Path(str(argv[0])).stem.lower() if argv else ""


class FakeRunner:
    def __init__(self, monkeypatch=None):
        self.calls: list[tuple[list[str], Path]] = []
        self._prepared: dict[str, dict] = {}
        if monkeypatch is not None:
            self.install(monkeypatch)

    def install(self, monkeypatch) -> "FakeRunner":
        monkeypatch.setattr(tools, "run", self)
        return self

    def set(self, name: str, returncode: int | None = 0, stdout: str = "", stderr: str = "",
            timed_out: bool = False, truncated: bool = False, missing: bool = False
            ) -> "FakeRunner":
        """Prepara la risposta per lo strumento `name` (vale per tutte le sue chiamate)."""
        self._prepared[name.lower()] = {
            "returncode": returncode, "stdout": stdout, "stderr": stderr,
            "timed_out": timed_out, "truncated": truncated, "missing": missing}
        return self

    def argvs(self, name: str) -> list[list[str]]:
        return [argv for argv, _ in self.calls if tool_name(argv) == name.lower()]

    def __call__(self, argv, cwd, timeout_s, env=None) -> tools.ToolRun:
        argv = [str(a) for a in argv]
        self.calls.append((argv, Path(cwd)))
        name = tool_name(argv)
        spec = self._prepared.get(name)
        if spec is None:
            spec = {"returncode": None, "stdout": "", "stderr": "", "timed_out": False,
                    "truncated": False, "missing": True}
        return tools.ToolRun(name=name, argv=argv, duration_ms=0, **spec)
