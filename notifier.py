"""Game deal alerts: free games, record-low prices, big discounts.
Data: GamerPower.com (giveaways) and CheapShark.com (prices, USD)."""
import json, os, time, urllib.request
from pathlib import Path

TOPIC = os.environ["NTFY_TOPIC"]
MIN_DISCOUNT = 75                      # percent, for the sales summary
STORES = {"1": "Steam", "7": "GOG", "25": "Epic"}
AGENT = "GameDealAlerts/1.0 (personal project)"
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
    time.sleep(1)


def free_games(seen):
    data = call("https://www.gamerpower.com/api/giveaways?type=game")
    if not isinstance(data, list):     # no active giveaways
        return
    sent = 0
    for g in data:
        key = f"free:{g['id']}"
        wanted = any(s in g["platforms"] for s in ("Steam", "Epic", "GOG"))
        if key in seen:
            seen[key] = time.time()
        elif wanted and sent < 10:
            notify(f"Free: {g['title']}",
                   f"{g['platforms']}\nEnds: {g['end_date']}\nvia GamerPower.com",
                   g["open_giveaway_url"])
            seen[key] = time.time()
            sent += 1


def deals(seen):
    found = []
    for store in STORES:
        found += call("https://www.cheapshark.com/api/1.0/deals"
                      f"?storeID={store}&onSale=1&pageSize=25")
        time.sleep(2)

    fresh = []
    for d in found:
        key = f"deal:{d['gameID']}:{d['storeID']}:{d['salePrice']}"
        if key in seen:
            seen[key] = time.time()
        else:
            fresh.append((key, d))

    batch = fresh[:25]                 # one lookup covers up to 25 games
    if not batch:
        return
    ids = ",".join(sorted({d["gameID"] for _, d in batch}))
    info = call(f"https://www.cheapshark.com/api/1.0/games?ids={ids}")

    big, lows = [], 0
    for key, d in batch:
        price = float(d["salePrice"])
        record = float(info[d["gameID"]]["cheapestPriceEver"]["price"])
        line = (f"{d['title']}: ${price:.2f} on {STORES[d['storeID']]} "
                f"({float(d['savings']):.0f}% off)")
        link = f"https://www.cheapshark.com/redirect?dealID={d['dealID']}"
        if price <= record:
            if lows >= 5:
                continue               # leave unseen, send next run
            notify("Lowest recorded price", line, link)
            lows += 1
        elif float(d["savings"]) >= MIN_DISCOUNT:
            big.append((key, line))
            continue
        seen[key] = time.time()

    if big:
        notify(f"{len(big)} big discounts", "\n".join(l for _, l in big[:10]),
               "https://www.cheapshark.com")
        for key, _ in big:
            seen[key] = time.time()


def main():
    seen = json.loads(STATE.read_text()) if STATE.exists() else {}
    failed = False
    for job in (free_games, deals):
        try:
            job(seen)
        except Exception as e:         # one source failing shouldn't stop the other
            print(f"{job.__name__} failed: {e}")
            failed = True
    cutoff = time.time() - 30 * 86400
    seen = {k: v for k, v in seen.items() if v > cutoff}
    STATE.write_text(json.dumps(seen, indent=0))
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
