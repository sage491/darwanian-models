#!/usr/bin/env python3
"""
Bushwood Market Data CLI (India / Zerodha Kite Connect Edition)
===============================================================
Reads KITE_API_KEY and KITE_ACCESS_TOKEN from env or .env.
Zero synthetic data: all quotes/bars/chains come from Zerodha Kite Connect,
and paper orders execute ONLY during NSE/BSE hours (09:15–15:30 IST, Mon–Fri).

Usage:
  python market_feed.py status                              # IST time & NSE/BSE market status
  python market_feed.py init-paper [200]                    # init INR paper account (e.g. ₹100, ₹200, ₹10000)
  python market_feed.py account                             # paper equity, cash, per-agent allocation (₹)
  python market_feed.py snapshot NSE:RELIANCE,NSE:GOLDBEES  # live Kite quotes + OHLC
  python market_feed.py quote NSE:NIFTYBEES                 # latest LTP / bid / ask
  python market_feed.py bars NSE:RELIANCE --days 5          # historical candles via Kite
  python market_feed.py chain NIFTY [--calls|--puts]        # NFO option chain via Kite instruments + quote
  python market_feed.py movers                              # NIFTY 50, BANKNIFTY, NIFTYBEES, GOLDBEES
  python market_feed.py paper-order agent-01 BUY 1 NSE:GOLDBEES  # forward paper order (market hours only)
"""

import json
import sys
from datetime import timedelta
from pathlib import Path

from indian_market import (
    KiteClient,
    PaperBroker,
    market_status,
    now_ist,
    parse_nfo_symbol,
)


def fmt_kite_quote(q: dict) -> dict:
    ohlc = q.get("ohlc") or {}
    depth = q.get("depth") or {}
    buys = depth.get("buy") or []
    sells = depth.get("sell") or []
    return {
        "last": q.get("last_price"),
        "bid": buys[0].get("price") if buys else None,
        "ask": sells[0].get("price") if sells else None,
        "open": ohlc.get("open"),
        "high": ohlc.get("high"),
        "low": ohlc.get("low"),
        "close_yesterday": ohlc.get("close"),
        "volume": q.get("volume"),
        "oi": q.get("oi"),
    }


def norm_sym(sym: str) -> str:
    sym = sym.strip().upper()
    if ":" in sym:
        return sym
    if parse_nfo_symbol(sym):
        return f"NFO:{sym}"
    if sym in ("NIFTY", "NIFTY50", "NIFTY 50"):
        return "NSE:NIFTY 50"
    if sym in ("BANKNIFTY", "NIFTY BANK"):
        return "NSE:NIFTY BANK"
    return f"NSE:{sym}"


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1].lower()
    args = sys.argv[2:]
    broker = PaperBroker()

    if cmd == "status":
        st, reason = market_status()
        print(json.dumps({
            "ist_time": now_ist().isoformat(timespec="seconds"),
            "market_status": st,
            "detail": reason,
        }, indent=2))
        return

    if cmd == "init-paper":
        cap = float(args[0]) if args else 200.0
        num_agents = int(args[1]) if len(args) > 1 else 10
        acct = broker.init_account(starting_capital=cap, num_agents=num_agents)
        print(json.dumps(acct, indent=2))
        return

    if cmd == "account":
        acct = broker.get_account()
        st, reason = market_status()
        positions = broker.get_positions()
        acct_out = {
            "account": acct.get("account_number"),
            "currency": acct.get("currency", "INR"),
            "starting_capital": acct.get("starting_capital"),
            "equity": acct.get("equity"),
            "cash": acct.get("cash"),
            "per_agent_allocation": acct.get("per_agent_allocation"),
            "open_positions": len(positions),
            "market_status": st,
            "market_detail": reason,
            "paper": True,
        }
        print(json.dumps(acct_out, indent=2))
        return

    # Commands below require live Zerodha Kite Connect credentials
    try:
        kite = KiteClient()
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)

    if cmd == "snapshot":
        if not args:
            print("Usage: python market_feed.py snapshot NSE:RELIANCE,NSE:GOLDBEES", file=sys.stderr)
            sys.exit(1)
        syms = [norm_sym(s) for s in args[0].split(",")]
        res = kite.quote(syms)
        print(json.dumps({s: fmt_kite_quote(v) for s, v in res.items()}, indent=2))

    elif cmd == "quote":
        if not args:
            print("Usage: python market_feed.py quote NSE:NIFTYBEES", file=sys.stderr)
            sys.exit(1)
        sym = norm_sym(args[0])
        res = kite.quote([sym])
        print(json.dumps(fmt_kite_quote(res.get(sym, {})), indent=2))

    elif cmd == "bars":
        if not args:
            print("Usage: python market_feed.py bars NSE:RELIANCE --days 5", file=sys.stderr)
            sys.exit(1)
        sym = norm_sym(args[0])
        days = 5
        interval = "day"
        for i, a in enumerate(args[1:]):
            if a == "--days" and i + 2 < len(args):
                days = int(args[i + 2])
            elif a == "--hour":
                interval = "60minute"
        exch, tradingsymbol = sym.split(":", 1)
        insts = kite.instruments(exch)
        match = next((r for r in insts if r["tradingsymbol"] == tradingsymbol), None)
        if not match:
            print(f"ERROR: instrument {sym} not found in Kite {exch} dump", file=sys.stderr)
            sys.exit(1)
        to_dt = now_ist()
        from_dt = to_dt - timedelta(days=days)
        bars = kite.historical(
            int(match["instrument_token"]),
            interval,
            from_dt.strftime("%Y-%m-%d %H:%M:%S"),
            to_dt.strftime("%Y-%m-%d %H:%M:%S"),
        )
        print(json.dumps(bars, indent=2))

    elif cmd == "chain":
        if not args:
            print("Usage: python market_feed.py chain NIFTY [--expiry YYYY-MM-DD] [--calls|--puts]", file=sys.stderr)
            sys.exit(1)
        und = args[0].upper().replace("NSE:", "").replace("NFO:", "")
        expiry = None
        otype = None
        limit = 10
        rest = args[1:]
        for i, a in enumerate(rest):
            if a == "--expiry" and i + 1 < len(rest):
                expiry = rest[i + 1]
            elif a == "--calls":
                otype = "CE"
            elif a == "--puts":
                otype = "PE"
            elif a == "--strikes" and i + 1 < len(rest):
                limit = int(rest[i + 1])

        nfo = kite.instruments("NFO")
        opts = [
            r for r in nfo
            if r.get("name") == und
            and r.get("instrument_type") in ("CE", "PE")
            and (not expiry or r.get("expiry") == expiry)
            and (not otype or r.get("instrument_type") == otype)
        ]
        opts.sort(key=lambda r: (r.get("expiry", ""), float(r.get("strike") or 0)))
        opts = opts[:limit]
        if not opts:
            print(json.dumps({"underlying": und, "contracts": []}, indent=2))
            return
        q_syms = [f"NFO:{r['tradingsymbol']}" for r in opts]
        quotes = kite.quote(q_syms)
        rows = []
        for r in opts:
            ksym = f"NFO:{r['tradingsymbol']}"
            q = fmt_kite_quote(quotes.get(ksym, {}))
            rows.append({
                "contract": ksym,
                "strike": float(r["strike"]),
                "type": "call" if r["instrument_type"] == "CE" else "put",
                "expiry": r["expiry"],
                "lot_size": int(r["lot_size"]),
                "last": q["last"],
                "bid": q["bid"],
                "ask": q["ask"],
                "oi": q["oi"],
            })
        print(json.dumps({"underlying": und, "contracts": rows}, indent=2))

    elif cmd == "movers":
        syms = ["NSE:NIFTY 50", "NSE:NIFTY BANK", "NSE:NIFTYBEES", "NSE:GOLDBEES"]
        res = kite.quote(syms)
        print(json.dumps({s: fmt_kite_quote(res.get(s, {})) for s in syms}, indent=2))

    elif cmd == "paper-order":
        if len(args) < 4:
            print("Usage: python market_feed.py paper-order <agent_id> <BUY|SELL> <qty> <SYMBOL>", file=sys.stderr)
            sys.exit(1)
        agent_id, side, qty_s, raw_sym = args[0], args[1], args[2], args[3]
        sym = norm_sym(raw_sym)
        q = kite.quote([sym]).get(sym)
        if not q:
            print(f"ERROR: no live quote returned for {sym}", file=sys.stderr)
            sys.exit(1)
        cid = f"{agent_id}-{now_ist().strftime('%Y%m%d')}-leg-1"
        try:
            order = broker.place_paper_order(sym, side, int(qty_s), cid, q)
            print(json.dumps(order, indent=2))
        except RuntimeError as e:
            print(f"ORDER REJECTED: {e}", file=sys.stderr)
            sys.exit(1)

    else:
        print(f"Unknown command: {cmd}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()