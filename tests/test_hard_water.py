"""Water hardness by country (app/core/environment.py, get_water_hardness).

GCC countries have hard water unless the guest filters it. Other countries are
"unknown", not "hard": the app must not invent mineral exposure.

Run from the project root: python -m pytest tests/test_hard_water.py
"""
import unittest

from app.core.environment import city_from_location, get_water_hardness, weather_bands

# (country, has_filtration, expected, description)
CASES = [
    ("UAE",          False, "hard",    "GCC - no filtration -> hard"),
    ("Dubai, UAE",   False, "hard",    "City + GCC country -> hard"),
    ("Dubai, Dubai", False, "hard",    "City + emirate -> hard"),
    ("Saudi Arabia", False, "hard",    "GCC - no filtration -> hard"),
    ("Oman",         False, "hard",    "GCC - no filtration -> hard"),
    ("Qatar",        False, "hard",    "GCC - no filtration -> hard"),
    ("UAE",          True,  "soft",    "GCC - filtration present -> soft"),
    ("Saudi Arabia", True,  "soft",    "GCC - filtration present -> soft"),
    ("UK",           False, "unknown", "Non-GCC -> unknown"),
    ("Nigeria",      False, "unknown", "Non-GCC -> unknown"),
    ("Ibadan, Oyo State", False, "unknown", "City + state outside GCC -> unknown"),
    ("Nigeria",      True,  "soft",    "Non-GCC - filtration present -> soft"),
]


class HardWaterTests(unittest.TestCase):
    def test_cases(self):
        for country, filtration, expected, description in CASES:
            with self.subTest(f"{description} ({country}, filtration={filtration})"):
                self.assertEqual(get_water_hardness(country, has_filtration=filtration), expected)


class LocationAndWeatherBandTests(unittest.TestCase):
    def test_city_from_location_separates_cities_from_countries(self):
        self.assertIsNone(city_from_location(None))
        self.assertIsNone(city_from_location(""))
        self.assertIsNone(city_from_location("United Arab Emirates"))
        self.assertIsNone(city_from_location("UAE"))
        self.assertIsNone(city_from_location("Saudi Arabia"))
        self.assertEqual(city_from_location("Dubai, UAE"), "Dubai")
        self.assertEqual(city_from_location("Dubai, Dubai"), "Dubai")
        self.assertEqual(city_from_location("Ibadan, Oyo State"), "Ibadan")
        self.assertEqual(city_from_location("Sharjah"), "Sharjah")

    def test_weather_bands_map_humidity_and_heat_peaks(self):
        self.assertEqual(weather_bands(None), (None, None))
        self.assertEqual(weather_bands({"peak_humidity": 78, "peak_heat": 38.5}), ("high", "high"))
        self.assertEqual(weather_bands({"peak_humidity": 55, "peak_heat": 29.0}), ("medium", "low"))
        self.assertEqual(weather_bands({"peak_humidity": 25, "peak_heat": 35.0}), ("low", "high"))
