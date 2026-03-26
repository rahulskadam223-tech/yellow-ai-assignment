# -*- coding: utf-8 -*-
import asyncio
import aiohttp
import json
import os
import logging
from dotenv import load_dotenv
import anthropic

# ── Setup ──────────────────────────────────────────────────────────────────────
load_dotenv()

WEATHER_API_KEY = os.getenv("OPENWEATHER_API_KEY")
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
WEATHER_URL = "https://api.openweathermap.org/data/2.5/weather"
DELAY_CONDITIONS = {"Rain", "Snow", "Extreme"}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger(__name__)


# ── Weather Fetching ───────────────────────────────────────────────────────────
async def fetch_weather(session, order):
    city = order["city"]
    params = {"q": city, "appid": WEATHER_API_KEY, "units": "metric"}

    try:
        async with session.get(WEATHER_URL, params=params, timeout=aiohttp.ClientTimeout(total=10)) as resp:
            if resp.status == 404:
                raise ValueError(f"City not found: '{city}'")
            if resp.status == 401:
                raise PermissionError("Invalid OpenWeatherMap API key.")
            resp.raise_for_status()

            data = await resp.json()
            weather_main = data["weather"][0]["main"]
            weather_desc = data["weather"][0]["description"]
            temp = data["main"]["temp"]

            log.info(f"[ORDER {order['order_id']}] {city} → {weather_main} ({weather_desc}, {temp}°C)")
            return {**order, "weather_main": weather_main, "weather_desc": weather_desc, "error": None}

    except Exception as exc:
        log.error(f"[ORDER {order['order_id']}] Failed to fetch weather for '{city}': {exc}")
        return {**order, "weather_main": None, "weather_desc": None, "error": str(exc)}


async def fetch_all_weather(orders):
    async with aiohttp.ClientSession() as session:
        tasks = [fetch_weather(session, order) for order in orders]
        results = await asyncio.gather(*tasks)
    return list(results)


# ── AI Apology Generator ───────────────────────────────────────────────────────
def generate_apology(customer, city, weather_desc):
    try:
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        prompt = (
            f"Write a short, warm, and professional delivery delay apology message "
            f"for a customer named {customer}. Their order is being shipped to {city} "
            f"and is delayed due to {weather_desc}. "
            f"Start with 'Hi {customer.split()[0]},' and keep it under 40 words."
        )
        message = client.messages.create(
            model="claude-sonnet-4-20250514",
            max_tokens=120,
            messages=[{"role": "user", "content": prompt}],
        )
        return message.content[0].text.strip()

    except Exception as exc:
        log.warning(f"AI apology generation failed ({exc}). Using fallback template.")
        first_name = customer.split()[0]
        return (
            f"Hi {first_name}, your order to {city} is delayed due to {weather_desc}. "
            f"We appreciate your patience!"
        )


# ── Core Logic ─────────────────────────────────────────────────────────────────
def process_orders(enriched_orders):
    updated_orders = []
    ai_log = []

    for order in enriched_orders:
        clean = {k: order[k] for k in ("order_id", "customer", "city", "status")}

        if order["error"]:
            clean["status"] = "Error"
            clean["note"] = order["error"]

        elif order["weather_main"] in DELAY_CONDITIONS:
            clean["status"] = "Delayed"
            apology = generate_apology(order["customer"], order["city"], order["weather_desc"])
            clean["apology_message"] = apology
            log.info(f"[ORDER {order['order_id']}] Marked Delayed → {apology}")
            ai_log.append({
                "order_id": order["order_id"],
                "customer": order["customer"],
                "city": order["city"],
                "weather": order["weather_desc"],
                "apology": apology,
            })

        else:
            clean["status"] = "On Time"
            clean["weather"] = order["weather_main"]

        updated_orders.append(clean)

    return updated_orders, ai_log


# ── Main ───────────────────────────────────────────────────────────────────────
async def main():
    log.info("=" * 60)
    log.info("  Yellow.ai — Weather-Aware Delivery Automation Script")
    log.info("=" * 60)

    with open("orders.json", "r") as f:
        orders = json.load(f)
    log.info(f"Loaded {len(orders)} orders from orders.json\n")

    log.info("Fetching weather for all cities in PARALLEL …")
    enriched = await fetch_all_weather(orders)

    log.info("Processing orders with Golden Flow logic …")
    updated_orders, ai_log = process_orders(enriched)

    with open("orders.json", "w") as f:
        json.dump(updated_orders, f, indent=2)
    log.info("✅ orders.json updated.")

    with open("ai_log.json", "w") as f:
        json.dump(ai_log, f, indent=2)
    log.info("✅ ai_log.json saved.")

    print("\n" + "=" * 60)
    print("  FINAL ORDER SUMMARY")
    print("=" * 60)
    for o in updated_orders:
        icon = {"Delayed": "🔴", "On Time": "🟢", "Error": "⚠️ "}.get(o["status"], "⬜")
        print(f"  {icon}  Order {o['order_id']} | {o['customer']:<18} | {o['city']:<15} | {o['status']}")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())