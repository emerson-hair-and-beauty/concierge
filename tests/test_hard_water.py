"""Water hardness by country (app/core/environment.py, get_water_hardness).

GCC countries have hard water unless the guest filters it. Other countries are
"unknown", not "hard": the app must not invent mineral exposure.

Run from the project root: python -m pytest tests/test_hard_water.py
"""
import unittest

from app.core.environment import get_water_hardness

# (country, has_filtration, expected, description)
CASES = [
    ("UAE",          False, "hard",    "GCC - no filtration -> hard"),
    ("Saudi Arabia", False, "hard",    "GCC - no filtration -> hard"),
    ("Oman",         False, "hard",    "GCC - no filtration -> hard"),
    ("Qatar",        False, "hard",    "GCC - no filtration -> hard"),
    ("UAE",          True,  "soft",    "GCC - filtration present -> soft"),
    ("Saudi Arabia", True,  "soft",    "GCC - filtration present -> soft"),
    ("UK",           False, "unknown", "Non-GCC -> unknown"),
    ("Nigeria",      False, "unknown", "Non-GCC -> unknown"),
    ("Nigeria",      True,  "soft",    "Non-GCC - filtration present -> soft"),
]


class HardWaterTests(unittest.TestCase):
    def test_cases(self):
        for country, filtration, expected, description in CASES:
            with self.subTest(f"{description} ({country}, filtration={filtration})"):
                self.assertEqual(get_water_hardness(country, has_filtration=filtration), expected)
