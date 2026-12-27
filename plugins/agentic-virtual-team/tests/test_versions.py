"""Versioni e intervalli dei gestori di pacchetti, e JSON con commenti."""
import time

import pytest

from avt import jsonc, versions


@pytest.mark.parametrize("eco,old,new,expected", [
    ("npm", "1.0.0", "1.0.1", "patch"), ("npm", "1.0.0", "1.2.0", "minor"),
    ("npm", "1.9.9", "2.0.0", "major"), ("npm", "0.2.0", "0.2.5", "patch"),
    ("npm", "0.2.0", "0.3.0", "major"), ("npm", "0.0.1", "0.0.2", "major"),
    ("npm", "2.0.0", "1.0.0", None), ("npm", "1.0.0", "1.0.0", None), ("npm", "x", "1.0.0", None),
    ("python", "2.30", "2.32.3", "minor"), ("python", "2.32", "2.32.0.post1", "patch"),
    ("python", "1.0rc1", "1.0", "patch"), ("python", "2024.1", "2025.1", "major"),
    ("go", "v1.2.3", "v1.3.0", "minor"), ("go", "v2.0.0+incompatible", "v3.0.0+incompatible", "major"),
])
def test_step(eco, old, new, expected):
    assert versions.step(eco, old, new) == expected


@pytest.mark.parametrize("eco,version,spec,expected", [
    ("npm", "1.5.0", "^1.2.3", True), ("npm", "2.0.0", "^1.2.3", False),
    ("npm", "0.3.0", "^0.2.0", False), ("npm", "1.2.9", "~1.2.3", True),
    ("npm", "1.3.0", "~1.2", False), ("npm", "1.2.3", "1.x", True), ("npm", "9.9.9", "*", True),
    ("npm", "3.0.0", "^1.0.0 || >=3 <4", True), ("npm", "1.4.0", "1.2.0 - 1.4", True),
    ("npm", "1.5.0", "1.2.0 - 1.4", False), ("npm", "1.0.0", "", True),
    ("npm", "1.0.0", "latest", None), ("npm", "2.0.0-rc.1", "^2.0.0", None),
    ("npm", "2.0.0-rc.1", "2.0.0-rc.1", True), ("npm", "1.0.0", ">= 1.0.0", True),
    ("cargo", "1.9.0", "1.2", True), ("cargo", "0.3.0", "0.2", False),
    ("cargo", "1.2.0", "=1.2.3", False), ("cargo", "1.5.0", ">=1.2, <1.5", False),
    ("python", "2.32.3", ">=2.0,<3", True), ("python", "3.0", ">=2.0,<3", False),
    ("python", "1.4.5", "~=1.4.2", True), ("python", "1.5", "~=1.4.2", False),
    ("python", "1.4", "==1.4.0", True), ("python", "1.4.9", "==1.4.*", True),
    ("python", "1.4.9", "!=1.4.*", False), ("python", "1.0", "", True),
    ("python", "1.0", "^1.0", None), ("go", "v1.3.0", "v1.2.0", True),
])
def test_satisfies(eco, version, spec, expected):
    assert versions.satisfies(eco, version, spec) is expected


def test_disjoint_only_when_certain():
    assert versions.disjoint("python", ">=2", "<2")
    assert versions.disjoint("npm", "^1.0.0", "^2.0.0")
    assert not versions.disjoint("python", ">=2", ">=1,<3")
    assert not versions.disjoint("npm", "^1.0.0", "latest")
    assert not versions.disjoint("go", "v1.0.0", "v2.0.0")


def test_prerelease_and_order():
    assert versions.is_prerelease("npm", "1.0.0-beta.2") and versions.is_prerelease("python", "2.0b1")
    assert not versions.is_prerelease("python", "2.0.post1")
    order = ["1.0.dev1", "1.0a1", "1.0rc1", "1.0", "1.0.post1", "1.1"]
    assert sorted(reversed(order), key=lambda v: versions.parse("python", v)) == order


def test_exact():
    assert versions.is_exact("python", "==1.2") and versions.is_exact("npm", "1.2.3")
    assert not versions.is_exact("python", "==1.*") and not versions.is_exact("npm", "^1.2.3")


def test_huge_text_is_refused_quickly():
    start = time.monotonic()
    for text in ("1." * 200_000, ">=1," * 100_000, "^" * 300_000, "1.0" + "-" * 900):
        for eco in ("npm", "python", "cargo", "go"):
            versions.parse(eco, text)
            versions.ranges(eco, text)
    assert time.monotonic() - start < 2


def test_jsonc():
    text = '{// uno\n "a": "x // no", /* due\n */ "b": [1, 2, ], "c": ",}",\n}'
    assert jsonc.loads(text) == {"a": "x // no", "b": [1, 2], "c": ",}"}
    for bad in ("", "{", '{"a": "', "/*", '{"a": 1,,}'):
        with pytest.raises(ValueError):
            jsonc.loads(bad)
    start = time.monotonic()
    with pytest.raises(ValueError):
        jsonc.loads("/*" * 500_000)
    assert time.monotonic() - start < 3
