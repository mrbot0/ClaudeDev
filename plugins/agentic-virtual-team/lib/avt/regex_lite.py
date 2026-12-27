"""Espressioni regolari di uno schema (`pattern`), con costo lineare nel testo.

Il modulo `re` torna sui suoi passi: un'espressione presa da un contratto (`^(a+)+$`) potrebbe
bloccare lo script. Qui l'espressione si legge con l'analizzatore di `re` e si esegue come automa,
tenendo l'insieme degli stati possibili. La semantica e quella di ECMAScript senza opzioni: `\\d` e
`\\w` sono ASCII, `$` e la fine del testo. Cio che l'automa non sa fare (riferimenti
all'indietro, lookaround, opzioni) si dichiara con `Unsupported`, non si approssima."""
import re
import warnings
from collections.abc import Callable

try:
    from re import _parser as _sre
except ImportError:  # Python 3.10
    import sre_parse as _sre

MAX_PATTERN_CHARS = 2000
MAX_STATES = 5000
_LINE_ENDS = "\n\r\u2028\u2029"
_SPACES = frozenset("\t\n\v\f\r \xa0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008"
                    "\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff")
# `re` e ECMAScript le leggono in modo diverso: `[]`, `[^]`, `{,3}`, `(?P<n>...)`, `\a`
_TOKEN = re.compile(r"\\(.)|\[\^?(\]?)|\]|(\{,|\(\?P)", re.DOTALL)
# gli errori di `re` che sono tali anche in ECMAScript; gli altri possono essere solo suoi
_WRONG = re.compile(r"missing \), unterminated subpattern|unbalanced parenthesis"
                    r"|unterminated character set|bad escape \(end of pattern\)"
                    r"|min repeat greater than max repeat")


class Unsupported(ValueError):
    """Costrutto valido ma non gestito."""


def _is_word(char: str) -> bool:
    return char.isascii() and (char.isalnum() or char == "_")


_CATEGORIES = {
    "CATEGORY_DIGIT": lambda c: "0" <= c <= "9",
    "CATEGORY_NOT_DIGIT": lambda c: not "0" <= c <= "9",
    "CATEGORY_SPACE": _SPACES.__contains__,
    "CATEGORY_NOT_SPACE": lambda c: c not in _SPACES,
    "CATEGORY_WORD": _is_word,
    "CATEGORY_NOT_WORD": lambda c: not _is_word(c),
}


def _refuse_ambiguous(source: str) -> None:
    inside = False
    for token in _TOKEN.finditer(source):
        text = token[0]
        if text[0] == "\\":
            wrong = token[1] == "a"
        elif text[0] == "[":
            wrong = not inside and bool(token[2])
            inside = True
        elif text == "]":
            wrong = inside = False
        else:
            wrong = not inside
        if wrong:
            raise Unsupported(f"{text} non ha lo stesso senso ovunque")


def _member(items) -> Callable[[str], bool]:
    """Appartenenza a una classe `[...]`."""
    negated, chars, ranges, categories = False, set(), [], []
    for op, value in items:
        name = str(op)
        if name == "NEGATE":
            negated = True
        elif name == "LITERAL":
            chars.add(chr(value))
        elif name == "RANGE":
            ranges.append((chr(value[0]), chr(value[1])))
        elif name == "CATEGORY" and str(value) in _CATEGORIES:
            categories.append(_CATEGORIES[str(value)])
        else:
            raise Unsupported(name)
    return lambda c: negated != (c in chars or any(a <= c <= b for a, b in ranges)
                                 or any(test(c) for test in categories))


class Pattern:
    """Automa di un'espressione: `Unsupported` se usa altro o se solo `re` non la legge,
    `re.error` se e sbagliata comunque."""

    def __init__(self, source: str) -> None:
        if len(source) > MAX_PATTERN_CHARS:
            raise Unsupported(f"oltre {MAX_PATTERN_CHARS} caratteri")
        _refuse_ambiguous(source)
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                tree = _sre.parse(source)
            if tree.state.flags & ~re.UNICODE:
                raise Unsupported("opzioni")
            # stato: ("char", prova, successivo) | ("split", [successivi]) | ("at", nome, successivo)
            self.states: list[tuple | None] = [("match",)]
            self.start = self._sequence(tree, 0)
        except re.error as exc:
            if _WRONG.match(exc.msg):
                raise
            raise Unsupported(str(exc)) from None
        except OverflowError as exc:
            raise Unsupported(str(exc)) from None
        except RecursionError:
            raise Unsupported("annidamento troppo profondo") from None

    def _add(self, state: tuple | None) -> int:
        if len(self.states) >= MAX_STATES:
            raise Unsupported("troppo grande")
        self.states.append(state)
        return len(self.states) - 1

    def _sequence(self, items, after: int) -> int:
        """Stato iniziale di una sequenza che prosegue in `after`: si costruisce dalla fine."""
        for op, value in reversed(list(items)):
            after = self._one(str(op), value, after)
        return after

    def _one(self, op: str, value, after: int) -> int:
        if op == "LITERAL":
            return self._add(("char", chr(value).__eq__, after))
        if op == "NOT_LITERAL":
            return self._add(("char", chr(value).__ne__, after))
        if op == "ANY":
            return self._add(("char", lambda c: c not in _LINE_ENDS, after))
        if op == "IN":
            return self._add(("char", _member(value), after))
        if op == "AT" and str(value) in ("AT_BEGINNING", "AT_END", "AT_BOUNDARY",
                                         "AT_NON_BOUNDARY"):
            return self._add(("at", str(value), after))
        if op == "BRANCH":
            return self._add(("split", [self._sequence(b, after) for b in value[1]]))
        if op == "SUBPATTERN" and not value[1] and not value[2]:
            return self._sequence(value[3], after)
        if op in ("MAX_REPEAT", "MIN_REPEAT"):
            low, high, body = value
            if high == _sre.MAXREPEAT:
                loop = self._add(None)
                self.states[loop] = ("split", [self._sequence(body, loop), after])
                after = loop
            else:
                end = after
                for _ in range(high - low):
                    after = self._add(("split", [self._sequence(body, after), end]))
            for _ in range(low):
                self._add(("split", []))  # anche un corpo vuoto conta nel tetto
                after = self._sequence(body, after)
            return after
        raise Unsupported(op)

    def _holds(self, name: str, text: str, at: int) -> bool:
        if name == "AT_BEGINNING":
            return at == 0
        if name == "AT_END":
            return at == len(text)
        boundary = (at > 0 and _is_word(text[at - 1])) != (at < len(text) and _is_word(text[at]))
        return boundary == (name == "AT_BOUNDARY")

    def search(self, text: str, charge: Callable[[int], None] = lambda n: None) -> bool:
        """Vero se l'espressione si trova in un punto qualunque del testo. `charge` riceve gli
        stati visitati a ogni carattere e puo fermare la ricerca con un'eccezione."""
        waiting: list[int] = []
        for at in range(len(text) + 1):
            stack, seen, moving = [*waiting, self.start], set(), []
            while stack:
                index = stack.pop()
                if index in seen:
                    continue
                seen.add(index)
                state = self.states[index]
                if state[0] == "match":
                    return True
                if state[0] == "split":
                    stack.extend(state[1])
                elif state[0] == "char":
                    moving.append(state)
                elif self._holds(state[1], text, at):
                    stack.append(state[2])
            charge(len(seen))
            if at < len(text):
                waiting = [after for _, test, after in moving if test(text[at])]
        return False
