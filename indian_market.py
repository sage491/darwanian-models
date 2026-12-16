#!/usr/bin/env python3
"""
Bushwood Stratton India — Zerodha Kite Connect Adapter & Forward Paper Ledger
=============================================================================
Replaces US Alpaca endpoints with:
  1. Strict NSE/BSE market-hours guard (09:15–15:30 IST, Mon–Fri, excl. holidays).
     Zero synthetic ticks and zero simulated fills when the market is closed.
  2. Zerodha Kite Connect v3 REST client (reads KITE_API_KEY / KITE_ACCESS_TOKEN
     from environment or local .env). Never places real orders.
  3. Local Forward Paper Ledger (state/paper_*.json) supporting ANY capital size
     — from ₹100 / ₹200 micro-accounts (1-share NSE cash / ETFs) up to ₹10L+ F&O.
"""

import csv
import io
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

IST = timezone(timedelta(hours=5, minutes=30))
ROOT_DIR = Path(__file__).resolve().parent
_default_state = Path("/app/state") if Path("/app/state").exists() else (ROOT_DIR / "state")
STATE_DIR = Path(os.environ.get("STATE_DIR", str(_default_state)))
STATE_DIR.mkdir(parents=True, exist_ok=True)
ENV_FILES = [ROOT_DIR / ".env", Path(".env")]

KITE_BASE = "https://api.kite.trade"

# Standard NSE holidays (YYYY-MM-DD); extend as NSE publishes annual circulars
NSE_HOLIDAYS = {
    "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-05-28", "2026-06-26", "2026-09-14",
    "2026-10-02", "2026-10-20", "2026-11-10", "2026-11-24", "2026-12-25",
}

MARKET_OPEN = dtime(9, 15)
MARKET_CLOSE = dtime(15, 30)
PRE_OPEN_START = dtime(9, 0)

# Common NSE lot sizes (used for NFO derivatives; NSE cash equities are lot_size=1)
NFO_LOT_SIZES = {
    "NIFTY": 75,
    "BANKNIFTY": 30,
    "FINNIFTY": 65,
    "MIDCPNIFTY": 120,
    "RELIANCE": 500,
    "TCS": 175,
    "INFY": 400,
    "HDFCBANK": 550,
    "ICICIBANK": 700,
    "SBIN": 750,
    "TATAMOTORS": 550,
    "ITC": 1600,
}

# Micro-capital friendly NSE cash symbols (typically < ₹100–₹200/share)
MICRO_EQUITY_WATCHLIST = [
    "NSE:NIFTYBEES",   # Nifty 50 ETF (~₹260)
    "NSE:GOLDBEES",    # Gold ETF (~₹65)
    "NSE:IDEA",        # Vodafone Idea
    "NSE:YESBANK",     # Yes Bank
    "NSE:SUZLON",      # Suzlon Energy
    "NSE:NHPC",        # NHPC
    "NSE:IRFC",        # IRFC
    "NSE:PNB",         # Punjab National Bank
]


def now_ist() -> datetime:
    return datetime.now(IST)


def market_status(dt: Optional[datetime] = None) -> Tuple[str, str]:
    """Return (status, human_reason) for NSE/BSE in IST."""
    dt = dt or now_ist()
    day_str = dt.strftime("%Y-%m-%d")
    if dt.weekday() >= 5:
        day_name = dt.strftime("%A")
        return "CLOSED", f"NSE/BSE closed ({day_name} weekend — opens Mon 09:15 IST)"
    if day_str in NSE_HOLIDAYS:
        return "CLOSED", f"NSE/BSE closed (Exchange Holiday {day_str})"
    t = dt.time()
    if PRE_OPEN_START <= t < MARKET_OPEN:
        return "PRE_MARKET", "NSE Pre-Open session (09:00–09:15 IST; equity orders open 09:15 IST)"
    if MARKET_OPEN <= t <= MARKET_CLOSE:
        return "OPEN", "NSE/BSE LIVE (09:15–15:30 IST)"
    if t < PRE_OPEN_START:
        return "CLOSED", "NSE/BSE closed (Pre-market opens 09:00 IST, Market 09:15 IST)"
    return "CLOSED", "NSE/BSE closed (After-hours — closed at 15:30 IST)"


def is_nse_open(dt: Optional[datetime] = None) -> bool:
    status, _ = market_status(dt)
    return status == "OPEN"


def load_kite_creds() -> Tuple[Optional[str], Optional[str]]:
    """Load KITE_API_KEY and KITE_ACCESS_TOKEN from env or local .env."""
    key = os.environ.get("KITE_API_KEY")
    tok = os.environ.get("KITE_ACCESS_TOKEN")
    if key and tok:
        return key.strip(), tok.strip()
    for env_path in ENV_FILES:
        if env_path.exists():
            env = {}
            for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
            k = env.get("KITE_API_KEY")
            t = env.get("KITE_ACCESS_TOKEN")
            if k and t:
                return k, t
    return None, None


def parse_nfo_symbol(symbol: str) -> Optional[Dict]:
    """
    Parse NSE NFO option symbol like:
      - Monthly: NIFTY26DEC24500PE, RELIANCE26DEC1300CE
      - Weekly:  NIFTY26D0324500CE (YY + 1-char month + DD + strike + CE/PE)
    Returns dict or None if equity/cash symbol.
    """
    sym = symbol.replace("NFO:", "").replace("NSE:", "").strip().upper()
    m_mon = re.match(r"^([A-Z&_-]+?)(\d{2})(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)(\d+(?:\.\d+)?)(CE|PE)$", sym)
    if m_mon:
        und, yy, mon, strike, cp = m_mon.groups()
        return {
            "underlying": und,
            "expiry": f"20{yy}-{mon}",
            "otype": "call" if cp == "CE" else "put",
            "strike": float(strike),
        }
    m_wk = re.match(r"^([A-Z&_-]+?)(\d{2})([1-9OND])(\d{2})(\d+(?:\.\d+)?)(CE|PE)$", sym)
    if m_wk:
        und, yy, mcode, dd, strike, cp = m_wk.groups()
        return {
            "underlying": und,
            "expiry": f"20{yy}-{mcode}-{dd}",
            "otype": "call" if cp == "CE" else "put",
            "strike": float(strike),
        }
    return None


def lot_size_for(symbol: str) -> int:
    """Return 1 for NSE cash equities, or NFO lot size for derivatives."""
    parsed = parse_nfo_symbol(symbol)
    if parsed:
        return NFO_LOT_SIZES.get(parsed["underlying"], 1)
    if symbol.upper().startswith("NFO:"):
        base = symbol.split(":", 1)[1]
        for und, sz in NFO_LOT_SIZES.items():
            if base.startswith(und):
                return sz
    return 1


class KiteClient:
    """Read-only Zerodha Kite Connect v3 REST client. Never places real orders."""

    def __init__(self, api_key: Optional[str] = None, access_token: Optional[str] = None):
        k, t = load_kite_creds()
        self.api_key = api_key or k
        self.access_token = access_token or t
        if not self.api_key or not self.access_token:
            raise RuntimeError(
                "Missing KITE_API_KEY / KITE_ACCESS_TOKEN. "
                "Set them in environment or .env to fetch real Zerodha Kite Connect data."
            )

    def _get(self, path: str, params: Optional[List[Tuple[str, str]]] = None) -> dict:
        url = f"{KITE_BASE}{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        req = urllib.request.Request(
            url,
            headers={
                "X-Kite-Version": "3",
                "Authorization": f"token {self.api_key}:{self.access_token}",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read().decode("utf-8")
                payload = json.loads(raw)
                if payload.get("status") == "error":
                    raise RuntimeError(f"Kite API error: {payload.get('message')}")
                return payload.get("data", payload)
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"Kite HTTP {e.code} on {path}: {body}") from e

    def profile(self) -> dict:
        return self._get("/user/profile")

    def quote(self, instruments: List[str]) -> dict:
        params = [("i", sym) for sym in instruments]
        return self._get("/quote", params)

    def ltp(self, instruments: List[str]) -> dict:
        params = [("i", sym) for sym in instruments]
        return self._get("/quote/ltp", params)

    def ohlc(self, instruments: List[str]) -> dict:
        params = [("i", sym) for sym in instruments]
        return self._get("/quote/ohlc", params)

    def historical(self, instrument_token: int, interval: str, from_dt: str, to_dt: str) -> List[dict]:
        data = self._get(
            f"/instruments/historical/{instrument_token}/{interval}",
            [("from", from_dt), ("to", to_dt)],
        )
        candles = data.get("candles", []) if isinstance(data, dict) else []
        # Format: [timestamp, open, high, low, close, volume]
        return [
            {"t": c[0], "o": c[1], "h": c[2], "l": c[3], "c": c[4], "v": c[5]}
            for c in candles
        ]

    def instruments(self, exchange: str = "NSE", force_refresh: bool = False) -> List[dict]:
        """Fetch and cache daily Kite instrument dump (needed to map symbol -> token & option chain)."""
        cache = STATE_DIR / f"kite_instruments_{exchange.upper()}.csv"
        today_str = date.today().isoformat()
        if not force_refresh and cache.exists():
            mtime_date = datetime.fromtimestamp(cache.stat().st_mtime, IST).date().isoformat()
            if mtime_date == today_str:
                return list(csv.DictReader(io.StringIO(cache.read_text(encoding="utf-8"))))

        url = f"{KITE_BASE}/instruments/{exchange.upper()}"
        req = urllib.request.Request(
            url,
            headers={
                "X-Kite-Version": "3",
                "Authorization": f"token {self.api_key}:{self.access_token}",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as r:
            text = r.read().decode("utf-8")
        STATE_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_text(text, encoding="utf-8")
        return list(csv.DictReader(io.StringIO(text)))


class PaperBroker:
    """
    Local Paper Execution & Position Ledger in INR (₹).
    Supports micro-capital (₹100, ₹200) up to institutional capital (₹10L+).
    Never places real orders and refuses to fill when NSE/BSE is closed.
    """

    def __init__(self, state_dir: Path = STATE_DIR):
        self.state_dir = state_dir
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.account_file = self.state_dir / "paper_account.json"
        self.orders_file = self.state_dir / "paper_orders.json"
        self.positions_file = self.state_dir / "paper_positions.json"
        self.fills_file = self.state_dir / "paper_fills.json"

    def init_account(self, starting_capital: float = 200.0, num_agents: int = 10) -> dict:
        """Initialize or reset the paper account with any capital (e.g. ₹100, ₹200, ₹10,000)."""
        if starting_capital <= 0:
            raise ValueError("starting_capital must be > 0")
        acct = {
            "account_number": "KITE-PAPER-IN",
            "currency": "INR",
            "starting_capital": round(float(starting_capital), 2),
            "cash": round(float(starting_capital), 2),
            "last_equity": round(float(starting_capital), 2),
            "equity": round(float(starting_capital), 2),
            "per_agent_allocation": round(float(starting_capital) / max(1, num_agents), 2),
            "num_agents": num_agents,
            "status": "ACTIVE",
            "created_at": now_ist().isoformat(timespec="seconds"),
        }
        self._write_atomic(self.account_file, acct)
        if not self.orders_file.exists():
            self._write_atomic(self.orders_file, [])
        if not self.positions_file.exists():
            self._write_atomic(self.positions_file, [])
        if not self.fills_file.exists():
            self._write_atomic(self.fills_file, [])
        return acct

    def get_account(self) -> dict:
        if not self.account_file.exists():
            default_cap = float(os.environ.get("PAPER_STARTING_CAPITAL", "200"))
            return self.init_account(default_cap)
        return json.loads(self.account_file.read_text(encoding="utf-8"))

    def get_orders(self) -> List[dict]:
        if not self.orders_file.exists():
            return []
        return json.loads(self.orders_file.read_text(encoding="utf-8"))

    def get_positions(self) -> List[dict]:
        if not self.positions_file.exists():
            return []
        return json.loads(self.positions_file.read_text(encoding="utf-8"))

    def get_fills(self) -> List[dict]:
        if not self.fills_file.exists():
            return []
        return json.loads(self.fills_file.read_text(encoding="utf-8"))

    def place_paper_order(
        self,
        symbol: str,
        side: str,
        qty: int,
        client_order_id: str,
        live_quote: dict,
        order_type: str = "MARKET",
        limit_price: Optional[float] = None,
    ) -> dict:
        """
        Execute a paper order strictly during NSE market hours using live Kite quote data.
        """
        status, reason = market_status()
        if status != "OPEN":
            raise RuntimeError(f"Order rejected: {reason}. Paper engine does not hallucinate trades outside market hours.")

        side = side.upper()
        if side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        if qty <= 0 or int(qty) != qty:
            raise ValueError("qty must be a positive whole integer")

        depth = live_quote.get("depth") or {}
        buys = depth.get("buy") or []
        sells = depth.get("sell") or []
        ltp = float(live_quote.get("last_price") or 0)
        best_ask = float(sells[0]["price"]) if sells and sells[0].get("price") else ltp
        best_bid = float(buys[0]["price"]) if buys and buys[0].get("price") else ltp

        fill_price = best_ask if side == "BUY" else best_bid
        if fill_price <= 0:
            raise RuntimeError(f"No valid live price available for {symbol}")

        if order_type.upper() == "LIMIT" and limit_price is not None:
            if side == "BUY" and fill_price > limit_price:
                raise RuntimeError(f"Limit BUY ₹{limit_price} below live ask ₹{fill_price}; order not filled.")
            if side == "SELL" and fill_price < limit_price:
                raise RuntimeError(f"Limit SELL ₹{limit_price} above live bid ₹{fill_price}; order not filled.")

        acct = self.get_account()
        notional = round(fill_price * qty, 2)
        if side == "BUY" and notional > acct["cash"]:
            raise RuntimeError(
                f"Insufficient paper cash: order requires ₹{notional:,.2f}, available ₹{acct['cash']:,.2f}"
            )

        now_iso = now_ist().isoformat(timespec="seconds")
        order_id = f"paper-{int(now_ist().timestamp())}-{len(self.get_orders()) + 1}"

        order = {
            "id": order_id,
            "client_order_id": client_order_id,
            "symbol": symbol,
            "side": side.lower(),
            "qty": str(qty),
            "filled_qty": str(qty),
            "filled_avg_price": str(round(fill_price, 2)),
            "order_type": order_type.lower(),
            "status": "filled",
            "submitted_at": now_iso,
            "filled_at": now_iso,
        }
        fill = {
            "order_id": order_id,
            "symbol": symbol,
            "side": side.lower(),
            "qty": str(qty),
            "price": str(round(fill_price, 2)),
            "transaction_time": now_iso,
        }

        orders = self.get_orders()
        orders.append(order)
        self._write_atomic(self.orders_file, orders)

        fills = self.get_fills()
        fills.append(fill)
        self._write_atomic(self.fills_file, fills)

        # Update cash & positions
        if side == "BUY":
            acct["cash"] = round(acct["cash"] - notional, 2)
        else:
            acct["cash"] = round(acct["cash"] + notional, 2)
        self._update_position(symbol, side, qty, fill_price)
        self._write_atomic(self.account_file, acct)
        return order

    def _update_position(self, symbol: str, side: str, qty: int, price: float) -> None:
        positions = self.get_positions()
        signed_qty = qty if side == "BUY" else -qty
        pos = next((p for p in positions if p["symbol"] == symbol), None)
        if not pos:
            positions.append({
                "symbol": symbol,
                "asset_class": "option" if parse_nfo_symbol(symbol) else "us_equity",  # kept compatible
                "qty": str(signed_qty),
                "avg_entry_price": str(round(price, 2)),
                "current_price": str(round(price, 2)),
                "market_value": str(round(signed_qty * price, 2)),
                "cost_basis": str(round(signed_qty * price, 2)),
                "unrealized_pl": "0.0",
                "unrealized_plpc": "0.0",
                "change_today": "0.0",
            })
        else:
            old_qty = float(pos["qty"])
            new_qty = old_qty + signed_qty
            if new_qty == 0:
                positions.remove(pos)
            else:
                pos["qty"] = str(int(new_qty))
                pos["current_price"] = str(round(price, 2))
                pos["market_value"] = str(round(new_qty * price, 2))
                pos["cost_basis"] = str(round(new_qty * float(pos["avg_entry_price"]), 2))
        self._write_atomic(self.positions_file, positions)

    @staticmethod
    def _write_atomic(path: Path, data) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(path)
