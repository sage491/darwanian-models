#!/usr/bin/env python3
"""
Bushwood Stratton India — Autonomous Darwinian Paper Trading Runner
===================================================================
Evaluates each active AI agent's strategy_family & mutated params against
REAL Zerodha Kite Connect quotes during NSE/BSE market hours (09:15–15:30 IST).

Strict guarantees:
  - NEVER places real orders on Zerodha Kite.
  - NEVER simulates ticks or executes trades when NSE/BSE is CLOSED.
  - Supports ANY capital size (₹100, ₹200, ₹1,000, ₹10,00,000) by selecting
    affordable NSE cash equities/ETFs or NFO contracts within each agent's budget.
"""

import json
import subprocess
import sys
import time
import uuid
from pathlib import Path

from darwin_evolution import init_indian_roster, run_culling_cycle
from indian_market import (
    KiteClient,
    MICRO_EQUITY_WATCHLIST,
    PaperBroker,
    load_kite_creds,
    market_status,
    now_ist,
)

ROOT_DIR = Path(__file__).resolve().parent
STATE_DIR = ROOT_DIR / "state"
DASHBOARD = STATE_DIR / "dashboard.json"

STANDARD_WATCHLIST = [
    "NSE:RELIANCE",
    "NSE:HDFCBANK",
    "NSE:TCS",
    "NSE:INFY",
    "NSE:ICICIBANK",
    "NSE:SBIN",
    "NSE:TATAMOTORS",
    "NSE:ITC",
]


def append_board_msg(sender: str, to: str, msg_type: str, message: str, re_subject: str = None) -> None:
    today = now_ist().strftime("%Y%m%d")
    f = STATE_DIR / f"messageboard_{today}.json"
    msgs = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    msgs.append({
        "id": f"msg-{int(time.time())}-{uuid.uuid4().hex[:4]}",
        "from": sender,
        "to": to,
        "type": msg_type,
        "re": re_subject,
        "message": message,
        "timestamp": now_ist().isoformat(timespec="seconds"),
        "read": False,
    })
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(msgs, indent=2), encoding="utf-8")
    tmp.replace(f)


def evaluate_agent_signal(agent: dict, quote: dict) -> bool:
    """
    Evaluate an agent's Darwinian strategy_family + mutated params strictly
    on current live Kite quote data (zero lookahead).
    """
    strat = agent.get("strategy_family", "momentum_breakout")
    params = agent.get("params") or {}
    ohlc = quote.get("ohlc") or {}
    ltp = float(quote.get("last_price") or 0)
    day_open = float(ohlc.get("open") or ltp)
    prev_close = float(ohlc.get("close") or ltp)
    if ltp <= 0 or day_open <= 0 or prev_close <= 0:
        return False

    chg_from_open_pct = ((ltp - day_open) / day_open) * 100.0
    chg_from_prev_pct = ((ltp - prev_close) / prev_close) * 100.0

    if strat == "momentum_breakout":
        thresh = float(params.get("entry_pct", 0.4))
        return chg_from_open_pct >= thresh and ltp > prev_close
    if strat == "mean_reversion":
        thresh = float(params.get("entry_pct", -0.6))
        return chg_from_open_pct <= thresh
    if strat == "vwap_reclaim":
        thresh = float(params.get("entry_pct", 0.2))
        avg_p = float(quote.get("average_price") or day_open)
        return ltp > avg_p and chg_from_open_pct >= thresh
    if strat == "rsi_pullback":
        return chg_from_prev_pct <= -0.35 and ltp >= float(ohlc.get("low") or ltp) * 1.001
    # sma_crossover / default: positive intraday trend
    return ltp > day_open and chg_from_prev_pct >= 0.1


def run_cycle() -> None:
    st, reason = market_status()
    if st != "OPEN":
        print(f"[{now_ist().isoformat(timespec='seconds')}] STANDBY: {reason}. Zero trades executed.")
        return

    k_key, k_tok = load_kite_creds()
    if not k_key or not k_tok:
        print("ERROR: Missing KITE_API_KEY / KITE_ACCESS_TOKEN. Connect your Kite account first.", file=sys.stderr)
        return

    kite = KiteClient(k_key, k_tok)
    broker = PaperBroker(STATE_DIR)
    acct = broker.get_account()
    orders = broker.get_orders()
    today_prefix = now_ist().strftime("%Y%m%d")

    if not DASHBOARD.exists():
        init_indian_roster(float(acct.get("starting_capital", 200.0)))

    dash = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    active_agents = [a for a in dash.get("agents", []) if a.get("status") == "active"]
    if not active_agents:
        print("No active agents in dashboard.json.")
        return

    per_alloc = float(acct.get("per_agent_allocation") or (acct["cash"] / len(active_agents)))
    watchlist = list(MICRO_EQUITY_WATCHLIST)
    if per_alloc >= 1500:
        watchlist += STANDARD_WATCHLIST

    quotes = kite.quote(watchlist)
    affordable = []
    for sym in watchlist:
        q = quotes.get(sym) or {}
        ltp = float(q.get("last_price") or 0)
        if 0 < ltp <= per_alloc:
            affordable.append((sym, q, ltp))

    if not affordable:
        print(
            f"[{now_ist().isoformat(timespec='seconds')}] No watchlist symbol <= per-agent allocation ₹{per_alloc:.2f}."
        )
        return

    for idx, ag in enumerate(active_agents):
        aid = ag["id"]
        already_today = any(
            (o.get("client_order_id") or "").startswith(f"{aid}-{today_prefix}-")
            for o in orders
        )
        if already_today:
            continue

        sym, q, ltp = affordable[idx % len(affordable)]
        if evaluate_agent_signal(ag, q) and acct["cash"] >= ltp:
            qty = 1
            cid = f"{aid}-{today_prefix}-leg-1"
            append_board_msg(
                aid, "charlie", "order_request",
                f"[{ag.get('strategy_family')}] BUY {qty} {sym} @ ₹{ltp:.2f}",
                re_subject=f"[{aid}] BUY {qty} {sym}"
            )
            try:
                order = broker.place_paper_order(sym, "BUY", qty, cid, q)
                append_board_msg(
                    "charlie", aid, "order_executed",
                    f"EXECUTED {sym} qty={qty} @ ₹{order['filled_avg_price']} (id={order['id']})"
                )
                acct = broker.get_account()
                orders = broker.get_orders()
                print(f"[{now_ist().strftime('%H:%M:%S')}] {aid} ({ag['name']}) EXECUTED BUY {qty} {sym} @ ₹{order['filled_avg_price']}")
            except RuntimeError as e:
                append_board_msg("charlie", aid, "order_rejected_paper", str(e))

    subprocess.run([sys.executable, str(ROOT_DIR / "heartbeat.py")], check=False)
    subprocess.run([sys.executable, str(ROOT_DIR / "hourly_dashboard.py")], check=False)


def main():
    daemon = "--daemon" in sys.argv
    if not daemon:
        run_cycle()
        return

    print("Bushwood Stratton India Darwinian Runner started (--daemon). Waiting for NSE hours 09:15–15:30 IST...")
    last_culled_date = None
    while True:
        try:
            run_cycle()
            now = now_ist()
            # Run EOD Darwinian culling once per weekday after 15:30 IST
            if now.weekday() < 5 and now.hour == 15 and now.minute >= 31:
                today_str = now.strftime("%Y-%m-%d")
                if last_culled_date != today_str:
                    run_culling_cycle()
                    last_culled_date = today_str
                    print(f"[{now.isoformat(timespec='seconds')}] EOD Darwinian culling cycle executed.")
        except Exception as e:
            print(f"Runner error: {e}", file=sys.stderr)
        time.sleep(60)


if __name__ == "__main__":
    main()
