#!/usr/bin/env python3
"""
Bushwood Stratton India — Hourly Dashboard Aggregator
=====================================================
Splits per-agent P&L from attributed PaperBroker fills & positions into
state/dashboard.json in INR (₹), scaling dynamically to any starting_capital
(₹100, ₹200, ₹10,000, or ₹10,00,000).
"""

import json
from pathlib import Path

from indian_market import PaperBroker, now_ist

ROOT_DIR = Path(__file__).resolve().parent
STATE_DIR = ROOT_DIR / "state"
DASHBOARD = STATE_DIR / "dashboard.json"


def main():
    if not DASHBOARD.exists():
        return

    broker = PaperBroker(STATE_DIR)
    acct = broker.get_account()
    positions = broker.get_positions()
    orders = broker.get_orders()
    fills = broker.get_fills()

    starting_capital = float(acct.get("starting_capital", 200.0))
    cash = float(acct.get("cash", starting_capital))
    total_mv = sum(float(p.get("market_value", 0) or 0) for p in positions)
    equity = round(cash + total_mv, 2)
    last_equity = float(acct.get("last_equity", starting_capital))

    oid2agent = {}
    for o in orders:
        cid = (o.get("client_order_id") or "").lower()
        if cid.startswith("agent-"):
            parts = cid.split("-")
            if len(parts) >= 2:
                oid2agent[o.get("id")] = f"{parts[0]}-{parts[1]}"

    # Per-agent realized cashflow + open position unrealized P&L
    agent_cashflow = {}
    for fl in fills:
        a = oid2agent.get(fl.get("order_id"))
        if not a:
            continue
        qty = float(fl.get("qty") or 0)
        price = float(fl.get("price") or 0)
        sign = 1.0 if fl.get("side") == "sell" else -1.0
        agent_cashflow[a] = agent_cashflow.get(a, 0.0) + sign * qty * price

    try:
        holdings = json.loads((STATE_DIR / "portfolio_holdings.json").read_text(encoding="utf-8")).get("holdings", [])
    except Exception:
        holdings = []

    agent_open_mv = {}
    for h in holdings:
        a = h.get("agent")
        if a:
            agent_open_mv[a] = agent_open_mv.get(a, 0.0) + float(h.get("market_value", 0) or 0)

    dash = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    active_agents = [ag for ag in dash.get("agents", []) if ag.get("status") == "active"]
    per_agent_alloc = round(starting_capital / max(1, len(active_agents)), 2)

    for ag in dash.get("agents", []):
        aid = ag.get("id")
        alloc = float(ag.get("allocation") or per_agent_alloc)
        if ag.get("status") == "active":
            alloc = per_agent_alloc
            ag["allocation"] = alloc
        pnl = round(agent_cashflow.get(aid, 0.0) + agent_open_mv.get(aid, 0.0), 2)
        ag["daily_pnl"] = pnl
        ag["current_value"] = round(alloc + pnl, 2)
        ag["daily_pnl_pct"] = round((pnl / alloc) * 100, 3) if alloc else 0.0

    dash["fund"]["currency"] = "INR"
    dash["fund"]["starting_capital"] = starting_capital
    dash["fund"]["current_equity"] = equity
    dash["fund"]["total_pnl"] = round(equity - starting_capital, 2)
    dash["fund"]["total_pnl_pct"] = round((equity / starting_capital - 1) * 100, 3) if starting_capital else 0.0
    dash["fund"]["day_pnl"] = round(equity - last_equity, 2)
    dash["fund"]["last_updated"] = now_ist().isoformat(timespec="seconds")

    tmp = DASHBOARD.with_suffix(".tmp")
    tmp.write_text(json.dumps(dash, indent=2), encoding="utf-8")
    tmp.replace(DASHBOARD)


if __name__ == "__main__":
    main()