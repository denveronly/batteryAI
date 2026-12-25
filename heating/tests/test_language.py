"""Every Russian text of the add-on has an English one, and values survive the translation."""
import ast
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

APP = Path(__file__).parent.parent / "app"
EN_JS = (APP / "static" / "en.js").read_text(encoding="utf-8")
EN = json.loads(EN_JS[EN_JS.index("const EN = ") + 11:EN_JS.rindex(";")])
CYRILLIC = re.compile("[а-яё]", re.I)


def said(path):
    """Russian literals of a module; the values of an f-string become {}."""
    inside, out = set(), []
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            inside.update(id(v) for v in node.values)
            out.append("".join(v.value if isinstance(v, ast.Constant) else "{}" for v in node.values))
    out += [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in inside]
    return [text for text in out if CYRILLIC.search(text)]


def test_the_add_on_speaks_english():
    known = "\n".join(EN).lower()
    missing = []
    for path in APP.glob("*.py"):
        for text in said(path):
            whole = re.sub(r"(\{\})+$", "{}", text)
            parts = [whole, whole.removeprefix("{}: "), whole.strip(" ,;"), whole.removesuffix("{}").strip()]
            if not any(p.lower() in known for p in parts):
                missing.append((path.name, text))
    assert not missing


def test_the_panel_speaks_english():
    code = (APP / "static" / "app.js").read_text(encoding="utf-8")
    plain = [t for t in re.findall(r"T`([^`$]*)`", code) if CYRILLIC.search(t)]
    assert len(plain) > 150 and not [t for t in plain if t not in EN]
    assert not re.findall(r'(?<!startsWith\()"[^"`\n]*[а-яё][^"`\n]*"', code, re.I)


def test_values_are_not_lost():
    for russian, english in EN.items():
        assert not CYRILLIC.search(english), russian
        assert russian.count("{}") == english.count("{}"), russian


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_composed_texts():
    cases = {
        "нет света, батарея 70%, протянем 5 ч при нужных 3.5": "offgrid, battery 70%, lasts 5 h of the 3.5 needed",
        "холоднее минимума, вернули после отключения": "below the minimum, restored after the outage",
        "ночной тариф, на улице -5°": "night tariff, -5° outside",
        "Кухня, обогреватель": "Kitchen, heater",
        "Термостат: Кухня, Спальня Ани": "Thermostat: Kitchen, Спальня Ани",
        "ступень 1 и 2, 21 кВт": "stage 1 and 2, 21 kW",
        "Ночной тариф: нужно число": "Night tariff: a number is needed",
        "греем до цели; у самого термостата теплее, поэтому уставка выше": "heating to target; it is warmer at the thermostat itself, so the setpoint is higher",
        "сначала Кухня": "first Kitchen", "Кухня: цель: нужно число": "Kitchen: target: a number is needed", "2 этаж": "Floor 2", " Кухня": " Kitchen",
        "свет задерживается, ждём до 23:00": "the grid is late, expected by 23:00", "мороз, импульсы: 5 мин через 15": "frost, pulses: 5 min on, 15 off",
        "греем до цели (Кухня)": "heating to target (Kitchen)",
        "по своему порогу, вернули после отключения": "by its own threshold, restored after the outage",
    }
    code = EN_JS + (APP / "static" / "language.js").read_text(encoding="utf-8") + \
        f'NAMES = {{"Кухня": "Kitchen"}}; console.log(JSON.stringify({json.dumps(list(cases))}.map(tr)))'
    out = subprocess.run(["node", "-e", code], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == list(cases.values())
