"""Download 1-minute prices from Dukascopy. Public, read-only. Safe to stop and rerun: finished files are skipped.

  .venv/bin/python scripts/pull_history.py drivers   euro, US dollar index, US Treasury bond: Jul 31 to Nov 20, 2026
  .venv/bin/python scripts/pull_history.py gold      five years of gold before the Kalshi data: Aug 2021 to Jul 30, 2026
  (names can be combined, and run in the order given)

Nothing after Nov 20, 2026 is ever requested: Nov 22 to Dec 18 is the closed final test.
Writes to data/raw/<folder>/<BID or ASK>/<day>.bi5 (gitignored), exactly as received. Newest days first.
"""
import lzma
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

import httpx

from pull_data import RAW, Limiter, fetch

LAST = date(2026, 11, 20)
JOBS = {
    "drivers": [(s, f, date(2026, 7, 31), LAST) for s, f in (("EURUSD", "dukascopy-euro"), ("DOLLARIDXUSD", "dukascopy-dollar"), ("USTBONDTRUSD", "dukascopy-bond"))],
    "gold": [("XAUUSD", "dukascopy-history", date(2021, 8, 1), date(2026, 7, 30))],
}


def main() -> None:
    todo, total = [], 0
    for name in sys.argv[1:]:
        for symbol, folder, a, b in JOBS[name]:
            assert b <= LAST
            days = [b - timedelta(i) for i in range((b - a).days + 1)]
            for d in days:
                if d.weekday() == 5:
                    continue                                   # closed on Saturdays
                for side in ("BID", "ASK"):
                    total += 1
                    p = RAW / folder / side / f"{d}.bi5"
                    if not p.exists():
                        todo.append((symbol, side, d, p))
    for p in {t[3].parent for t in todo}:
        p.mkdir(parents=True, exist_ok=True)
    print(f"{total} files wanted, {len(todo)} to fetch", flush=True)
    limiter, client, lock, t0 = Limiter(3), httpx.Client(timeout=60, headers={"User-Agent": "Mozilla/5.0"}), threading.Lock(), time.time()
    n = {"ok": 0, "bad": 0}
    missing = []

    def one(t) -> None:
        symbol, side, d, p = t
        # Dukascopy months count from zero
        url = f"https://datafeed.dukascopy.com/datafeed/{symbol}/{d.year}/{d.month - 1:02d}/{d.day:02d}/{side}_candles_min_1.bi5"
        why = None
        try:
            r = fetch(client, limiter, url)
            if r.status_code != 200:
                why = f"http {r.status_code}"
            else:
                if r.content:
                    assert len(lzma.decompress(r.content)) % 24 == 0
                tmp = p.with_suffix(".part")
                tmp.write_bytes(r.content)
                tmp.replace(p)
        except Exception as e:
            why = repr(e)[:120]
        with lock:
            n["bad" if why else "ok"] += 1
            if why:
                missing.append((symbol, side, str(d), why))
            k = n["ok"] + n["bad"]
            if k % 50 == 0:
                print(f"  {k}/{len(todo)} {symbol} {d} | {k / (time.time() - t0):.2f} files a second | problems {n['bad']}", flush=True)

    with ThreadPoolExecutor(6) as pool:
        list(pool.map(one, todo))
    print(f"done: {n['ok']} fetched, {n['bad']} problems {missing[:8]}", flush=True)


if __name__ == "__main__":
    main()
