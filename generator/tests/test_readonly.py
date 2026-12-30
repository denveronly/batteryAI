from pathlib import Path

APP = Path(__file__).parents[1] / "app"


def test_nothing_can_be_switched():
    """The only POST to Home Assistant renders a template; the only websocket command reads statistics."""
    code = "".join(p.read_text() for p in APP.glob("*.py"))
    assert "/services" not in code and "call_service" not in code
    assert code.count('"POST"') == 1 and '"POST", "/template"' in code
