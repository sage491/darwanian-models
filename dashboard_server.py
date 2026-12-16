#!/usr/bin/env python3
"""
Bushwood Stratton India — Paper Trading Dashboard Server
========================================================
Reads strictly from real state files (state/paper_*.json, state/dashboard.json,
state/positions_live.json, state/agent_holdings.json) and Zerodha Kite Connect.
Never generates synthetic ticks or simulated trades.
"""

import base64
import hashlib
import json
import os
import struct
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from socketserver import ThreadingMixIn

from darwin_evolution import init_indian_roster, run_culling_cycle
from indian_market import (
    KiteClient,
    PaperBroker,
    STATE_DIR,
    load_kite_creds,
    market_status,
    now_ist,
)

PORT = int(os.environ.get("PORT", "8050"))
ROOT_DIR = Path(__file__).resolve().parent
ENV_FILE = ROOT_DIR / ".env"
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def get_kite_profile_status() -> dict:
    k, t = load_kite_creds()
    if not k or not t:
        return {"connected": False, "detail": "Not configured (add KITE_API_KEY & KITE_ACCESS_TOKEN)"}
    try:
        prof = KiteClient(k, t).profile()
        return {
            "connected": True,
            "user_id": prof.get("user_id"),
            "user_name": prof.get("user_name"),
            "detail": f"Connected: {prof.get('user_name')} ({prof.get('user_id')})",
        }
    except Exception as e:
        return {"connected": False, "detail": f"Kite auth error: {e}"}


def build_state_payload() -> dict:
    st, reason = market_status()
    broker = PaperBroker(STATE_DIR)
    acct = broker.get_account()
    positions = broker.get_positions()
    orders = broker.get_orders()
    fills = broker.get_fills()

    dash = {}
    dash_file = STATE_DIR / "dashboard.json"
    if dash_file.exists():
        dash = json.loads(dash_file.read_text(encoding="utf-8"))

    starting_cap = float(acct.get("starting_capital", 200.0))
    cash = float(acct.get("cash", starting_cap))
    mv = sum(float(p.get("market_value", 0) or 0) for p in positions)
    equity = round(cash + mv, 2)
    total_earned = round(equity - starting_cap, 2)
    total_earned_pct = round((total_earned / starting_cap) * 100, 3) if starting_cap else 0.0

    today = now_ist().strftime("%Y%m%d")
    mb_file = STATE_DIR / f"messageboard_{today}.json"
    messages = json.loads(mb_file.read_text(encoding="utf-8")) if mb_file.exists() else []

    evo_file = STATE_DIR / "evolution_log.json"
    evolution_log = json.loads(evo_file.read_text(encoding="utf-8")) if evo_file.exists() else []

    agents = sorted(
        dash.get("agents", []),
        key=lambda a: float(a.get("daily_pnl_pct", 0) or 0),
        reverse=True,
    )

    return {
        "ist_time": now_ist().isoformat(timespec="seconds"),
        "market_status": st,
        "market_detail": reason,
        "generation": dash.get("fund", {}).get("generation", 1),
        "kite": get_kite_profile_status(),
        "account": {
            "account_number": acct.get("account_number"),
            "starting_capital": starting_cap,
            "equity": equity,
            "cash": cash,
            "total_earned": total_earned,
            "total_earned_pct": total_earned_pct,
            "per_agent_allocation": acct.get("per_agent_allocation"),
        },
        "agents": agents,
        "positions": positions,
        "orders": list(reversed(orders[-50:])),
        "fills": list(reversed(fills[-50:])),
        "messages": list(reversed(messages[-40:])),
        "evolution_log": evolution_log[:20],
    }


HTML_PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Bushwood Stratton India — Paper Trading Dashboard</title>
<style>
  :root {
    --bg: #0b0f14; --card: #121821; --border: #1e293b;
    --gold: #f59e0b; --green: #10b981; --red: #ef4444; --text: #e2e8f0; --muted: #94a3b8;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; font-family: system-ui, -apple-system, sans-serif; }
  body { background: var(--bg); color: var(--text); padding: 24px; max-width: 1360px; margin: 0 auto; }
  .header { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; padding-bottom: 18px; border-bottom: 1px solid var(--border); margin-bottom: 20px; }
  h1 { font-size: 22px; color: #fff; }
  .sub { font-size: 13px; color: var(--gold); margin-top: 3px; }
  .pill { padding: 5px 12px; border-radius: 999px; font-size: 12px; font-weight: 700; display: inline-block; }
  .pill-open { background: rgba(16,185,129,.15); color: var(--green); border: 1px solid var(--green); }
  .pill-closed { background: rgba(239,68,68,.15); color: var(--red); border: 1px solid var(--red); }
  .pill-ok { background: rgba(16,185,129,.15); color: var(--green); border: 1px solid var(--green); }
  .pill-warn { background: rgba(245,158,11,.15); color: var(--gold); border: 1px solid var(--gold); }
  .grid-4 { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 14px; margin-bottom: 20px; }
  .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
  .label { font-size: 11px; text-transform: uppercase; color: var(--muted); font-weight: 700; }
  .val { font-size: 24px; font-weight: 800; margin-top: 6px; color: #fff; }
  .controls { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; margin-bottom: 20px; }
  @media (max-width: 850px) { .controls { grid-template-columns: 1fr; } }
  .row { display: flex; gap: 8px; flex-wrap: wrap; margin-top: 10px; align-items: center; }
  input { background: #090d12; border: 1px solid var(--border); color: #fff; padding: 8px 10px; border-radius: 6px; font-size: 13px; flex: 1; min-width: 140px; }
  button { background: var(--gold); color: #000; border: none; padding: 8px 14px; border-radius: 6px; font-weight: 700; cursor: pointer; font-size: 13px; }
  button.secondary { background: #1e293b; color: #fff; border: 1px solid #334155; }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th { text-align: left; padding: 10px 12px; background: #161e29; color: var(--muted); font-size: 11px; text-transform: uppercase; }
  td { padding: 10px 12px; border-bottom: 1px solid #1a232f; }
  .section { margin-bottom: 20px; }
  .section h2 { font-size: 15px; margin-bottom: 10px; color: #fff; }
  .msg { font-size: 12px; margin-top: 8px; color: var(--muted); }
  .pos { color: var(--green); font-weight: 700; }
  .neg { color: var(--red); font-weight: 700; }
</style>
</head>
<body>

<div class="header">
  <div>
    <h1>Bushwood Stratton India — Paper Trading Desk</h1>
    <div class="sub">Zerodha Kite Connect (Read-Only Market Feed) + Local INR Paper Ledger</div>
  </div>
  <div style="display:flex; gap:8px; align-items:center; flex-wrap:wrap;">
    <span id="gen-pill" class="pill pill-ok">Gen 1</span>
    <span id="market-pill" class="pill pill-closed">Checking NSE...</span>
    <span id="kite-pill" class="pill pill-warn">Checking Kite...</span>
    <button class="secondary" onclick="runCycle()">Run Desk Cycle</button>
    <button onclick="runCull()">Cull &amp; Evolve (Top 3 → Next Gen)</button>
  </div>
</div>

<div class="grid-4">
  <div class="card">
    <div class="label">Total Earned (Paper P&amp;L)</div>
    <div class="val" id="total-earned">₹0.00</div>
    <div class="msg" id="total-earned-pct">0.00%</div>
  </div>
  <div class="card">
    <div class="label">Current Equity</div>
    <div class="val" id="equity">₹0.00</div>
    <div class="msg" id="starting-cap">Starting: ₹0.00</div>
  </div>
  <div class="card">
    <div class="label">Available Paper Cash</div>
    <div class="val" id="cash">₹0.00</div>
    <div class="msg" id="per-agent">Per Agent: ₹0.00</div>
  </div>
  <div class="card">
    <div class="label">Open Positions / Fills</div>
    <div class="val" id="pos-count">0 / 0</div>
    <div class="msg" id="ist-time">—</div>
  </div>
</div>

<div class="controls">
  <div class="card">
    <div class="label">1. Connect Zerodha Kite Connect (Paper Mode Only)</div>
    <div class="row">
      <input id="kite-key" placeholder="KITE_API_KEY" />
      <input id="kite-token" type="password" placeholder="KITE_ACCESS_TOKEN" />
      <button onclick="saveKite()">Connect</button>
    </div>
    <div class="msg" id="kite-msg">Saved to .env locally. Never places real orders.</div>
  </div>
  <div class="card">
    <div class="label">2. Set Paper Capital (e.g. ₹100, ₹200, ₹10000)</div>
    <div class="row">
      <input id="paper-cap" type="number" min="10" step="10" placeholder="200" />
      <button onclick="initPaper()">Set Paper Capital</button>
    </div>
    <div class="msg" id="cap-msg">Resets local paper ledger to your chosen INR amount.</div>
  </div>
</div>

<div class="section card">
  <h2>10-Agent Leaderboard (INR)</h2>
  <div style="overflow-x:auto;">
    <table>
      <thead>
        <tr><th>#</th><th>Agent</th><th>Strategy</th><th>Allocation</th><th>Current Value</th><th>Earned (₹)</th><th>Return</th><th>Strikes</th><th>Status</th></tr>
      </thead>
      <tbody id="agents-body"></tbody>
    </table>
  </div>
</div>

<div class="controls">
  <div class="card">
    <h2 style="font-size:15px; margin-bottom:10px;">Open Paper Positions</h2>
    <table>
      <thead><tr><th>Symbol</th><th>Qty</th><th>Avg Entry</th><th>LTP</th><th>Unrealized P&amp;L</th></tr></thead>
      <tbody id="positions-body"></tbody>
    </table>
  </div>
  <div class="card">
    <h2 style="font-size:15px; margin-bottom:10px;">Paper Order &amp; Fill History</h2>
    <table>
      <thead><tr><th>Order / Agent</th><th>Symbol</th><th>Side</th><th>Qty</th><th>Fill Price</th></tr></thead>
      <tbody id="orders-body"></tbody>
    </table>
  </div>
</div>

<div class="section card">
  <h2>Darwinian Evolution &amp; Culling Log</h2>
  <div id="evo-list" class="msg">No evolution cycles recorded yet.</div>
</div>

<div class="section card">
  <h2>Desk Message Board (Today)</h2>
  <div id="messages-list" class="msg">No messages yet today.</div>
</div>

<script>
const fmtINR = n => '₹' + Number(n || 0).toLocaleString('en-IN', {minimumFractionDigits: 2, maximumFractionDigits: 2});

async function refresh() {
  const res = await fetch('/api/state');
  const d = await res.json();

  document.getElementById('gen-pill').textContent = 'Generation ' + (d.generation || 1);
  const mp = document.getElementById('market-pill');
  mp.textContent = d.market_detail;
  mp.className = 'pill ' + (d.market_status === 'OPEN' ? 'pill-open' : 'pill-closed');

  const kp = document.getElementById('kite-pill');
  kp.textContent = d.kite.detail;
  kp.className = 'pill ' + (d.kite.connected ? 'pill-ok' : 'pill-warn');

  const a = d.account;
  const te = document.getElementById('total-earned');
  te.textContent = (a.total_earned >= 0 ? '+' : '') + fmtINR(a.total_earned);
  te.className = 'val ' + (a.total_earned >= 0 ? 'pos' : 'neg');
  document.getElementById('total-earned-pct').textContent = (a.total_earned_pct >= 0 ? '+' : '') + a.total_earned_pct.toFixed(3) + '%';
  document.getElementById('equity').textContent = fmtINR(a.equity);
  document.getElementById('starting-cap').textContent = 'Starting: ' + fmtINR(a.starting_capital);
  document.getElementById('cash').textContent = fmtINR(a.cash);
  document.getElementById('per-agent').textContent = 'Per Agent: ' + fmtINR(a.per_agent_allocation);
  document.getElementById('pos-count').textContent = `${d.positions.length} / ${d.fills.length}`;
  document.getElementById('ist-time').textContent = d.ist_time;

  document.getElementById('agents-body').innerHTML = d.agents.map((ag, i) => {
    const pnl = Number(ag.daily_pnl || 0);
    const pct = Number(ag.daily_pnl_pct || 0);
    const parentInfo = ag.parent ? ` • Clone of ${ag.parent}` : (ag.name.includes('Mutant') ? ' • Blank-Slate Mutant' : '');
    const paramStr = ag.params ? Object.entries(ag.params).map(([k,v]) => `${k}=${v}`).join(', ') : '';
    return `<tr>
      <td>${i+1}</td>
      <td><strong>${ag.name}</strong><br><span style="color:var(--muted);font-size:11px">${ag.id} • Gen ${ag.generation || 1}${parentInfo}</span></td>
      <td>${ag.strategy || ag.strategy_family || '-'}<br><span style="color:var(--muted);font-size:11px">${paramStr}</span></td>
      <td>${fmtINR(ag.allocation)}</td>
      <td>${fmtINR(ag.current_value)}</td>
      <td class="${pnl >= 0 ? 'pos' : 'neg'}">${pnl >= 0 ? '+' : ''}${fmtINR(pnl)}</td>
      <td class="${pct >= 0 ? 'pos' : 'neg'}">${pct >= 0 ? '+' : ''}${pct.toFixed(2)}%</td>
      <td>${ag.strikes || 0}/3</td>
      <td>${ag.status}</td>
    </tr>`;
  }).join('');

  document.getElementById('positions-body').innerHTML = d.positions.length
    ? d.positions.map(p => {
        const upl = Number(p.unrealized_pl || 0);
        return `<tr><td>${p.symbol}</td><td>${p.qty}</td><td>₹${p.avg_entry_price}</td><td>₹${p.current_price}</td><td class="${upl>=0?'pos':'neg'}">${fmtINR(upl)}</td></tr>`;
      }).join('')
    : '<tr><td colspan="5" style="color:var(--muted)">No open positions</td></tr>';

  document.getElementById('orders-body').innerHTML = d.orders.length
    ? d.orders.map(o => `<tr><td>${o.client_order_id || o.id}</td><td>${o.symbol}</td><td>${o.side.toUpperCase()}</td><td>${o.qty}</td><td>₹${o.filled_avg_price}</td></tr>`).join('')
    : '<tr><td colspan="5" style="color:var(--muted)">No paper orders yet</td></tr>';

  document.getElementById('evo-list').innerHTML = d.evolution_log && d.evolution_log.length
    ? d.evolution_log.map(e => `<div style="padding:6px 0;border-bottom:1px solid var(--border)"><strong>[Gen ${e.generation} • ${e.event}]</strong> (${e.timestamp}): ${e.detail}</div>`).join('')
    : 'No evolution cycles recorded yet.';

  document.getElementById('messages-list').innerHTML = d.messages.length
    ? d.messages.map(m => `<div style="padding:6px 0;border-bottom:1px solid var(--border)"><strong>[${m.type}] ${m.from} → ${m.to}</strong> (${m.timestamp}): ${m.message}</div>`).join('')
    : 'No messages yet today.';
}

async function saveKite() {
  const api_key = document.getElementById('kite-key').value.trim();
  const access_token = document.getElementById('kite-token').value.trim();
  const r = await fetch('/api/kite', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({api_key, access_token})});
  const res = await r.json();
  document.getElementById('kite-msg').textContent = res.detail || 'Updated';
  refresh();
}

async function initPaper() {
  const cap = Number(document.getElementById('paper-cap').value || 200);
  const r = await fetch('/api/init-paper', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({capital: cap})});
  const res = await r.json();
  document.getElementById('cap-msg').textContent = res.detail || 'Updated';
  refresh();
}

async function runCycle() {
  const r = await fetch('/api/run-cycle', {method:'POST'});
  const res = await r.json();
  alert(res.output);
  refresh();
}

async function runCull() {
  if (!confirm('Run Darwinian Culling now? Top 3 agents survive & clone; bottom 7 are culled.')) return;
  const r = await fetch('/api/cull', {method:'POST'});
  const res = await r.json();
  alert(res.detail);
  refresh();
}

setInterval(refresh, 5000);
refresh();
</script>
</body>
</html>
"""


class DashboardHandler(BaseHTTPRequestHandler):
    def _cors_headers(self):
        raw = os.environ.get("CORS_ORIGINS") or os.environ.get("CORS_ORIGIN") or "*"
        allowed = [o.strip() for o in raw.split(",") if o.strip()]
        req_origin = (self.headers.get("Origin") or "").strip()
        if "*" in allowed:
            allow_val = "*"
        elif req_origin and req_origin in allowed:
            allow_val = req_origin
            self.send_header("Vary", "Origin")
        elif allowed:
            allow_val = allowed[0]
            self.send_header("Vary", "Origin")
        else:
            allow_val = "*"
        self.send_header("Access-Control-Allow-Origin", allow_val)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors_headers()
        self.end_headers()

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            fe_index = ROOT_DIR / "frontend" / "index.html"
            content = fe_index.read_bytes() if fe_index.exists() else HTML_PAGE.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(content)
        elif self.path == "/config.js":
            fe_cfg = ROOT_DIR / "frontend" / "config.js"
            content = fe_cfg.read_bytes() if fe_cfg.exists() else b'window.API_BASE_URL = "";'
            self.send_response(200)
            self.send_header("Content-Type", "application/javascript; charset=utf-8")
            self.end_headers()
            self.wfile.write(content)
        elif self.path == "/ws":
            self._handle_ws()
        elif self.path == "/health":
            st, _ = market_status()
            self._json(200, {"status": "ok", "market_status": st, "ist_time": now_ist().isoformat(timespec="seconds")})
        elif self.path == "/api/state":
            self._json(200, build_state_payload())
        else:
            self.send_response(404)
            self.end_headers()

    def _handle_ws(self):
        ws_key = self.headers.get("Sec-WebSocket-Key")
        if not ws_key:
            self.send_response(400)
            self.end_headers()
            return
        accept = base64.b64encode(hashlib.sha1((ws_key.strip() + WS_GUID).encode("utf-8")).digest()).decode("utf-8")
        self.send_response(101, "Switching Protocols")
        self.send_header("Upgrade", "websocket")
        self.send_header("Connection", "Upgrade")
        self.send_header("Sec-WebSocket-Accept", accept)
        self.end_headers()

        def send_text(text: str):
            data = text.encode("utf-8")
            n = len(data)
            if n < 126:
                header = struct.pack("!BB", 0x81, n)
            elif n < 65536:
                header = struct.pack("!BBH", 0x81, 126, n)
            else:
                header = struct.pack("!BBQ", 0x81, 127, n)
            self.connection.sendall(header + data)

        try:
            while True:
                send_text(json.dumps(build_state_payload()))
                time.sleep(5)
        except Exception:
            pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length).decode("utf-8") if length else "{}"
        data = json.loads(body or "{}")

        if self.path == "/api/kite":
            key = (data.get("api_key") or "").strip()
            tok = (data.get("access_token") or "").strip()
            os.environ["KITE_API_KEY"] = key
            os.environ["KITE_ACCESS_TOKEN"] = tok
            lines = []
            if ENV_FILE.exists():
                lines = [
                    ln for ln in ENV_FILE.read_text(encoding="utf-8").splitlines()
                    if not ln.startswith("KITE_API_KEY=") and not ln.startswith("KITE_ACCESS_TOKEN=")
                ]
            lines.append(f"KITE_API_KEY={key}")
            lines.append(f"KITE_ACCESS_TOKEN={tok}")
            ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
            st = get_kite_profile_status()
            self._json(200, st)

        elif self.path == "/api/init-paper":
            cap = float(data.get("capital") or 200.0)
            broker = PaperBroker(STATE_DIR)
            for p in (broker.orders_file, broker.positions_file, broker.fills_file):
                if p.exists():
                    p.write_text("[]", encoding="utf-8")
            broker.init_account(starting_capital=cap, num_agents=10)
            init_indian_roster(starting_capital=cap)
            subprocess.run([sys.executable, str(ROOT_DIR / "heartbeat.py")], check=False)
            subprocess.run([sys.executable, str(ROOT_DIR / "hourly_dashboard.py")], check=False)
            self._json(200, {"detail": f"Initialized 10-agent Darwinian paper desk with ₹{cap:,.2f} (₹{cap/10:,.2f}/agent)."})

        elif self.path == "/api/cull":
            res = run_culling_cycle()
            self._json(200, {"detail": f"Darwinian culling complete -> Generation {res['fund']['generation']} (Equity: ₹{res['fund']['current_equity']:,.2f})."})

        elif self.path == "/api/run-cycle":
            proc = subprocess.run(
                [sys.executable, str(ROOT_DIR / "trade_runner.py")],
                capture_output=True, text=True, check=False
            )
            out = (proc.stdout or proc.stderr or "Done").strip()
            self._json(200, {"output": out})

        else:
            self.send_response(404)
            self.end_headers()

    def _json(self, code: int, payload: dict):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self._cors_headers()
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode("utf-8"))

    def log_message(self, format, *args):
        return


def main():
    if os.environ.get("START_RUNNER", "0") == "1" or "--with-runner" in sys.argv:
        import trade_runner
        sys.argv = [sys.argv[0], "--daemon"]
        threading.Thread(target=trade_runner.main, daemon=True).start()

    server = ThreadedHTTPServer(("0.0.0.0", PORT), DashboardHandler)
    print(f"Bushwood Stratton India Dashboard running at http://0.0.0.0:{PORT}")
    if os.environ.get("OPEN_BROWSER", "1") == "1":
        try:
            webbrowser.open(f"http://localhost:{PORT}")
        except Exception:
            pass
    server.serve_forever()


if __name__ == "__main__":
    main()
