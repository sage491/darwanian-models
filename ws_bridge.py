#!/usr/bin/env python3
"""
Zerodha Kite WebSocket Bridge — Bushwood Stratton India Edition
===============================================================
Connects to Zerodha Kite Ticker (wss://ws.kite.trade) during NSE/BSE market
hours (09:15–15:30 IST) and evaluates state/triggers.json price thresholds,
logging alerts to state/alerts.json and optionally firing Hermes webhooks.

Zero synthetic ticks: if NSE/BSE is closed (e.g. weekend or after-hours),
the bridge logs the market status and stays in standby without fabricating data.
"""

import hashlib
import hmac
import json
import logging
import os
import signal
import sys
import time
from pathlib import Path

from indian_market import (
    KiteClient,
    load_kite_creds,
    market_status,
    now_ist,
)

ROOT_DIR = Path(__file__).resolve().parent
STATE_DIR = ROOT_DIR / "state"
TRIGGERS_FILE = STATE_DIR / "triggers.json"
LOG_FILE = STATE_DIR / "ws_bridge.log"
ALERTS_FILE = STATE_DIR / "alerts.json"

HERMES_WEBHOOK_URL = os.environ.get("HERMES_WEBHOOK_URL", "http://localhost:8644/webhook/kite-trade-event")
HERMES_WEBHOOK_SECRET = os.environ.get("HERMES_WEBHOOK_SECRET", "")

STATE_DIR.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.FileHandler(str(LOG_FILE), encoding="utf-8"),
        logging.StreamHandler(sys.stdout),
    ],
)
log = logging.getLogger("ws_bridge")

_running = True


def handle_sig(signum, frame):
    global _running
    _running = False


signal.signal(signal.SIGINT, handle_sig)
signal.signal(signal.SIGTERM, handle_sig)


def load_triggers() -> dict:
    if not TRIGGERS_FILE.exists():
        return {"price_triggers": {}, "event_triggers": {}}
    try:
        return json.loads(TRIGGERS_FILE.read_text(encoding="utf-8"))
    except Exception as e:
        log.error(f"Failed to parse triggers.json: {e}")
        return {"price_triggers": {}, "event_triggers": {}}


def record_alert(alert: dict) -> None:
    alerts = []
    if ALERTS_FILE.exists():
        try:
            alerts = json.loads(ALERTS_FILE.read_text(encoding="utf-8"))
        except Exception:
            alerts = []
    alerts.append(alert)
    alerts = alerts[-200:]
    tmp = ALERTS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(alerts, indent=2), encoding="utf-8")
    tmp.replace(ALERTS_FILE)

    if HERMES_WEBHOOK_URL:
        try:
            import urllib.request
            body = json.dumps(alert).encode("utf-8")
            headers = {"Content-Type": "application/json"}
            if HERMES_WEBHOOK_SECRET:
                sig = hmac.new(HERMES_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
                headers["X-Signature"] = sig
            req = urllib.request.Request(HERMES_WEBHOOK_URL, data=body, headers=headers, method="POST")
            urllib.request.urlopen(req, timeout=3)
        except Exception:
            pass


def check_price_triggers(symbol: str, ltp: float, triggers: dict) -> None:
    pt = triggers.get("price_triggers", {}).get(symbol)
    if not pt:
        return
    above = pt.get("above")
    below = pt.get("below")
    if above is not None and ltp >= float(above):
        record_alert({
            "type": "price_trigger",
            "symbol": symbol,
            "condition": f">= ₹{above}",
            "ltp": ltp,
            "timestamp": now_ist().isoformat(timespec="seconds"),
        })
    if below is not None and ltp <= float(below):
        record_alert({
            "type": "price_trigger",
            "symbol": symbol,
            "condition": f"<= ₹{below}",
            "ltp": ltp,
            "timestamp": now_ist().isoformat(timespec="seconds"),
        })


def main():
    st, reason = market_status()
    if st != "OPEN":
        log.info(f"STANDBY: {reason}. No live ticks will be streamed or simulated.")
        if "--once" in sys.argv:
            return
        print("Market is closed. Run with Kite credentials during 09:15–15:30 IST (Mon–Fri).")
        return

    api_key, access_token = load_kite_creds()
    if not api_key or not access_token:
        log.error("Missing KITE_API_KEY / KITE_ACCESS_TOKEN. Cannot connect to Zerodha Kite Ticker.")
        sys.exit(1)

    try:
        from kiteconnect import KiteTicker
    except ImportError:
        log.error("kiteconnect package not installed. Run: pip install kiteconnect")
        sys.exit(1)

    kite = KiteClient(api_key, access_token)
    triggers = load_triggers()
    symbols = list(triggers.get("price_triggers", {}).keys())
    nse_insts = {f"NSE:{r['tradingsymbol']}": int(r["instrument_token"]) for r in kite.instruments("NSE")}
    nfo_insts = {f"NFO:{r['tradingsymbol']}": int(r["instrument_token"]) for r in kite.instruments("NFO")}
    token_to_sym = {}
    tokens = []
    for s in symbols:
        tok = nse_insts.get(s) or nfo_insts.get(s)
        if tok:
            tokens.append(tok)
            token_to_sym[tok] = s

    kws = KiteTicker(api_key, access_token)

    def on_ticks(ws, ticks):
        tr = load_triggers()
        for t in ticks:
            sym = token_to_sym.get(t.get("instrument_token"))
            ltp = t.get("last_price")
            if sym and ltp is not None:
                check_price_triggers(sym, float(ltp), tr)

    def on_connect(ws, response):
        log.info(f"Connected to Zerodha Kite Ticker. Subscribing {len(tokens)} instruments.")
        if tokens:
            ws.subscribe(tokens)
            ws.set_mode(ws.MODE_QUOTE, tokens)

    def on_close(ws, code, reason_msg):
        log.warning(f"Kite Ticker closed ({code}): {reason_msg}")

    kws.on_ticks = on_ticks
    kws.on_connect = on_connect
    kws.on_close = on_close
    kws.connect(threaded=False)


if __name__ == "__main__":
    main()