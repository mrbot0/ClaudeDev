import re
from pathlib import Path

import pytest

from avt.agents import AGENTS, DEVELOPERS, SECURITY, require_agent
from avt.defaults import DEFAULT_MODEL_RANGES
from avt.errors import AvtError


def test_registry_has_99_agents():
    assert len(AGENTS) == 99
    assert AGENTS["EngineeringManager"] == "manager" and AGENTS["SecuritySAST"] == "pool"


def test_developers_and_security_are_registered():
    assert DEVELOPERS <= set(AGENTS)
    assert SECURITY <= set(AGENTS)
    assert len(DEVELOPERS) == 16 and len(SECURITY) == 7


def test_groups_are_known():
    allowed = {"manager", "contesto", "prodotto", "architettura", "sviluppo", "qualita",
               "pool", "porting", "rilascio", "specialisti", "browser", "business",
               "studio", "supervisione"}
    assert set(AGENTS.values()) <= allowed


def test_require_agent():
    require_agent("WavePlanner")
    with pytest.raises(AvtError) as exc:
        require_agent("Inesistente")
    assert exc.value.code == "UNKNOWN_AGENT"


def test_model_ranges_cover_all_agents():
    assert set(DEFAULT_MODEL_RANGES) == set(AGENTS)
    order = {"haiku": 0, "sonnet": 1, "opus": 2}
    for name, (lo, default, hi) in DEFAULT_MODEL_RANGES.items():
        assert order[lo] <= order[default] <= order[hi], name


def test_reviewer_ranges_match_the_spec():
    spec = Path(__file__).parents[3] / "docs/specs/agentic-virtual-team/06-qualita.md"
    tier = "(haiku|sonnet|opus)"
    rows = re.findall(rf"^\| `(\w+)` \|.*\| {tier}–{tier}–{tier} \|", spec.read_text(encoding="utf-8"), re.M)
    assert len(rows) == 22
    assert {name: DEFAULT_MODEL_RANGES[name] for name, *_ in rows} == {n: tuple(r) for n, *r in rows}
