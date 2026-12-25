import asyncio
from typing import AsyncIterator, Any

async def demo_stream() -> AsyncIterator[str | dict[str, Any]]:
    # Part 1: Text
    part1 = "Let me check the weather in Tashkent for you.\n"
    for word in part1.split(" "):
        yield word + " "
        await asyncio.sleep(0.08)
    
    # Part 2: Tool call
    yield {"type": "tool_call", "name": "get_weather", "args": {"query": "Tashkent"}}
    await asyncio.sleep(1.5)
    
    # Part 3: Tool result
    yield {"type": "tool_result", "name": "get_weather", "result": "Current weather in Tashkent: -2°C, snowing, wind 12 km/h."}
    await asyncio.sleep(0.5)
    
    # Part 4: Text
    part2 = "\nIt's currently snowing and -2°C in Tashkent! ❄️\nNow, let me grab the latest Bitcoin price for you.\n"
    for word in part2.split(" "):
        yield word + " "
        await asyncio.sleep(0.08)
        
    # Part 5: Tool call
    yield {"type": "tool_call", "name": "get_crypto_price", "args": {"coin": "bitcoin"}}
    await asyncio.sleep(1.5)
    
    # Part 6: Tool result
    yield {"type": "tool_result", "name": "get_crypto_price", "result": "The current price of Bitcoin is $98,450 USD (up 4.2% in the last 24h)."}
    await asyncio.sleep(0.5)
    
    # Part 7: Text
    part3 = "\nBitcoin is looking strong today at $98,450 (up 4.2%). Anything else I can help you with in this demo mode?"
    for word in part3.split(" "):
        yield word + " "
        await asyncio.sleep(0.08)
