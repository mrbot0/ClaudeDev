def test_model_ranges_are_those_of_the_agent_cards():
    """La gamma scritta nella scheda di ogni agente (specifica, file 01-09) è quella che usa il codice."""
    import re
    from pathlib import Path

    import pytest

    from avt.defaults import DEFAULT_MODEL_RANGES
    specs = Path(__file__).resolve().parents[3] / "docs/specs/agentic-virtual-team"
    if not specs.is_dir():
        pytest.skip("specifica non presente: plugin installato da solo")
    found, agent = {}, None
    for page in sorted(specs.glob("0[1-9]*.md")):
        for line in page.read_text(encoding="utf-8").splitlines():
            title = re.match(r"#{2,4} .*?`(\w+)`", line)
            agent = title[1] if title else agent
            if line.startswith("| **Modell") and agent in DEFAULT_MODEL_RANGES:
                span = re.search(r"`(\w+)`–`(\w+)`", line)
                default = re.search(r"predefinito `(\w+)`", line)
                if span and default:
                    found[agent] = (span[1], default[1], span[2])
    assert len(found) > 50
    assert {name: DEFAULT_MODEL_RANGES[name] for name in found} == found
