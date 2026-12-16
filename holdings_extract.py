#!/usr/bin/env python3
"""
Bushwood Holdings Extractor (India / INR Edition)
=================================================
Reads PaperBroker account, positions, orders, and fills and joins
agent attribution via client_order_id ("agent-NN-<date>-<leg>-<seq>").
Supports NSE cash equities (1-share micro-capital) and NFO options.

Usage:
  python holdings_extract.py        # writes state/portfolio_holdings.json
  python holdings_extract.py --dry  # print JSON to stdout without writing
"""

import json
import sys
from pathlib import Path

from indian_market import PaperBroker, now_ist, parse_nfo_symbol

ROOT_DIR = Path(__file__).resolve().parent
STATE_DIR = ROOT_DIR / "state"
OUT = STATE_DIR / "portfolio_holdings.json"
DRY = "--dry" in sys.argv


def main():
    broker = PaperBroker(STATE_DIR)
    acct = broker.get_account()
    positions = broker.get_positions()
    orders = broker.get_orders()
    fills = broker.get_fills()

    oid2agent = {}
    for o in orders:
        cid = (o.get("client_order_id") or "").lower()
        if cid.startswith("agent-"):
            parts = cid.split("-")
            if len(parts) >= 2:
                oid2agent[o.get("id")] = f"{parts[0]}-{parts[1]}"

    # Net qty per (symbol, agent) from fills
    sym_agent_qty = {}
    for fl in fills:
        a = oid2agent.get(fl.get("order_id"))
        if not a:
            continue
        sym = fl.get("symbol", "")
        qty = float(fl.get("qty") or 0)
        sign = 1.0 if fl.get("side") == "buy" else -1.0
        sym_agent_qty.setdefault(sym, {})
        sym_agent_qty[sym][a] = sym_agent_qty[sym].get(a, 0.0) + sign * qty

    holdings = []
    for p in positions:
        sym = p.get("symbol", "")
        total_qty = float(p.get("qty", 0))
        avg_entry = float(p.get("avg_entry_price", 0))
        cur_price = float(p.get("current_price", 0))
        mv = float(p.get("market_value", 0))
        cost = float(p.get("cost_basis", 0))
        upl = float(p.get("unrealized_pl", 0))
        upl_pct = float(p.get("unrealized_plpc", 0))

        parsed_opt = parse_nfo_symbol(sym)
        asset_class = "option" if parsed_opt else "equity"

        owners = sym_agent_qty.get(sym, {})
        non_zero = {a: q for a, q in owners.items() if abs(q) > 1e-9}
        if not non_zero or abs(total_qty) < 1e-9:
            agent_splits = [(None, total_qty, 1.0)]
        else:
            sum_q = sum(non_zero.values())
            if abs(sum_q) > 1e-9:
                agent_splits = [(a, q, q / total_qty) for a, q in non_zero.items()]
            else:
                agent_splits = [(None, total_qty, 1.0)]

        for agent_id, aq, frac in agent_splits:
            entry = {
                "symbol": sym,
                "asset_class": asset_class,
                "side": "long" if aq >= 0 else "short",
                "qty": aq,
                "avg_entry": avg_entry,
                "current_price": cur_price,
                "market_value": round(mv * frac, 2),
                "cost_basis": round(cost * frac, 2),
                "unrealized_pl": round(upl * frac, 2),
                "unrealized_plpc": upl_pct,
                "change_today": float(p.get("change_today", 0)),
                "agent": agent_id,
            }
            if parsed_opt:
                entry.update(parsed_opt)
            holdings.append(entry)

    cash = float(acct.get("cash", 0))
    equity = round(cash + sum(h["market_value"] for h in holdings), 2)
    payload = {
        "schemaVersion": 1,
        "currency": "INR",
        "timestamp": now_ist().isoformat(timespec="seconds"),
        "equity": equity,
        "cash": cash,
        "holdings": holdings,
    }

    if DRY:
        print(json.dumps(payload, indent=2))
        return

    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    tmp.replace(OUT)


if __name__ == "__main__":
    main()