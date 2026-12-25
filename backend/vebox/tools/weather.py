from __future__ import annotations

import httpx

from vebox.tools.registry import ToolError, tool


@tool(
    name="get_weather",
    description="Get the current weather for a city or coordinates. Returns temperature, conditions, and wind.",
    parameters={
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description": "City name (e.g., 'Tashkent', 'New York')."
            }
        },
        "required": ["query"],
    },
)
async def get_weather(query: str) -> str:
    """Fetch weather from Open-Meteo."""
    async with httpx.AsyncClient(timeout=5.0) as client:
        # First, geocode the city
        try:
            geo_resp = await client.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": query, "count": 1, "language": "en", "format": "json"}
            )
            geo_resp.raise_for_status()
            results = geo_resp.json().get("results")
            if not results:
                return f"Could not find coordinates for city: {query}"

            loc = results[0]
            lat, lon = loc["latitude"], loc["longitude"]
            city = loc.get("name", query)

            # Fetch weather
            wx_resp = await client.get(
                "https://api.open-meteo.com/v1/forecast",
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": ["temperature_2m", "weather_code", "wind_speed_10m"],
                    "timezone": "auto"
                }
            )
            wx_resp.raise_for_status()
            current = wx_resp.json().get("current", {})
            temp = current.get("temperature_2m")
            wind = current.get("wind_speed_10m")
            code = current.get("weather_code")

            # Basic WMO code translation
            conditions = "clear"
            if code in (1, 2, 3):
                conditions = "partly cloudy"
            elif code in (45, 48):
                conditions = "foggy"
            elif code in (51, 53, 55, 61, 63, 65, 80, 81, 82):
                conditions = "raining"
            elif code in (71, 73, 75, 85, 86):
                conditions = "snowing"
            elif code in (95, 96, 99):
                conditions = "thunderstorm"

            return f"Current weather in {city}: {temp}°C, {conditions}, wind {wind} km/h."
        except Exception as e:
            raise ToolError(f"Failed to fetch weather: {e}")
