"""Risultati dei test in JUnit XML, letti come ingresso ostile (M8 del piano 2A).

Il parser expat lavora a eventi: nessun albero in memoria, tetti su annidamento e numero di test.
Un DTD puo stare solo prima dell'elemento radice e si rifiuta appena si apre, quindi prima che
un'entita possa essere dichiarata o espansa e prima di leggere qualunque risultato. Il testo si
passa gia decodificato da UTF-8: la codifica dichiarata nel file non conta e non nasconde nulla."""

import re
from dataclasses import dataclass, field
from pathlib import Path
from xml.parsers import expat

from avt import inputs
from avt.errors import AvtError
from avt.text import clip

MAX_CASES = 100_000
MAX_DEPTH = 100
MAX_ERRORS = 10  # errori fuori dai test ricordati
_NAME_CHARS = 1000
_MESSAGE_CHARS = 2000  # chi mostra il messaggio lo taglia, dopo aver tolto le credenziali
_COUNT = re.compile(r"\s*([0-9]{1,9})\s*")

_RANK = {"passed": 0, "flaky": 1, "skipped": 2, "failed": 3}
_OUTCOME = {"failure": "failed", "error": "failed", "skipped": "skipped",
            "flakyFailure": "flaky", "flakyError": "flaky"}
# valori di `status`/`result` che non smentiscono un test verde; ogni altro valore (`notrun`,
# `disabled`, `inconclusive`...) vale come non eseguito
_DONE = {"", "run", "completed", "executed", "passed", "pass", "success", "successful",
         "succeeded", "ok", "fixed"}
_RED = {"failed", "fail", "failure", "error", "broken"}
_SPACES = re.compile(r"\s+")


@dataclass
class Case:
    name: str
    classname: str = ""
    file: str = ""
    outcome: str = "passed"  # passed | flaky (verde solo dopo una ripetizione) | skipped | failed
    message: str = ""
    suite: int = 0  # numero d'ordine della suite nel file: due browser, due suite

    def worsen(self, outcome: str) -> None:
        if _RANK[outcome] > _RANK[self.outcome]:
            self.outcome = outcome


@dataclass
class Report:
    cases: list[Case] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)  # errori fuori dai test, i primi MAX_ERRORS
    errors_total: int = 0


@dataclass
class _Suite:
    """Conti dichiarati negli attributi di una suite e conti veri, comprese le suite interne."""
    declared_tests: int
    declared_red: int
    tests: int = 0
    red: int = 0
    reported: bool = False  # la mancanza e gia segnalata


def _declared(attrs: dict, *names: str) -> int:
    matches = (_COUNT.fullmatch(attrs.get(name, "")) for name in names)
    return sum(int(m[1]) for m in matches if m)


def _invalid(label: str, reason: str) -> AvtError:
    return AvtError("RESULTS_INVALID", f"{label}: {reason}", status="fail")


class _Reader:
    def __init__(self, label: str):
        self.label = label
        self.report = Report()
        self.stack: list[str] = []
        self.case: Case | None = None
        self.case_depth = 0
        self.case_red = 0  # elementi di errore del test aperto
        self.suites: list[_Suite] = []
        self.suites_seen = 0
        self.suite = 0
        self.text: list[str] | None = None  # testo dell'elemento di errore aperto
        self.text_size = 0

    def refuse(self, *_args) -> None:
        raise _invalid(self.label, "DTD o entità non ammessi")

    def start(self, tag: str, attrs: dict) -> None:
        tag = tag.rsplit(":", 1)[-1]
        parent = self.stack[-1] if self.stack else None
        if parent is None and tag not in ("testsuites", "testsuite"):
            raise _invalid(self.label, "non è un file di risultati JUnit")
        self.stack.append(tag)
        if len(self.stack) > MAX_DEPTH:
            raise _invalid(self.label, f"elementi annidati oltre {MAX_DEPTH} livelli")
        if tag in ("testsuite", "testsuites") and self.case is None:
            self.suites_seen += 1
            self.suite = self.suites_seen
            self.suites.append(_Suite(_declared(attrs, "tests"),
                                      _declared(attrs, "failures", "errors")))
        elif tag == "testcase":
            if self.case is not None:
                raise _invalid(self.label, "un test dentro un altro test")
            if len(self.report.cases) >= MAX_CASES:
                raise AvtError("INPUT_TOO_LARGE", f"{self.label}: oltre {MAX_CASES} test",
                               status="fail")
            self.case = Case(*(attrs.get(k, "")[:_NAME_CHARS] for k in ("name", "classname",
                                                                         "file")))
            self.case.suite = self.suite
            self.case_depth, self.case_red = len(self.stack), 0
            for key in ("status", "result"):
                value = attrs.get(key, "").strip().lower()
                if value not in _DONE:
                    self.case.worsen("failed" if value in _RED else "skipped")
            self.report.cases.append(self.case)
        elif self.case is not None:
            if parent == "testcase" and tag in _OUTCOME:
                self.case.worsen(_OUTCOME[tag])
                self.case_red += _OUTCOME[tag] == "failed"
                self._open_text(attrs)
        elif parent in ("testsuite", "testsuites") and tag in ("error", "failure"):
            self.report.errors_total += 1
            self.suites[-1].red += 1
            self._open_text(attrs)

    def _close_suite(self) -> None:
        """Una suite che dichiara piu test o piu errori di quelli scritti ha perso dei risultati.
        Si confronta solo per difetto: alcuni strumenti contano due volte un test riuscito con la
        chiusura in errore."""
        suite = self.suites.pop()
        missing = (suite.declared_tests > suite.tests + suite.red
                   or suite.declared_red > suite.red)
        if missing and not suite.reported:
            self.report.errors_total += 1
            if len(self.report.errors) < MAX_ERRORS:
                self.report.errors.append(
                    f"la suite dichiara {suite.declared_tests} test e {suite.declared_red} errori, "
                    f"nel file ci sono {suite.tests} test e {suite.red} errori")
        if self.suites:
            outer = self.suites[-1]
            outer.tests += suite.tests
            outer.red += suite.red
            outer.reported = outer.reported or missing or suite.reported

    def _open_text(self, attrs: dict) -> None:
        self.text, self.text_size = [attrs.get("message", "")[:_MESSAGE_CHARS]], 0

    def data(self, text: str) -> None:
        if self.text is not None and self.text_size < _MESSAGE_CHARS:
            self.text.append(text[:_MESSAGE_CHARS])
            self.text_size += len(text)

    def end(self, tag: str) -> None:
        depth = len(self.stack)
        tag = self.stack.pop()
        if self.case is not None and depth == self.case_depth:
            if self.suites:
                self.suites[-1].tests += 1
                self.suites[-1].red += self.case_red or self.case.outcome == "failed"
            self.case = None
        elif tag in ("testsuite", "testsuites") and self.case is None:
            self._close_suite()
        elif self.text is not None and tag in _OUTCOME:
            message = _SPACES.sub(" ", self.text[0] or "".join(self.text)).strip()[:_MESSAGE_CHARS]
            self.text = None
            if self.case is not None:
                self.case.message = self.case.message or message
            elif len(self.report.errors) < MAX_ERRORS:
                self.report.errors.append(message or "nessun messaggio")


def parse(text: str, label: str) -> Report:
    """I test di un documento JUnit XML. Malformato, con DTD o entità, o con un'altra radice ->
    `fail` `RESULTS_INVALID`; troppi test -> `INPUT_TOO_LARGE`."""
    reader = _Reader(label)
    parser = expat.ParserCreate()
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    parser.StartDoctypeDeclHandler = reader.refuse
    parser.EntityDeclHandler = reader.refuse
    parser.ExternalEntityRefHandler = reader.refuse
    parser.StartElementHandler = reader.start
    parser.EndElementHandler = reader.end
    parser.CharacterDataHandler = reader.data
    parser.buffer_text = True
    try:
        parser.Parse(text, True)
    except expat.ExpatError as exc:
        raise _invalid(label, f"XML non valido ({exc})") from None
    return reader.report


def load(root: Path, arg: str) -> Report:
    """`parse` di un file argomento, con i controlli di `inputs.read_text`."""
    label = f"risultati {clip(arg)}"
    _, text = inputs.read_text(root, arg, label=label, missing_code="INPUT_NOT_FOUND",
                               errors="strict")
    return parse(text, label)
