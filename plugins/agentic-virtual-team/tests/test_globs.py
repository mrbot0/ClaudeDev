import pytest

from avt.globs import match, match_any


@pytest.mark.parametrize("pattern,path", [
    ("**/*.sql", "a.sql"),
    ("**/*.sql", "db/x/a.sql"),
    (".github/workflows/**", ".github/workflows/ci.yml"),
    ("**/migrations/**", "app/migrations/0001.py"),
    ("**/requirements*.txt", "requirements-dev.txt"),
    ("**/*.tsx", "src\\a.tsx"),
    ("src/?.py", "src/a.py"),
])
def test_match_true(pattern, path):
    assert match(pattern, path)


@pytest.mark.parametrize("pattern,path", [
    ("*.sql", "db/a.sql"),
    ("**/Dockerfile", "Dockerfile.dev"),
    ("src/?.py", "src/ab.py"),
    ("src/?.py", "src//.py"),
    ("*.SQL", "a.sql"),
    ("a.b", "axb"),
])
def test_match_false(pattern, path):
    assert not match(pattern, path)


def test_match_any():
    assert match_any(["*.md", "**/*.sql"], "db/a.sql")
    assert not match_any(["*.md"], "db/a.sql")
    assert not match_any([], "a.sql")
