"""Game alerts: all giveaways, record-low prices and discounts.
Data: GamerPower.com (giveaways) and CheapShark.com (prices, USD)."""
import json, os, time, urllib.request
from pathlib import Path

TOPIC = os.environ["NTFY_TOPIC"].strip()
MIN_DISCOUNT = 50      # percent; raise it if you get too many alerts
PAGES = 10             # 60 most recently changed deals per page
PER_MESSAGE = 8        # games in each alert, so nothing gets cut off
MAX_MESSAGES = 6       # per list per run; the rest wait for the next run
AGENT = "GameDealAlerts/2.0 (personal project)"
API = "https://www.cheapshark.com/api/1.0"
STATE = Path("seen.json")


def call(url, body=None):
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode() if body else None,
        headers={"User-Agent": AGENT, "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        text = r.read()
    return json.loads(text) if text else None


def notify(title, message, link=None):
    body = {"topic": TOPIC, "title": title, "message": message}
    if link:
        body["click"] = link
    call("https://ntfy.sh/", body)
    time.sleep(2)


def giveaways(seen):
    data = call("https://www.gamerpower.com/api/giveaways")
    if not isinstance(data, list):      # nothing active
        return
    sent = 0
    for g in data:
        key = f"free:{g['id']}"
        if key in seen:
            seen[key] = time.time()
        elif sent < 15:
            notify(f"Free {g['type']}: {g['title']}",
                   f"{g['platforms']}\nEnds: {g['end_date']}\nvia GamerPower.com",
                   g["open_giveaway_url"])
            seen[key] = time.time()
            sent += 1


def send_list(title, items, seen):
    for n in range(0, min(len(items), PER_MESSAGE * MAX_MESSAGES), PER_MESSAGE):
        part = items[n:n + PER_MESSAGE]
        notify(f"{title} ({len(part)})", "\n\n".join(text for _, text in part))
        for key, _ in part:
            seen[key] = time.time()


def deals(seen):
    stores = {s["storeID"]: s["storeName"] for s in call(f"{API}/stores")}
    fresh = {}
    for page in range(PAGES):
        try:
            found = call(f"{API}/deals?onSale=1&sortBy=Recent&pageSize=60&pageNumber={page}")
        except Exception as e:          # keep what we already have
            print(f"Stopped at page {page}: {e}")
            break
        for d in found:
            key = f"deal:{d['gameID']}:{d['storeID']}:{d['salePrice']}"
            if key in seen:
                seen[key] = time.time()
            elif float(d["savings"]) >= MIN_DISCOUNT:
                fresh[key] = d
        time.sleep(3)

    batch = list(fresh.items())[:200]
    record = {}
    ids = list({d["gameID"] for _, d in batch})
    for n in range(0, len(ids), 25):
        try:
            info = call(f"{API}/games?ids={','.join(ids[n:n + 25])}")
        except Exception as e:
            print(f"Price history lookup stopped: {e}")
            break
        for game_id, game in info.items():
            record[game_id] = float(game["cheapestPriceEver"]["price"])
        time.sleep(3)

    lows, others = [], []
    for key, d in batch:
        text = (f"{d['title']}: ${float(d['salePrice']):.2f} on "
                f"{stores.get(d['storeID'], 'another store')} "
                f"({float(d['savings']):.0f}% off)\n"
                f"https://www.cheapshark.com/redirect?dealID={d['dealID']}")
        best = record.get(d["gameID"])
        is_low = best is not None and float(d["salePrice"]) <= best
        (lows if is_low else others).append((key, text))

    send_list("Lowest recorded price", lows, seen)
    send_list("Discounts", others, seen)


def main():
    seen = json.loads(STATE.read_text()) if STATE.exists() else {}
    failed = False
    for job in (giveaways, deals):
        try:
            job(seen)
        except Exception as e:          # one failing shouldn't stop the other
            print(f"{job.__name__} failed: {e}")
            failed = True
    cutoff = time.time() - 30 * 86400
    seen = {k: v for k, v in seen.items() if v > cutoff}
    STATE.write_text(json.dumps(seen, indent=0))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
