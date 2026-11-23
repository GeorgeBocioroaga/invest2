"""30-day closing prices (yfinance, the app's own fetch_price_history) for the tickers in data.json."""
import json, sys, time
sys.path.insert(0, r"C:\Users\George\Python\invest2")
from app.services.finance_provider import fetch_price_history
path = r"C:\Users\George\Python\invest2\design-demos\data.json"
data = json.load(open(path, encoding="utf-8"))
prices = {}
for row in data["board"]:
    h = fetch_price_history(row["symbol"], "1mo")
    prices[row["symbol"]] = h.get("prices") or []
    time.sleep(0.2)
data["prices_1mo"] = prices
json.dump(data, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print({k: len(v) for k, v in prices.items()})
