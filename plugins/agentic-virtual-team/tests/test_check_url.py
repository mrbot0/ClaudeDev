"""`checks_target.check_url` (M1): la guardia comune degli script che contattano un indirizzo."""
import pytest
import yaml

from avt import checks_target
from avt.errors import AvtError

STAGING = "https://staging.example.test"
PRODUCTION = "https://app.example.com"


def _config(root, **data):
    cfg = root / ".team-memory/config"
    cfg.mkdir(parents=True, exist_ok=True)
    (cfg / "project.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")


def _refused(root, url):
    with pytest.raises(AvtError) as exc:
        checks_target.check_url(root, url)
    assert exc.value.status == "fail"
    return exc.value.code, exc.value.message


@pytest.fixture
def project(project_root):
    _config(project_root, environments={"staging": STAGING, "production": PRODUCTION},
            dast_allowlist=[STAGING, "http://127.0.0.1:8000"])
    return project_root


@pytest.mark.parametrize("url,expected", [
    (STAGING, STAGING),
    ("https://staging.example.test:443/api", STAGING + "/api"),
    ("HTTPS://Staging.Example.TEST./api/v1?q=1&r=a@b#x", STAGING + "/api/v1?q=1&r=a@b#x"),
    ("  https://staging.example.test/a  ", STAGING + "/a"),
    ("http://2130706433:8000/salute", "http://127.0.0.1:8000/salute"),
    ("http://127.1:8000", "http://127.0.0.1:8000"),
    # il percorso non puo spostare l'host
    ("https://staging.example.test//evil.example/", STAGING + "//evil.example/"),
    ("https://staging.example.test?u=@evil.example", STAGING + "?u=@evil.example"),
    ("https://staging.example.test#@evil.example/", STAGING + "#@evil.example/"),
])
def test_allowed_url_is_rebuilt(project, url, expected):
    assert checks_target.check_url(project, url) == expected


@pytest.mark.parametrize("url", [
    PRODUCTION, "https://app.example.com:443/x", "http://app.example.com/", "HTTPS://APP.example.com./",
])
def test_production_is_refused(project, url):
    assert _refused(project, url)[0] == "PRODUCTION_TARGET"


def test_production_wins_over_allowlist(project_root):
    _config(project_root, environments={"Production ": "http://127.0.0.1/"},
            dast_allowlist=["http://127.0.0.1/", "http://2130706433/"])
    for url in ("http://127.0.0.1/", "http://2130706433/x", "http://0x7f.1:443/"):
        assert _refused(project_root, url)[0] == "PRODUCTION_TARGET"


@pytest.mark.parametrize("url", [
    "https://altro.example.test/", "http://staging.example.test/", "https://staging.example.test:8443/",
    "https://staging.example.test.evil.example/", "http://127.0.0.1:8001/",
    "https://user:segreto@staging.example.test/", "https://staging.example.test@evil.example/",
    "https://staging.example.test\\@evil.example/", "https://evil.example\\.staging.example.test/",
    "https://staging.example.test/a\r\nHost: evil", "https://staging.example.test/a b",
    "https://staging.example.test/\x00", "https://staging.example.test/a\u0085b",
    "https://staging.example.test/a\u2028b", "https://staging.example.test/\udc80",
    "https://staging.example.test%2eevil.example/", "https://staging.example.test:porta/",
    "ftp://staging.example.test/", "file:///etc/passwd", "//staging.example.test/",
    "staging.example.test", "", None, 7, ["https://staging.example.test"],
])
def test_not_allowed(project, url):
    code, message = _refused(project, url)
    assert code == "TARGET_NOT_ALLOWED"
    assert "segreto" not in message


@pytest.mark.parametrize("extra", [
    {}, {"dast_allowlist": []}, {"dast_allowlist": None}, {"dast_allowlist": STAGING},
    {"dast_allowlist": [None, 3]},
])
def test_without_allowlist_nothing_is_allowed(project_root, extra):
    _config(project_root, environments={"staging": STAGING}, **extra)
    code, message = _refused(project_root, STAGING)
    assert code == "TARGET_NOT_ALLOWED" and "dast_allowlist" in message


@pytest.mark.parametrize("environments", [
    {"production": "non un url"}, {"production": None}, {"production": {"url": PRODUCTION}},
    [PRODUCTION], PRODUCTION,
])
def test_unreadable_production_blocks(project_root, environments):
    _config(project_root, environments=environments, dast_allowlist=[STAGING])
    code, message = _refused(project_root, STAGING)
    assert code == "TARGET_NOT_ALLOWED" and "impossibile escludere la produzione" in message


def test_without_environments_the_allowlist_decides(project_root):
    _config(project_root, dast_allowlist=[STAGING])
    assert checks_target.check_url(project_root, STAGING + "/x") == STAGING + "/x"


def test_without_project_yaml(project_root):
    with pytest.raises(AvtError) as exc:
        checks_target.check_url(project_root, STAGING)
    assert exc.value.code == "CONFIG_MISSING"


@pytest.mark.parametrize("production,url", [
    ("http://10.0.0.5", "http://[::10.0.0.5]/"), ("http://10.0.0.5", "http://[64:ff9b::a00:5]/"),
    ("http://10.0.0.5", "http://[2002:a00:5::1]/"), ("http://[64:ff9b::a00:5]", "http://10.0.0.5/"),
    ("http://localhost:8000", "http://127.0.0.1:8000"), ("http://127.0.0.1:8000", "http://[::1]:8000"),
    ("http://127.0.0.1:8000", "http://0.0.0.0:8000"), ("http://127.0.0.1:8000", "http://[::]:8000"),
    ("http://127.0.0.1:8000", "http://127.9.9.9:8000"), ("http://localhost", "http://app.localhost"),
    ("http://localhost", "http://[64:ff9b::7f00:1]:443"),
])
def test_production_under_another_address(project_root, production, url):
    _config(project_root, environments={"production": production}, dast_allowlist=[url])
    assert _refused(project_root, url)[0] == "PRODUCTION_TARGET"


def test_equivalent_addresses_do_not_widen_the_allowlist(project_root):
    _config(project_root, environments={"production": PRODUCTION},
            dast_allowlist=["http://127.0.0.1:8000", "http://10.0.0.5"])
    for url in ("http://localhost:8000", "http://[::1]:8000", "http://[::10.0.0.5]/"):
        assert _refused(project_root, url)[0] == "TARGET_NOT_ALLOWED"


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8001", "http://[2001:db8::a00:5]:8000", "http://10.0.0.5:8000",
    "http://localhost.example:8000"])
def test_other_addresses_are_not_production(project_root, url):
    _config(project_root, environments={"production": "http://localhost:8000"}, dast_allowlist=[url])
    assert checks_target.check_url(project_root, url) == url
