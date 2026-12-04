"""The weather lookup for a city (app/core/environment.py, get_city_environmental_data).

Live test: it calls the OpenWeather API, so it runs only with --live.

Run from the project root: python -m pytest tests/test_full_weather.py --live
"""
import asyncio
import unittest

import pytest

from app.core.environment import get_city_environmental_data

CITY = "Sharjah"


@pytest.mark.live
class WeatherLiveTests(unittest.TestCase):
    def test_all_fields(self):
        data = asyncio.run(get_city_environmental_data(CITY, attribute="all"))
        self.assertIsNotNone(data, "No weather data. Check WEATHER_API_KEY in app/.env.")
        self.assertEqual(data["city"], CITY)
        self.assertIsInstance(data["peak_heat"], (int, float))
        self.assertIsInstance(data["peak_humidity"], (int, float))
        self.assertIn(data["predicted_sweat_level"], {"HIGH", "MEDIUM", "LOW", "DRY"})

    def test_one_attribute(self):
        heat = asyncio.run(get_city_environmental_data(CITY, attribute="heat"))
        humidity = asyncio.run(get_city_environmental_data(CITY, attribute="humidity"))
        self.assertIsInstance(heat, (int, float))
        self.assertIsInstance(humidity, (int, float))
