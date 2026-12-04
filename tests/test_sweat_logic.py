"""Sweat level from temperature, humidity and air conditioning (app/core/environment.py).

Run from the project root: python -m pytest tests/test_sweat_logic.py
"""
import unittest

from app.core.environment import get_sweat_level

# (temp, humidity, in_ac, expected, description)
CASES = [
    (35, 70, False, "HIGH",   "Hot + high humidity (dew point > 22)"),
    (35, 75, False, "HIGH",   "Humidity > 70% alone triggers HIGH"),
    (32, 20, False, "MEDIUM", "Hot but dry (temp > 28, dew point < 22)"),
    (25, 40, False, "LOW",    "Comfortable conditions"),
    (35, 70, True,  "LOW",    "Summer AC override — hot outside but user in AC"),
    (15, 50, True,  "DRY",    "Winter AC — cold outside + AC = dry air"),
    (10, 60, True,  "DRY",    "Winter AC — very cold outside"),
]


class SweatLevelTests(unittest.TestCase):
    def test_cases(self):
        for temp, humidity, in_ac, expected, description in CASES:
            with self.subTest(description):
                self.assertEqual(get_sweat_level(temp, humidity, in_ac=in_ac), expected)
