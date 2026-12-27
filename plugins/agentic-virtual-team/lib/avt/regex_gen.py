"""Testi che rispettano un'espressione regolare, dall'automa di `regex_lite`.

Prima si sceglie una lunghezza possibile, poi un carattere alla volta tra quelli da cui il testo puo
ancora finire con quella lunghezza. Le scelte dipendono solo dal linguaggio dell'espressione, mai da
come l'automa e costruito: l'analizzatore di `re` cambia tra le versioni di Python e i dati generati
devono restare gli stessi. Chi chiama riconvalida sempre il risultato: `\\b` qui si suppone vero."""
from collections.abc import Callable

from .regex_lite import Pattern

# prima lettere e cifre, poi gli altri segni ASCII, poi lettere accentate, infine tabulazione e a capo
_TIERS = ("abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ",
          "".join(c for c in map(chr, range(0x20, 0x7F)) if not c.isalnum()),
          "".join(map(chr, range(0xC0, 0x180))), "\t\n")
_SPREAD = 8  # tra quante lunghezze possibili si sceglie
_SEARCH = 300  # lunghezze provate oltre la minima


class TextFor:
    def __init__(self, pattern: Pattern) -> None:
        self.states, self.start = pattern.states, pattern.start
        self._before: list[list[int]] = [[] for _ in self.states]
        for index, state in enumerate(self.states):
            for after in state[1] if state[0] == "split" else state[2:]:
                self._before[after].append(index)
        self._layers: list[set[int]] = []  # [k]: stati da cui si finisce con altri k caratteri
        self._chars: dict[int, frozenset[str]] = {}
        self._choices: dict[frozenset[int], str] = {}

    def _layer(self, count: int, charge: Callable[[int], None]) -> set[int]:
        while len(self._layers) <= count:
            size = len(self._layers)
            stack = [0] if not size else [i for after in self._layers[-1] for i in self._before[after]
                                          if self.states[i][0] == "char"]
            layer: set[int] = set()
            while stack:
                index = stack.pop()
                if index in layer:
                    continue
                layer.add(index)
                for before in self._before[index]:
                    state = self.states[before]
                    if state[0] == "split" or (state[0] == "at" and (state[1] != "AT_END" or not size)):
                        stack.append(before)
            self._layers.append(layer)
            charge(1 + len(layer))
        return self._layers[count]

    def _waiting(self, indexes: list[int], first: bool, last: bool) -> tuple[list[int], bool]:
        """(stati che aspettano un carattere, vero se l'espressione puo essere finita)."""
        stack, seen, moving = list(indexes), set(), []
        while stack:
            index = stack.pop()
            if index in seen:
                continue
            seen.add(index)
            state = self.states[index]
            if state[0] == "split":
                stack.extend(state[1])
            elif state[0] == "char":
                moving.append(index)
            elif state[0] == "at" and (first or state[1] != "AT_BEGINNING") and (
                    last or state[1] != "AT_END"):
                stack.append(state[2])
        return moving, 0 in seen

    def _allowed(self, usable: frozenset[int]) -> str:
        """I caratteri ammessi da almeno uno degli stati, dal primo gruppo che ne ha."""
        if usable not in self._choices:
            for index in usable:
                if index not in self._chars:
                    test = self.states[index][1]
                    self._chars[index] = frozenset(c for tier in _TIERS for c in tier if test(c))
            sets = [self._chars[index] for index in usable]
            groups = ("".join(c for c in tier if any(c in s for s in sets)) for tier in _TIERS)
            self._choices[usable] = next(filter(None, groups), "")
        return self._choices[usable]

    def make(self, rng, low: int, high: int | None, charge: Callable[[int], None]) -> str | None:
        """Un testo lungo tra `low` e `high`, o `None` se non ne trova."""
        top = low + _SEARCH if high is None else min(high, low + _SEARCH)
        sizes = []
        for size in range(low, top + 1):
            if self.start in self._layer(size, charge):
                sizes.append(size)
                if len(sizes) == _SPREAD:
                    break
        if not sizes:
            return None
        size = rng.choice(sizes)
        out: list[str] = []
        waiting = [self.start]
        for left in range(size - 1, -1, -1):
            moving, _ = self._waiting(waiting, not out, False)
            charge(1 + len(moving))
            layer = self._layer(left, charge)
            usable = frozenset(i for i in moving if self.states[i][2] in layer)
            chars = self._allowed(usable)
            if not chars:
                return None
            out.append(rng.choice(chars))
            waiting = [self.states[i][2] for i in usable if out[-1] in self._chars[i]]
        return "".join(out) if self._waiting(waiting, not out, True)[1] else None
