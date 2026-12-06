"""
The guest's surroundings: sweat level, the weather of a city, and water hardness.
"""
import math
from typing import Any

import httpx

from app.core.config import WEATHER_API_KEY


# ---------------------------------------------------------------------------
# Sweat
# ---------------------------------------------------------------------------

def calculate_dew_point(temp_c: float, humidity: float) -> float:
    """
    Calculate Dew Point (Td) from Celsius Temperature and Relative Humidity.
    Formula:
    gamma(T, RH) = ln(RH/100) + (17.625 * T) / (243.04 + T)
    Td = (243.04 * gamma) / (17.625 - gamma)
    """
    if humidity <= 0:
        return -50.0

    gamma = math.log(humidity / 100.0) + (17.625 * temp_c) / (243.04 + temp_c)
    td = (243.04 * gamma) / (17.625 - gamma)
    return td

def get_sweat_level(temp_c: float, humidity: float, in_ac: bool = False) -> str:
    """
    Determine Sweat Level (HIGH, MEDIUM, LOW, DRY) based on Temperature,
    Dew Point, AC context, and season.
    """
    if in_ac:
        # Winter scenario: AC + cold outside = dry air exposure
        if temp_c < 18:
            return "DRY"
        return "LOW"

    td = calculate_dew_point(temp_c, humidity)

    # Trigger on humidity OR heat — either alone is sufficient
    if td > 22 or humidity > 70:
        return "HIGH"
    elif temp_c > 28:
        return "MEDIUM"
    else:
        return "LOW"


# ---------------------------------------------------------------------------
# Location parsing & weather bands
# ---------------------------------------------------------------------------

# Country names and codes that onboarding or dropdowns may store in `location`
# without a city. Never pass a bare country to the city geocoder.
_COUNTRIES_WITHOUT_CITY = {
    "uae", "united arab emirates", "ae",
    "saudi arabia", "saudi", "sa", "ksa",
    "oman", "om",
    "qatar", "qa",
    "kuwait", "kw",
    "bahrain", "bh",
    "uk", "united kingdom", "great britain", "gb",
    "usa", "united states", "united states of america", "us",
    "canada", "ca",
    "nigeria", "ng",
    "india", "in",
    "australia", "au",
    "france", "fr",
    "germany", "de",
    "egypt", "eg",
    "jordan", "jo",
    "lebanon", "lb",
    "kenya", "ke",
    "south africa", "za",
    "ghana", "gh",
}


def city_from_location(location: str | None) -> str | None:
    """Extract a city name from a saved `location` string, or None if only a country was saved.

    `user_metadata.location` holds either a country ("United Arab Emirates") or
    a city with region/country ("Dubai, UAE", "Dubai, Dubai", "Ibadan, Oyo State").
    """
    if not location:
        return None
    raw = location.strip()
    if not raw or raw.lower() in _COUNTRIES_WITHOUT_CITY:
        return None
    first = raw.split(",")[0].strip()
    if not first or len(first) <= 2 or first.lower() in _COUNTRIES_WITHOUT_CITY:
        return None
    return first


def weather_bands(weather: dict | None) -> tuple[str | None, str | None]:
    """Map OpenWeather 24-hour peaks (`peak_humidity`, `peak_heat`) to EnvironmentalContext bands."""
    if not weather:
        return None, None
    humidity = weather.get("peak_humidity")
    heat = weather.get("peak_heat")
    humidity_level = (
        ("high" if humidity >= 70 else "low" if humidity < 40 else "medium")
        if humidity is not None else None
    )
    heat_stress = ("high" if heat >= 35 else "low") if heat is not None else None
    return humidity_level, heat_stress


# ---------------------------------------------------------------------------
# Weather
# ---------------------------------------------------------------------------

async def get_city_environmental_data(city_name: str, attribute: str = "all", in_ac: bool = False) -> Any:
    """
    Unified function to get environmental data for a city from OpenWeather.
    
    Args:
        city_name: Name of the city.
        attribute: The specific data needed ('heat', 'humidity', 'coords', or 'all').
                   - 'heat': returns temperature in Celsius (float)
                   - 'humidity': returns humidity percentage (int)
                   - 'coords': returns (lat, lon) tuple
                   - 'sweat': returns sweat level (HIGH, MEDIUM, LOW)
                   - 'all': returns a dict with all fields
        in_ac: Boolean flag for contextual override (spending the day in AC).
    """
    if not WEATHER_API_KEY:
        print("[WeatherService] WEATHER_API_KEY not configured.")
        return None

    city_query = city_from_location(city_name)
    if not city_query:
        return None

    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            # 1. Geocoding Call (Always needed to get lat/lon)
            geo_url = f"http://api.openweathermap.org/geo/1.0/direct?q={city_query}&limit=1&appid={WEATHER_API_KEY}"
            geo_res = await client.get(geo_url)
            geo_res.raise_for_status()
            geo_data = geo_res.json()
            
            if not geo_data or len(geo_data) == 0:
                print(f"[WeatherService] No coordinates found for: {city_name}")
                return None
            
            lat, lon = geo_data[0]["lat"], geo_data[0]["lon"]
            
            # If the user only wanted coordinates, we can stop here
            if attribute == "coords":
                return lat, lon

            # 2. Weather Forecast Call (Needed for heat/humidity prediction)
            # Fetching 5-day/3-hour forecast
            forecast_url = f"https://api.openweathermap.org/data/2.5/forecast?lat={lat}&lon={lon}&appid={WEATHER_API_KEY}&units=metric"
            forecast_res = await client.get(forecast_url)
            forecast_res.raise_for_status()
            forecast_data = forecast_res.json()
            
            # Identify Peak Conditions in the next 24 hours (first 8 intervals of 3 hours)
            forecast_list = forecast_data.get("list", [])[:8]
            
            if not forecast_list:
                print(f"[WeatherService] No forecast data available for {city_name}")
                return None
                
            max_temp = -100.0
            max_humidity = 0
            
            for item in forecast_list:
                main = item.get("main", {})
                temp = main.get("temp", -100.0)
                hum = main.get("humidity", 0)
                
                if temp > max_temp:
                    max_temp = temp
                if hum > max_humidity:
                    max_humidity = hum

            heat = max_temp
            humidity = max_humidity
            
            # Calculate Sweat Level based on predicted peaks
            sweat_level = None
            if heat != -100.0:
                sweat_level = get_sweat_level(heat, humidity, in_ac=in_ac)

            # 3. Return requested attribute
            if attribute == "heat":
                return heat
            elif attribute == "humidity":
                return humidity
            elif attribute == "sweat":
                return sweat_level
            elif attribute == "all":
                return {
                    "city": city_name,
                    "lat": lat,
                    "lon": lon,
                    "peak_heat": heat,
                    "peak_humidity": humidity,
                    "predicted_sweat_level": sweat_level
                }
            else:
                print(f"[WeatherService] Unknown attribute requested: {attribute}")
                return None

    except Exception as e:
        print(f"[WeatherService] Error fetching data for {city_name}: {e}")
        return None


# ---------------------------------------------------------------------------
# Water hardness
# ---------------------------------------------------------------------------

def get_water_hardness(country: str, has_filtration: bool = False) -> str:
    if has_filtration:
        return "soft"

    # GCC countries default to hard — desalinated water carries high mineral content
    gcc_countries = {
        "uae", "united arab emirates", "ae",
        "saudi arabia", "saudi", "sa",
        "oman", "om",
        "qatar", "qa",
        "kuwait", "kw",
        "bahrain", "bh",
    }

    # A guest often saves a city, not a country. Resolve the cities of the
    # countries above, so "Dubai" gives the same answer as "UAE".
    gcc_cities = {
        "dubai": "uae",
        "abu dhabi": "uae",
        "sharjah": "uae",
        "ajman": "uae",
        "ras al khaimah": "uae",
        "fujairah": "uae",
        "umm al quwain": "uae",
        "riyadh": "saudi arabia",
        "jeddah": "saudi arabia",
        "muscat": "oman",
        "doha": "qatar",
        "kuwait city": "kuwait",
        "manama": "bahrain",
    }

    key = country.strip().lower()
    parts = [key] + [part.strip() for part in key.split(",") if part.strip()]
    for part in parts:
        resolved = gcc_cities.get(part, part)
        if resolved in gcc_countries:
            return "hard"

    # Country alone is not enough to classify water outside the regions we
    # have explicitly mapped. Treat unknown as unknown instead of inventing
    # mineral exposure for every other location.
    return "unknown"
