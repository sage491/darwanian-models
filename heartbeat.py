#!/usr/bin/env python3
"""
Bushwood Stratton India — Position/Ledger Updater (Heartbeat)
=============================================================
Runs every 5 minutes during NSE/BSE market hours (09:15–15:30 IST).
Reads PaperBroker state (state/paper_*.json), marks open positions against
live Zerodha Kite Connect quotes when NSE is open, and updates dashboard.json
+ positions_live.json in INR (₹). Never places orders; never fabricates ticks.
"""

import json
import subprocess
import sys
from pathlib import Path

from indian_market import (
    KiteClient,
    PaperBroker,
    load_kite_creds,
    market_status,
    now_ist,
    parse_nfo_symbol,
)

ROOT_DIR = Path(__file__).resolve().parent
STATE_DIR = ROOT_DIR / "state"
DASHBOARD = STATE_DIR / "dashboard.json"
LIVE = STATE_DIR / "positions_live.json"


def main():
    st, reason = market_status()
    broker = PaperBroker(STATE_DIR)
    account = broker.get_account()
    positions = broker.get_positions()
    all_orders = broker.get_orders()
    fills = broker.get_fills()
    open_orders = [o for o in all_orders if o.get("status") in ("open", "new", "partially_filled")]

    # Mark open positions to live Kite quotes ONLY if market is open and Kite creds exist
    k_key, k_tok = load_kite_creds()
    if positions and st == "OPEN" and k_key and k_tok:
        try:
            kite = KiteClient(k_key, k_tok)
            syms = [p["symbol"] for p in positions]
            quotes = kite.quote(syms)
            for p in positions:
                q = quotes.get(p["symbol"])
                if q and q.get("last_price"):
                    ltp = float(q["last_price"])
                    qty = float(p["qty"])
                    entry = float(p["avg_entry_price"])
                    mv = round(qty * ltp, 2)
                    cost = round(qty * entry, 2)
                    upl = round(mv - cost, 2)
                    p["current_price"] = str(ltp)
                    p["market_value"] = str(mv)
                    p["unrealized_pl"] = str(upl)
                    p["unrealized_plpc"] = str(round(upl / abs(cost), 5)) if cost else "0.0"
        except Exception as e:
            print(f"Kite mark-to-market warning: {e}", file=sys.stderr)

    cash = float(account.get("cash", 0))
    total_mv = sum(float(p.get("market_value", 0) or 0) for p in positions)
    equity = round(cash + total_mv, 2)
    last_equity = float(account.get("last_equity", equity))
    day_pnl = round(equity - last_equity, 2)

    oid2agent = {}
    for o in all_orders:
        cid = (o.get("client_order_id") or "").lower()
        if cid.startswith("agent-"):
            parts = cid.split("-")
            if len(parts) >= 2:
                oid2agent[o.get("id")] = f"{parts[0]}-{parts[1]}"

    executed_by_agent = {}
    for fl in fills:
        a = oid2agent.get(fl.get("order_id"))
        if a:
            executed_by_agent[a] = executed_by_agent.get(a, 0) + 1
    total_executed = sum(executed_by_agent.values())

    ts = now_ist().isoformat(timespec="seconds")
    live = {
        "timestamp": ts,
        "market_status": st,
        "market_detail": reason,
        "currency": "INR",
        "account_id": account.get("account_number"),
        "equity": equity,
        "cash": cash,
        "day_pnl": day_pnl,
        "positions_count": len(positions),
        "total_executed_orders": total_executed,
        "executed_by_agent": executed_by_agent,
        "positions": [
            {
                "symbol": p.get("symbol"),
                "qty": float(p.get("qty", 0)),
                "avg_entry": float(p.get("avg_entry_price", 0)),
                "current_price": float(p.get("current_price", 0)),
                "market_value": float(p.get("market_value", 0)),
                "unrealized_pl": float(p.get("unrealized_pl", 0)),
                "unrealized_plpc": float(p.get("unrealized_plpc", 0)),
            }
            for p in positions
        ],
        "open_orders": open_orders,
    }
    LIVE.write_text(json.dumps(live, indent=2), encoding="utf-8")

    # Update dashboard.json fund & risk blocks
    if DASHBOARD.exists():
        dash = json.loads(DASHBOARD.read_text(encoding="utf-8"))
        starting_cap = float(account.get("starting_capital", dash["fund"].get("starting_capital", equity)))
        dash["fund"]["currency"] = "INR"
        dash["fund"]["starting_capital"] = starting_cap
        dash["fund"]["current_equity"] = equity
        dash["fund"]["total_pnl"] = round(equity - starting_cap, 2)
        dash["fund"]["total_pnl_pct"] = round((equity / starting_cap - 1) * 100, 3) if starting_cap else 0.0
        dash["fund"]["day_pnl"] = day_pnl
        dash["fund"]["last_updated"] = ts
        dash["fund"]["market_status"] = st

        try:
            attr_holdings = json.loads((STATE_DIR / "portfolio_holdings.json").read_text(encoding="utf-8")).get("holdings", [])
        except Exception:
            attr_holdings = []
        sym_to_agent = {hp.get("symbol"): hp["agent"] for hp in attr_holdings if hp.get("agent")}

        gross_mv = 0.0
        short_option_reserve = 0.0
        by_symbol_mv = {}
        by_agent_notional = {}

        for pos in positions:
            mv = abs(float(pos.get("market_value", 0) or 0))
            sym = pos.get("symbol", "")
            qty = float(pos.get("qty", 0) or 0)
            gross_mv += mv
            by_symbol_mv[sym] = by_symbol_mv.get(sym, 0.0) + mv
            agent = sym_to_agent.get(sym)
            notional = mv
            parsed_opt = parse_nfo_symbol(sym)
            if parsed_opt and qty < 0:
                short_option_reserve += parsed_opt["strike"] * abs(qty)
                notional = parsed_opt["strike"] * abs(qty)
            if agent:
                by_agent_notional[agent] = by_agent_notional.get(agent, 0.0) + notional

        gross_exposure_pct = round(gross_mv / equity * 100, 2) if equity else 0.0
        net_pct = round(sum(float(p.get("market_value", 0) or 0) for p in positions) / equity * 100, 2) if equity else 0.0
        largest_sym = max(by_symbol_mv, key=lambda s: by_symbol_mv[s]) if by_symbol_mv else None
        largest_position_pct = round(by_symbol_mv[largest_sym] / equity * 100, 2) if largest_sym and equity else 0.0
        largest_agent = max(by_agent_notional, key=lambda a: by_agent_notional[a]) if by_agent_notional else None
        largest_agent_pct = round(by_agent_notional[largest_agent] / equity * 100, 2) if largest_agent and equity else 0.0
        day_dd_pct = round(-day_pnl / last_equity * 100, 2) if last_equity and day_pnl < 0 else 0.0

        risk_limits = dash.get("risk", {})
        risk_limits.update({
            "current_drawdown_pct": day_dd_pct,
            "current_leverage": round(gross_exposure_pct / 100, 4),
            "gross_exposure_pct": gross_exposure_pct,
            "net_exposure_pct": net_pct,
            "largest_position_pct": largest_position_pct,
            "largest_position_symbol": largest_sym,
            "largest_agent_pct": largest_agent_pct,
            "largest_agent": largest_agent,
            "short_option_reserve_inr": round(short_option_reserve, 2),
            "computed_at": ts,
        })
        dash["risk"] = risk_limits
        DASHBOARD.write_text(json.dumps(dash, indent=2), encoding="utf-8")

    print(
        f"[{ts}] {st} | Equity: ₹{equity:,.2f} | Cash: ₹{cash:,.2f} | "
        f"Positions: {len(positions)} | Fills: {total_executed} | {reason}"
    )


if __name__ == "__main__":
    main()
    if "--no-refresh" not in sys.argv:
        try:
            subprocess.run([sys.executable, str(ROOT_DIR / "holdings_extract.py")], check=False, capture_output=True)
            subprocess.run([sys.executable, str(ROOT_DIR / "agent_holdings.py")], check=False, capture_output=True)
        except Exception as e:
            print(f"holdings refresh failed: {e}", file=sys.stderr)