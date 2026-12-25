"""Free, key-less public APIs exposed as voice-safe tools.

Every endpoint here was checked against its public documentation/response:
CBU (Central Bank of Uzbekistan) official rates, open.er-api.com international
rates, Aladhan prayer times, Nager.Date public holidays, Open-Meteo air quality,
and the Wikipedia REST summary. Parsing lives in small pure functions so it can
be unit-tested without the network.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from urllib.parse import quote

import httpx

from vebox.tools.registry import ToolError, tool

UA = "VeboxAI/1.0 (+https://vebox.uz)"
TIMEOUT = 8.0


async def _get_json(url: str, params: dict[str, Any] | None = None) -> Any:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": UA}) as client:
            resp = await client.get(url, params=params)
        if resp.status_code != 200:
            raise ToolError(f"The service answered with HTTP {resp.status_code}. Try again later.")
        return resp.json()
    except ToolError:
        raise
    except Exception as exc:  # noqa: BLE001 — network / JSON problems → friendly message
        raise ToolError(f"The service is unreachable right now ({type(exc).__name__}).") from exc


async def _geocode(query: str) -> tuple[float, float, str]:
    data = await _get_json(
        "https://geocoding-api.open-meteo.com/v1/search",
        {"name": query, "count": 1, "language": "en", "format": "json"},
    )
    results = (data or {}).get("results") or []
    if not results:
        raise ToolError(f"I could not find a place called '{query}'.")
    loc = results[0]
    return float(loc["latitude"]), float(loc["longitude"]), str(loc.get("name", query))


# ----------------------------------------------------------------------
# Currency — CBU official rates (so'm per unit of currency)
# ----------------------------------------------------------------------
def format_cbu_rate(rows: list[dict[str, Any]], code: str) -> str:
    code = code.upper().strip()
    for row in rows:
        if str(row.get("Ccy", "")).upper() == code:
            nominal = row.get("Nominal", "1")
            rate = row.get("Rate", "?")
            name = row.get("CcyNm_EN") or code
            when = row.get("Date", "")
            return (
                f"Central Bank of Uzbekistan official rate ({when}): "
                f"{nominal} {code} ({name}) = {rate} UZS."
            )
    raise ToolError(f"No official Uzbek rate was found for '{code}'.")


@tool(
    name="currency_rate",
    description=(
        "Official Central Bank of Uzbekistan (CBU) exchange rate of a currency in so'm (UZS). "
        "Use for questions about the dollar, euro, ruble rate in Uzbekistan."
    ),
    parameters={
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "ISO currency code, e.g. USD, EUR, RUB"}
        },
        "required": ["code"],
    },
)
async def currency_rate(code: str) -> str:
    rows = await _get_json("https://cbu.uz/uz/arkhiv-kursov-valyut/json/")
    if not isinstance(rows, list):
        raise ToolError("The Central Bank returned an unexpected response.")
    return format_cbu_rate(rows, code)


# ----------------------------------------------------------------------
# Currency — international conversion
# ----------------------------------------------------------------------
def format_conversion(rates: dict[str, Any], amount: float, source: str, target: str, updated: str) -> str:
    source, target = source.upper().strip(), target.upper().strip()
    if source not in rates or target not in rates:
        raise ToolError(f"Unknown currency code: {source if source not in rates else target}.")
    value = amount / float(rates[source]) * float(rates[target])
    return (
        f"{amount:,g} {source} = {value:,.2f} {target} "
        f"(international rate, updated {updated})."
    )


@tool(
    name="exchange_rate",
    description="Convert an amount between two world currencies (international mid-market rates).",
    parameters={
        "type": "object",
        "properties": {
            "amount": {"type": "number", "description": "Amount to convert"},
            "from_currency": {"type": "string", "description": "Source currency code, e.g. USD"},
            "to_currency": {"type": "string", "description": "Target currency code, e.g. UZS"},
        },
        "required": ["amount", "from_currency", "to_currency"],
    },
)
async def exchange_rate(amount: float = 1, from_currency: str = "USD", to_currency: str = "UZS") -> str:
    source, target = from_currency or "USD", to_currency or "UZS"
    data = await _get_json("https://open.er-api.com/v6/latest/USD")
    if not isinstance(data, dict) or data.get("result") != "success":
        raise ToolError("The exchange-rate service is unavailable right now.")
    return format_conversion(
        data.get("rates") or {}, float(amount), source, target,
        str(data.get("time_last_update_utc", "recently")),
    )


# ----------------------------------------------------------------------
# Prayer times
# ----------------------------------------------------------------------
def format_prayer_times(payload: dict[str, Any], city: str) -> str:
    data = payload.get("data") if isinstance(payload, dict) else None
    if not data:
        raise ToolError("Prayer times are unavailable for that place.")
    t = data.get("timings", {})
    day = data.get("date", {}).get("readable", "today")
    return (
        f"Prayer times in {city} on {day}: Fajr {t.get('Fajr')}, Sunrise {t.get('Sunrise')}, "
        f"Dhuhr {t.get('Dhuhr')}, Asr {t.get('Asr')}, Maghrib {t.get('Maghrib')}, Isha {t.get('Isha')}."
    )


@tool(
    name="prayer_times",
    description="Today's Islamic prayer (namoz) times for a city. Defaults to Tashkent, Uzbekistan.",
    parameters={
        "type": "object",
        "properties": {
            "city": {"type": "string", "description": "City name, e.g. Tashkent, Samarkand"},
            "country": {"type": "string", "description": "Country name, e.g. Uzbekistan"},
        },
        "required": [],
    },
)
async def prayer_times(city: str = "Tashkent", country: str = "Uzbekistan") -> str:
    city = (city or "Tashkent").strip()
    country = (country or "Uzbekistan").strip()
    payload = await _get_json(
        "https://api.aladhan.com/v1/timingsByCity",
        {"city": city, "country": country, "method": 3},
    )
    return format_prayer_times(payload, city)


# ----------------------------------------------------------------------
# Public holidays
# ----------------------------------------------------------------------
def format_holidays(rows: list[dict[str, Any]], year: int, upcoming_from: date) -> str:
    upcoming = [r for r in rows if str(r.get("date", "")) >= upcoming_from.isoformat()]
    if not upcoming:
        return f"No more public holidays are listed for {year}."
    lines = [f"{r['date']}: {r.get('localName') or r.get('name')}" for r in upcoming[:6]]
    return "Upcoming public holidays in Uzbekistan: " + "; ".join(lines) + "."


@tool(
    name="public_holidays",
    description="Upcoming public holidays (bayram) of Uzbekistan for the current year.",
    parameters={
        "type": "object",
        "properties": {
            "year": {"type": "integer", "description": "Year, defaults to the current year"}
        },
        "required": [],
    },
)
async def public_holidays(year: int = 0) -> str:
    today = date.today()
    year = int(year) if year else today.year
    rows = await _get_json(f"https://date.nager.at/api/v3/PublicHolidays/{year}/UZ")
    if not isinstance(rows, list):
        raise ToolError("The holiday service returned an unexpected response.")
    return format_holidays(rows, year, today)


# ----------------------------------------------------------------------
# Air quality
# ----------------------------------------------------------------------
def format_air_quality(payload: dict[str, Any], place: str) -> str:
    current = (payload or {}).get("current") or {}
    aqi = current.get("us_aqi")
    pm25 = current.get("pm2_5")
    if aqi is None:
        raise ToolError(f"Air-quality data is unavailable for {place}.")
    if aqi <= 50:
        level = "good"
    elif aqi <= 100:
        level = "moderate"
    elif aqi <= 150:
        level = "unhealthy for sensitive groups"
    elif aqi <= 200:
        level = "unhealthy"
    else:
        level = "very unhealthy"
    return f"Air quality in {place}: US AQI {aqi} ({level}), PM2.5 {pm25} µg/m³."


@tool(
    name="air_quality",
    description="Current air quality (US AQI and PM2.5) for a city.",
    parameters={
        "type": "object",
        "properties": {"city": {"type": "string", "description": "City name"}},
        "required": ["city"],
    },
)
async def air_quality(city: str) -> str:
    lat, lon, place = await _geocode(city)
    payload = await _get_json(
        "https://air-quality-api.open-meteo.com/v1/air-quality",
        {"latitude": lat, "longitude": lon, "current": "us_aqi,pm2_5"},
    )
    return format_air_quality(payload, place)


# ----------------------------------------------------------------------
# Wikipedia summary
# ----------------------------------------------------------------------
def format_wiki_summary(payload: dict[str, Any], lang: str) -> str:
    extract = (payload or {}).get("extract")
    title = (payload or {}).get("title", "")
    if not extract:
        raise ToolError("No encyclopedia summary was found.")
    text = " ".join(str(extract).split())
    return f"{title} (Wikipedia, {lang}): {text[:700]}"


@tool(
    name="wikipedia",
    description="Short encyclopedia summary of a person, place, or topic from Wikipedia.",
    parameters={
        "type": "object",
        "properties": {
            "topic": {"type": "string", "description": "Topic or title, e.g. Amir Temur"},
            "lang": {"type": "string", "description": "Wikipedia language: uz, ru, or en"},
        },
        "required": ["topic"],
    },
)
async def wikipedia(topic: str, lang: str = "en") -> str:
    lang = lang if lang in {"uz", "ru", "en"} else "en"
    title = topic.strip().replace(" ", "_")
    if not title:
        raise ToolError("The topic was empty.")
    payload = await _get_json(f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/{quote(title, safe='')}")
    return format_wiki_summary(payload, lang)
