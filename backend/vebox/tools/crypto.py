from __future__ import annotations

import httpx

from vebox.tools.registry import ToolError, tool

@tool(
    name="get_crypto_price",
    description="Get the current price of a cryptocurrency in USD.",
    parameters={
        "type": "object",
        "properties": {
            "coin": {
                "type": "string",
                "description": "Cryptocurrency name or symbol (e.g., 'bitcoin', 'ethereum', 'solana')."
            }
        },
        "required": ["coin"],
    },
)
async def get_crypto_price(coin: str) -> str:
    """Fetch crypto price from CoinGecko."""
    coin = coin.lower().strip()
    # Handle common symbols
    mapping = {
        "btc": "bitcoin",
        "eth": "ethereum",
        "sol": "solana",
        "doge": "dogecoin",
        "ton": "the-open-network",
    }
    coin_id = mapping.get(coin, coin)
    
    async with httpx.AsyncClient(timeout=5.0) as client:
        try:
            resp = await client.get(
                "https://api.coingecko.com/api/v3/simple/price",
                params={"ids": coin_id, "vs_currencies": "usd", "include_24hr_change": "true"}
            )
            resp.raise_for_status()
            data = resp.json()
            if not data or coin_id not in data:
                return f"Could not find price for cryptocurrency: {coin}"
            
            price = data[coin_id].get("usd")
            change = data[coin_id].get("usd_24h_change", 0)
            dir_str = "up" if change >= 0 else "down"
            return f"The current price of {coin.capitalize()} is ${price:,.2f} USD ({dir_str} {abs(change):.1f}% in the last 24h)."
        except Exception as e:
            raise ToolError(f"Failed to fetch crypto price: {e}")
