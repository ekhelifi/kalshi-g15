"""Step 0 verification for the KXGOLD15M recorder (spec section 4).

Read-only. Calls only public market-data GET endpoints and, when a key ID is
configured, the market-data WebSocket. Contains no order or portfolio calls.

Usage:
    uv run python scripts/step0_verify.py rest        # items 1-4, 7-9 (no key needed)
    uv run python scripts/step0_verify.py ws          # items 2(live), 5, 6 (needs KALSHI_KEY_ID)

Every response body is saved verbatim under data/step0/ as evidence.
Numbers are parsed with Decimal, never float.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "step0"
REST = "https://external-api.kalshi.com/trade-api/v2"
WS_URL = "wss://external-api-ws.kalshi.com/trade-api/ws/v2"
WS_SIGN_PATH = "/trade-api/ws/v2"
SERIES = "KXGOLD15M"
ET = ZoneInfo("America/New_York")
MIN_INTERVAL = 0.2  # 5 requests/s


def load_env() -> None:
    env = ROOT / ".env"
    if not env.exists():
        return
    for line in env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


def loads(text: str):
    return json.loads(text, parse_float=Decimal)


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def auth_headers(method: str, path: str) -> dict[str, str]:
    """Kalshi signature headers. Empty dict when no key ID is configured."""
    key_id = os.environ.get("KALSHI_KEY_ID", "").strip()
    key_path = os.environ.get("KALSHI_PRIVATE_KEY_PATH", "").strip()
    if not key_id or not key_path:
        return {}
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519, padding, rsa

    key = serialization.load_pem_private_key(Path(key_path).read_bytes(), password=None)
    stamp = str(int(time.time() * 1000))
    msg = (stamp + method + path.split("?")[0]).encode()
    if isinstance(key, ed25519.Ed25519PrivateKey):
        sig = key.sign(msg)
    elif isinstance(key, rsa.RSAPrivateKey):
        sig = key.sign(
            msg,
            padding.PSS(mgf=padding.MGF1(hashes.SHA256()), salt_length=32),
            hashes.SHA256(),
        )
    else:
        raise TypeError(f"unsupported key type {type(key).__name__}")
    return {
        "KALSHI-ACCESS-KEY": key_id,
        "KALSHI-ACCESS-TIMESTAMP": stamp,
        "KALSHI-ACCESS-SIGNATURE": base64.b64encode(sig).decode(),
    }


class Rest:
    def __init__(self) -> None:
        self.client = httpx.Client(timeout=30)
        self.last = 0.0
        self.calls = 0

    def get(self, path: str, params: dict | None = None, save: str | None = None):
        wait = MIN_INTERVAL - (time.monotonic() - self.last)
        if wait > 0:
            time.sleep(wait)
        self.last = time.monotonic()
        self.calls += 1
        r = self.client.get(REST + path, params=params)
        if save:
            (OUT / save).write_text(r.text)
        return r

    def page_markets(self, path: str, params: dict, tag: str) -> list[dict]:
        out: list[dict] = []
        cursor, n = None, 0
        while True:
            p = dict(params)
            if cursor:
                p["cursor"] = cursor
            r = self.get(path, p, save=f"{tag}-{n:03d}.json")
            r.raise_for_status()
            d = loads(r.text)
            out.extend(d.get("markets", []))
            cursor = d.get("cursor")
            n += 1
            if not cursor or not d.get("markets"):
                return out


def raw_field(text: str, name: str) -> list[str]:
    """Pull a field's literal JSON text so precision is seen exactly as sent."""
    return re.findall(rf'"{name}":("[^"]*"|[^,}}]+)', text)


def run_rest() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    api = Rest()
    now = datetime.now(timezone.utc)
    print(f"# Step 0 REST run at {now.isoformat()}  host={REST}")
    print(f"signed requests: {'yes' if auth_headers('GET', '/x') else 'no (no KALSHI_KEY_ID)'}")

    # --- 4. public endpoints without auth
    r = api.get("/historical/cutoff", save="cutoff.json")
    print(f"\n## 4. unauthenticated GET /historical/cutoff -> {r.status_code}")
    cutoff = loads(r.text)
    print(json.dumps(cutoff))

    # --- 1. settled markets: strike and settlement print
    r = api.get("/markets", {"series_ticker": SERIES, "status": "settled", "limit": 3}, save="settled3.json")
    print(f"\n## 1. three settled markets (http {r.status_code}), literal JSON values")
    d = loads(r.text)
    fs, ev = raw_field(r.text, "floor_strike"), raw_field(r.text, "expiration_value")
    for m, a, b in zip(d["markets"], fs, ev):
        print(f"  {m['ticker']} status={m['status']} result={m['result']} floor_strike={a} expiration_value={b} "
              f"open={m['open_time']} close={m['close_time']} settlement_ts={m.get('settlement_ts')}")
    print("  market object keys:", sorted(d["markets"][0].keys()))

    # --- 2. unopened markets and lead time
    r = api.get("/markets", {"series_ticker": SERIES, "status": "unopened", "limit": 1000}, save="unopened.json")
    un = sorted(loads(r.text)["markets"], key=lambda m: m["open_time"])
    print(f"\n## 2. status=unopened -> {len(un)} markets")
    if un:
        nxt = un[0]
        print(f"  next: {nxt['ticker']} status={nxt['status']} opens in {(ts(nxt['open_time']) - now).total_seconds():.0f}s "
              f"floor_strike={nxt.get('floor_strike')}")
        leads = [(ts(m["open_time"]) - ts(m["created_time"])).total_seconds() / 3600 for m in un]
        print(f"  created->open lead hours: min={min(leads):.1f} max={max(leads):.1f}")
        print(f"  furthest listed open_time: {un[-1]['open_time']}")
    r = api.get("/markets", {"series_ticker": SERIES, "status": "open", "limit": 1000}, save="open.json")
    op = loads(r.text)["markets"]
    print(f"  status=open -> {len(op)} markets: " + ", ".join(
        f"{m['ticker']}({m['status']}, strike={m.get('floor_strike')})" for m in op))

    # --- 3. historical markets filter
    r = api.get("/historical/markets", {"series_ticker": SERIES, "limit": 1000}, save="hist-probe.json")
    print(f"\n## 3. GET /historical/markets?series_ticker={SERIES}&limit=1000 -> {r.status_code}")
    if r.status_code == 200:
        hm = loads(r.text)["markets"]
        bad = [m["ticker"] for m in hm if not m["ticker"].startswith(SERIES)]
        print(f"  returned {len(hm)} markets, {len(bad)} outside the series")
    else:
        print("  body:", r.text[:400])

    # --- 9 + 8. full listing, counts, session edges
    live_settled = api.page_markets("/markets", {"series_ticker": SERIES, "status": "settled", "limit": 1000}, "live-settled")
    live_closed = api.page_markets("/markets", {"series_ticker": SERIES, "status": "closed", "limit": 1000}, "live-closed")
    hist = api.page_markets("/historical/markets", {"series_ticker": SERIES, "limit": 1000}, "hist") if r.status_code == 200 else []
    print("\n## 9. window counts")
    print(f"  live status=settled: {len(live_settled)}  statuses={dict(Counter(m['status'] for m in live_settled))}")
    print(f"  live status=closed:  {len(live_closed)}  statuses={dict(Counter(m['status'] for m in live_closed))}")
    print(f"  historical:          {len(hist)}  statuses={dict(Counter(m['status'] for m in hist))}")
    allm: dict[str, dict] = {}
    for m in hist + live_closed + live_settled:
        allm[m["ticker"]] = m
    ms = sorted(allm.values(), key=lambda m: m["open_time"])
    overlap = len(hist) + len(live_closed) + len(live_settled) - len(allm)
    print(f"  unique tickers: {len(allm)} (overlap between sources: {overlap})")
    print(f"  first window: {ms[0]['ticker']} open={ms[0]['open_time']}")
    print(f"  last window:  {ms[-1]['ticker']} open={ms[-1]['open_time']}")
    print(f"  results: {dict(Counter(m.get('result') or '(empty)' for m in ms))}")
    no_strike = [m for m in ms if m.get("floor_strike") is None]
    no_exp = [m for m in ms if not m.get("expiration_value")]
    print(f"  missing floor_strike: {len(no_strike)}  missing expiration_value: {len(no_exp)}")
    if no_exp:
        days = Counter(ts(m["open_time"]).astimezone(ET).strftime("%Y-%m-%d %a") for m in no_exp)
        print(f"  missing expiration_value by ET day: {dict(days)}")
    durs = Counter(int((ts(m["close_time"]) - ts(m["open_time"])).total_seconds()) for m in ms)
    print(f"  window durations (s): {dict(durs)}")
    chain_ok = chain_n = 0
    for a, b in zip(ms, ms[1:]):
        if a["close_time"] == b["open_time"] and a.get("expiration_value") and b.get("floor_strike") is not None:
            chain_n += 1
            chain_ok += Decimal(a["expiration_value"]) == Decimal(str(b["floor_strike"]))
    print(f"  consecutive windows where prev expiration_value == next floor_strike: {chain_ok}/{chain_n}")
    prec = Counter(len(str(m["expiration_value"]).partition(".")[2]) for m in ms if m.get("expiration_value"))
    print(f"  expiration_value decimal places: {dict(prec)}")
    lag = sorted((ts(m["settlement_ts"]) - ts(m["close_time"])).total_seconds() for m in ms if m.get("settlement_ts"))
    if lag:
        print(f"  settlement lag after close (s): p50={lag[len(lag)//2]:.0f} p99={lag[int(len(lag)*.99)]:.0f} max={lag[-1]:.0f}")
    by_month = Counter(m["open_time"][:7] for m in ms)
    print(f"  windows per month: {dict(sorted(by_month.items()))}")

    print("\n## 8. session edges (gaps between one window's close and the next open), ET")
    gaps = Counter()
    examples: dict[str, str] = {}
    for a, b in zip(ms, ms[1:]):
        g = (ts(b["open_time"]) - ts(a["close_time"])).total_seconds()
        if g > 0:
            ca, ob = ts(a["close_time"]).astimezone(ET), ts(b["open_time"]).astimezone(ET)
            key = f"{ca:%a %H:%M} -> {ob:%a %H:%M} ({g/3600:.2f} h)"
            gaps[key] += 1
            examples[key] = f"{ca:%Y-%m-%d}"
    for key, n in gaps.most_common(25):
        print(f"  {n:4d} x  {key}   latest {examples[key]}")
    per_day = Counter(ts(m["open_time"]).astimezone(ET).strftime("%a") for m in ms)
    print(f"  windows by ET weekday of open: {dict(per_day)}")

    # --- 7. batch candlesticks limits
    print("\n## 7. batch candlesticks GET /markets/candlesticks")
    recent = [m for m in ms if m["status"] in ("finalized", "settled")][-120:]

    def batch(n: int, minutes: int, tag: str):
        sel = recent[-n:]
        start = int(ts(sel[0]["open_time"]).timestamp())
        rr = api.get("/markets/candlesticks", {
            "market_tickers": ",".join(m["ticker"] for m in sel),
            "start_ts": start, "end_ts": start + minutes * 60, "period_interval": 1,
        }, save=f"batch-{tag}.json")
        info = ""
        if rr.status_code == 200:
            dd = loads(rr.text)
            mk = dd.get("markets", [])
            info = f"markets={len(mk)} candles={sum(len(x.get('candlesticks', [])) for x in mk)} top_keys={sorted(dd.keys())}"
        else:
            info = rr.text[:300]
        print(f"  tickers={n} span_min={minutes} periods={n*minutes} -> {rr.status_code} {info}")

    batch(100, 100, "100x100")   # exactly 10,000
    batch(100, 101, "100x101")   # 10,100
    batch(101, 10, "101x10")     # 101 tickers
    batch(2, 5000, "2x5000")     # exactly 10,000 via long span
    batch(2, 5001, "2x5001")

    # per-market candles and trades shape, one recent settled window
    m = recent[-1]
    s, e = int(ts(m["open_time"]).timestamp()), int(ts(m["close_time"]).timestamp())
    rr = api.get(f"/series/{SERIES}/markets/{m['ticker']}/candlesticks",
                 {"start_ts": s, "end_ts": e, "period_interval": 1}, save="candles-one.json")
    cs = loads(rr.text).get("candlesticks", []) if rr.status_code == 200 else []
    print(f"\n## shapes. candles for {m['ticker']} -> {rr.status_code}, {len(cs)} candles")
    if cs:
        print("  first candle literal:", rr.text[rr.text.find("{", 1): rr.text.find("{", 1) + 700])
    rr = api.get("/markets/trades", {"ticker": m["ticker"], "limit": 1000}, save="trades-one.json")
    td = loads(rr.text) if rr.status_code == 200 else {}
    print(f"  trades -> {rr.status_code}, {len(td.get('trades', []))} in first page, cursor={'yes' if td.get('cursor') else 'no'}")
    if td.get("trades"):
        print("  first trade literal:", rr.text[rr.text.find("{", 1): rr.text.find("}") + 1])
    # oldest window: is it served by the historical candle/trade endpoints?
    o = ms[0]
    s, e = int(ts(o["open_time"]).timestamp()), int(ts(o["close_time"]).timestamp())
    for label, path, params in [
        ("live candles", f"/series/{SERIES}/markets/{o['ticker']}/candlesticks", {"start_ts": s, "end_ts": e, "period_interval": 1}),
        ("historical candles", f"/historical/markets/{o['ticker']}/candlesticks", {"start_ts": s, "end_ts": e, "period_interval": 1}),
        ("live trades", "/markets/trades", {"ticker": o["ticker"], "limit": 1000}),
        ("historical trades", "/historical/trades", {"ticker": o["ticker"], "limit": 1000}),
    ]:
        rr = api.get(path, params, save=f"oldest-{label.replace(' ', '-')}.json")
        n = "?"
        if rr.status_code == 200:
            dd = loads(rr.text)
            n = len(dd.get("candlesticks", dd.get("trades", [])))
        print(f"  oldest window {o['ticker']} via {label}: {rr.status_code} rows={n}")
    if op:
        rr = api.get(f"/markets/{op[0]['ticker']}/orderbook", save="orderbook-one.json")
        print(f"  orderbook {op[0]['ticker']} -> {rr.status_code} {rr.text[:400]}")

    print(f"\nREST calls made: {api.calls}")


# ---------------------------------------------------------------- WebSocket

async def run_ws(minutes: float) -> None:
    import websockets

    OUT.mkdir(parents=True, exist_ok=True)
    headers = auth_headers("GET", WS_SIGN_PATH)
    if not headers:
        sys.exit("KALSHI_KEY_ID is not set in .env; the WebSocket needs a signed handshake.")
    api = Rest()
    op = loads(api.get("/markets", {"series_ticker": SERIES, "status": "open", "limit": 10}).text)["markets"]
    un = sorted(loads(api.get("/markets", {"series_ticker": SERIES, "status": "unopened", "limit": 1000}).text)["markets"],
                key=lambda m: m["open_time"])
    tickers = [m["ticker"] for m in op] + [m["ticker"] for m in un[:2]]
    print(f"# Step 0 WS run at {datetime.now(timezone.utc).isoformat()}")
    print(f"open: {[m['ticker'] for m in op]}  pre-subscribing unopened: {[m['ticker'] for m in un[:2]]}")
    if not tickers:
        sys.exit("no open or unopened markets (weekend?)")

    raw = (OUT / f"ws-{int(time.time())}.jsonl").open("w")
    stats: dict[str, Counter] = {}
    first: dict[str, str] = {}
    gaps: dict[int, list[float]] = {}
    last_delta: dict[int, float] = {}
    lifecycle: list[str] = []
    sid_name: dict[int, str] = {}

    async with websockets.connect(WS_URL, additional_headers=headers, max_size=None) as ws:
        print("handshake OK")
        cmds = [
            (1, {"channels": ["orderbook_delta"], "market_tickers": tickers}, "book default interval"),
            (2, {"channels": ["trade"], "market_tickers": tickers}, "trade filtered"),
            (3, {"channels": ["ticker"], "market_tickers": tickers}, "ticker filtered"),
            (4, {"channels": ["market_lifecycle_v2"]}, "lifecycle"),
        ]
        for cid, params, _ in cmds:
            await ws.send(json.dumps({"id": cid, "cmd": "subscribe", "params": params}))
        end = time.monotonic() + minutes * 60
        while time.monotonic() < end:
            try:
                msg = await asyncio.wait_for(ws.recv(), timeout=5)
            except asyncio.TimeoutError:
                continue
            recv_ns = time.time_ns()
            raw.write(json.dumps({"recv_ts_ns": recv_ns, "raw": msg}) + "\n")
            d = loads(msg)
            typ, sid = d.get("type", "?"), d.get("sid")
            stats.setdefault(typ, Counter())[sid] += 1
            if typ in ("subscribed", "error", "ok"):
                print(f"  control: {msg[:300]}")
                if typ == "subscribed":
                    sid_name[d["msg"]["sid"]] = d["msg"]["channel"]
                continue
            body = d.get("msg", {})
            tk = body.get("market_ticker", "")
            if typ == "market_lifecycle_v2" or typ.startswith("market_lifecycle") or typ.startswith("event_lifecycle"):
                if SERIES in msg:
                    lifecycle.append(f"{datetime.now(timezone.utc):%H:%M:%S.%f} {msg}")
                    print(f"  lifecycle: {msg[:600]}")
                first.setdefault(f"{typ}/{body.get('event_type')}", msg)
                continue
            first.setdefault(typ, msg)
            if typ == "orderbook_delta":
                t = time.monotonic()
                if sid in last_delta:
                    gaps.setdefault(sid, []).append(t - last_delta[sid])
                last_delta[sid] = t
    raw.close()

    print("\n## message counts by type/sid:", {k: dict(v) for k, v in stats.items()})
    print("sids:", sid_name)
    for k, v in first.items():
        print(f"\n### first {k}\n{v[:1500]}")
    for sid, g in gaps.items():
        g.sort()
        print(f"\ninter-delta gap sid={sid}: n={len(g)} p10={g[len(g)//10]*1000:.1f}ms p50={g[len(g)//2]*1000:.1f}ms min={g[0]*1000:.2f}ms")
    print(f"\n## {SERIES} lifecycle events seen: {len(lifecycle)}")
    for line in lifecycle:
        print(line)

    # item 5: is update_interval_ms accepted, and what comes back for 0 / 100 / bogus
    print("\n## 5. update_interval_ms acceptance")
    for val in (0, 100, 1000, 250):
        async with websockets.connect(WS_URL, additional_headers=auth_headers("GET", WS_SIGN_PATH), max_size=None) as ws:
            await ws.send(json.dumps({"id": 1, "cmd": "subscribe", "params": {
                "channels": ["orderbook_delta"], "market_tickers": tickers[:1], "update_interval_ms": val}}))
            t0, n, reply, arr = time.monotonic(), 0, "", []
            while time.monotonic() - t0 < 12:
                try:
                    msg = await asyncio.wait_for(ws.recv(), timeout=2)
                except asyncio.TimeoutError:
                    continue
                d = loads(msg)
                if d.get("type") in ("subscribed", "error"):
                    reply = msg[:250]
                elif d.get("type") == "orderbook_delta":
                    n += 1
                    arr.append(time.monotonic())
            dg = sorted(b - a for a, b in zip(arr, arr[1:]))
            p = f"min_gap={dg[0]*1000:.1f}ms p50={dg[len(dg)//2]*1000:.1f}ms" if dg else ""
            print(f"  update_interval_ms={val}: reply={reply} deltas_in_12s={n} {p}")


if __name__ == "__main__":
    load_env()
    mode = sys.argv[1] if len(sys.argv) > 1 else "rest"
    if mode == "rest":
        run_rest()
    elif mode == "ws":
        asyncio.run(run_ws(float(sys.argv[2]) if len(sys.argv) > 2 else 17))
    else:
        sys.exit("usage: step0_verify.py rest | ws [minutes]")
