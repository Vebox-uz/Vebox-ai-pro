"""Regressions: TTS rate-limit cost argument and model-level failover."""

import pytest


def test_friendly_rate_limit_accepts_cost():
    from app import _friendly_rate_limit  # noqa: PLC0415 — app import is heavy

    _friendly_rate_limit("regression-user", cost=0.5)  # must not raise TypeError


@pytest.mark.asyncio
async def test_server_error_moves_to_next_model_without_rotating_keys():
    from vebox.keypool import KeyPool
    from vebox.providers.base import ProviderError
    from vebox.providers.gemini import GeminiProvider

    pool = KeyPool(name="gemini", keys=("k1", "k2", "k3"))
    provider = GeminiProvider(pool)
    seen = []

    class Resp:
        status_code = 503
        headers = {}
        text = '{"error": {"message": "overloaded"}}'

        def json(self):
            return {}

    class Client:
        is_closed = False

        async def post(self, url, **kw):
            seen.append(kw["headers"])
            return Resp()

    provider._client = Client()
    with pytest.raises(ProviderError) as info:
        await provider._post_json("models/x:generateContent", {}, attempts=3)
    assert info.value.status == 503 and info.value.retryable
    assert len(seen) == 1  # one call for this model, no key rotation


def test_pick_voice_follows_language():
    from vebox.voice.tts import VOICE_EN, VOICE_RU, VOICE_UZ, pick_voice

    assert pick_voice("Assalomu alaykum, qanday yordam bera olaman?") == VOICE_UZ
    assert pick_voice("Bugun ob-havo qanday o‘zgaradi?") == VOICE_UZ
    assert pick_voice("Привет, как дела?") == VOICE_RU
    assert pick_voice("Hello, how are you today?") == VOICE_EN


def test_build_messages_injects_context_and_language_rules():
    from vebox.prompts import build_messages

    msgs = build_messages([], "salom", context="CONTEXT: date 2026-12-25")
    system = msgs[0]["content"]
    assert "CONTEXT: date 2026-12-25" in system
    assert "LANGUAGE:" in system and "Uzbek" in system
    assert msgs[-1] == {"role": "user", "content": "salom"}


@pytest.mark.asyncio
async def test_chat_context_has_tashkent_date_and_location():
    from app import _chat_context, _client_info_from_headers
    from vebox.db import UserRecord

    info = _client_info_from_headers({"x-client-country": "UZ", "x-client-city": "Tashkent"})
    assert info == {"country": "UZ", "city": "Tashkent", "timezone": ""}
    text = await _chat_context(UserRecord(id="ctx-user"), None, info)
    assert "Current date and time" in text and "Asia/Tashkent" in text
    assert "Tashkent, UZ" in text


def test_public_api_formatters():
    from datetime import date

    from vebox.tools.publicapis import (
        format_air_quality,
        format_cbu_rate,
        format_conversion,
        format_holidays,
        format_prayer_times,
        format_wiki_summary,
    )

    rows = [{"Ccy": "USD", "Nominal": "1", "Rate": "12106.23", "CcyNm_EN": "US Dollar", "Date": "25.12.2026"}]
    assert "12106.23 UZS" in format_cbu_rate(rows, "usd")
    rates = {"USD": 1, "UZS": 12000}
    assert "= 12,000.00 UZS" in format_conversion(rates, 1, "USD", "UZS", "now")
    pt = {"data": {"timings": {"Fajr": "06:07", "Sunrise": "07:47", "Dhuhr": "12:23",
                               "Asr": "14:41", "Maghrib": "16:59", "Isha": "18:33"},
                   "date": {"readable": "25 Dec 2026"}}}
    assert "Fajr 06:07" in format_prayer_times(pt, "Tashkent")
    hol = [{"date": "2026-09-01", "localName": "Mustaqillik kuni"}, {"date": "2026-01-01", "localName": "Yangi yil"}]
    assert "2026-09-01: Mustaqillik kuni" in format_holidays(hol, 2026, date(2026, 6, 1))
    assert "US AQI 139 (unhealthy for sensitive groups)" in format_air_quality({"current": {"us_aqi": 139, "pm2_5": 31.1}}, "Tashkent")
    assert format_wiki_summary({"title": "Toshkent", "extract": "City  in\nUzbekistan."}, "uz").endswith("City in Uzbekistan.")


def test_tool_catalogue_lists_every_registered_tool():
    from vebox.tools import schemas

    names = {s["name"] for s in schemas()}
    for required in ("get_weather", "currency_rate", "exchange_rate", "prayer_times",
                     "public_holidays", "air_quality", "wikipedia", "websearch", "time", "math", "units"):
        assert required in names


def test_system_prompt_lists_all_tools_from_registry():
    from vebox.prompts import build_messages

    system = build_messages([], "hi")[0]["content"]
    assert "AVAILABLE TOOLS:" in system
    assert "- get_weather(query)" in system and "- currency_rate(code)" in system
    assert "- prayer_times(city?, country?)" in system
