import { api, connectStateSocket, getApiBaseUrl } from "./api.js";

const fmtINR = (n) =>
  "₹" + Number(n || 0).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function showError(message) {
  const banner = document.getElementById("error-banner");
  const text = document.getElementById("error-text");
  if (!banner || !text) return;
  text.textContent = message;
  banner.style.display = "flex";
}

function clearError() {
  const banner = document.getElementById("error-banner");
  if (banner) banner.style.display = "none";
}

function renderState(d) {
  clearError();

  document.getElementById("gen-pill").textContent = "Generation " + (d.generation || 1);
  const mp = document.getElementById("market-pill");
  mp.textContent = d.market_detail;
  mp.className = "pill " + (d.market_status === "OPEN" ? "pill-open" : "pill-closed");

  const kp = document.getElementById("kite-pill");
  kp.textContent = d.kite.detail;
  kp.className = "pill " + (d.kite.connected ? "pill-ok" : "pill-warn");

  const a = d.account;
  const te = document.getElementById("total-earned");
  te.textContent = (a.total_earned >= 0 ? "+" : "") + fmtINR(a.total_earned);
  te.className = "val " + (a.total_earned >= 0 ? "pos" : "neg");
  document.getElementById("total-earned-pct").textContent =
    (a.total_earned_pct >= 0 ? "+" : "") + a.total_earned_pct.toFixed(3) + "%";
  document.getElementById("equity").textContent = fmtINR(a.equity);
  document.getElementById("starting-cap").textContent = "Starting: " + fmtINR(a.starting_capital);
  document.getElementById("cash").textContent = fmtINR(a.cash);
  document.getElementById("per-agent").textContent = "Per Agent: " + fmtINR(a.per_agent_allocation);
  document.getElementById("pos-count").textContent = `${d.positions.length} / ${d.fills.length}`;
  document.getElementById("ist-time").textContent = d.ist_time;

  document.getElementById("agents-body").innerHTML = d.agents
    .map((ag, i) => {
      const pnl = Number(ag.daily_pnl || 0);
      const pct = Number(ag.daily_pnl_pct || 0);
      const parentInfo = ag.parent
        ? ` • Clone of ${ag.parent}`
        : ag.name.includes("Mutant")
        ? " • Blank-Slate Mutant"
        : "";
      const paramStr = ag.params
        ? Object.entries(ag.params)
            .map(([k, v]) => `${k}=${v}`)
            .join(", ")
        : "";
      return `<tr>
        <td>${i + 1}</td>
        <td><strong>${ag.name}</strong><br><span style="color:var(--muted);font-size:11px">${ag.id} • Gen ${
        ag.generation || 1
      }${parentInfo}</span></td>
        <td>${ag.strategy || ag.strategy_family || "-"}<br><span style="color:var(--muted);font-size:11px">${paramStr}</span></td>
        <td>${fmtINR(ag.allocation)}</td>
        <td>${fmtINR(ag.current_value)}</td>
        <td class="${pnl >= 0 ? "pos" : "neg"}">${pnl >= 0 ? "+" : ""}${fmtINR(pnl)}</td>
        <td class="${pct >= 0 ? "pos" : "neg"}">${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%</td>
        <td>${ag.strikes || 0}/3</td>
        <td>${ag.status}</td>
      </tr>`;
    })
    .join("");

  document.getElementById("positions-body").innerHTML = d.positions.length
    ? d.positions
        .map((p) => {
          const upl = Number(p.unrealized_pl || 0);
          return `<tr><td>${p.symbol}</td><td>${p.qty}</td><td>₹${p.avg_entry_price}</td><td>₹${
            p.current_price
          }</td><td class="${upl >= 0 ? "pos" : "neg"}">${fmtINR(upl)}</td></tr>`;
        })
        .join("")
    : '<tr><td colspan="5" style="color:var(--muted)">No open positions</td></tr>';

  document.getElementById("orders-body").innerHTML = d.orders.length
    ? d.orders
        .map(
          (o) =>
            `<tr><td>${o.client_order_id || o.id}</td><td>${o.symbol}</td><td>${o.side.toUpperCase()}</td><td>${
              o.qty
            }</td><td>₹${o.filled_avg_price}</td></tr>`
        )
        .join("")
    : '<tr><td colspan="5" style="color:var(--muted)">No paper orders yet</td></tr>';

  document.getElementById("evo-list").innerHTML =
    d.evolution_log && d.evolution_log.length
      ? d.evolution_log
          .map(
            (e) =>
              `<div style="padding:6px 0;border-bottom:1px solid var(--border)"><strong>[Gen ${e.generation} • ${e.event}]</strong> (${e.timestamp}): ${e.detail}</div>`
          )
          .join("")
      : "No evolution cycles recorded yet.";

  document.getElementById("messages-list").innerHTML = d.messages.length
    ? d.messages
        .map(
          (m) =>
            `<div style="padding:6px 0;border-bottom:1px solid var(--border)"><strong>[${m.type}] ${m.from} → ${m.to}</strong> (${m.timestamp}): ${m.message}</div>`
        )
        .join("")
    : "No messages yet today.";
}

async function refresh() {
  try {
    const state = await api.getState();
    renderState(state);
  } catch (err) {
    showError(err.message);
  }
}

async function saveKite() {
  const api_key = document.getElementById("kite-key").value.trim();
  const access_token = document.getElementById("kite-token").value.trim();
  try {
    const res = await api.connectKite(api_key, access_token);
    document.getElementById("kite-msg").textContent = res.detail || "Updated";
    await refresh();
  } catch (err) {
    showError(err.message);
  }
}

async function initPaper() {
  const cap = Number(document.getElementById("paper-cap").value || 200);
  try {
    const res = await api.initPaper(cap);
    document.getElementById("cap-msg").textContent = res.detail || "Updated";
    await refresh();
  } catch (err) {
    showError(err.message);
  }
}

async function runCycle() {
  try {
    const res = await api.runCycle();
    alert(res.output);
    await refresh();
  } catch (err) {
    showError(err.message);
  }
}

async function runCull() {
  if (!confirm("Run Darwinian Culling now? Top 3 agents survive & clone; bottom 7 are culled.")) return;
  try {
    const res = await api.runCull();
    alert(res.detail);
    await refresh();
  } catch (err) {
    showError(err.message);
  }
}

document.getElementById("btn-retry")?.addEventListener("click", refresh);
document.getElementById("btn-save-kite")?.addEventListener("click", saveKite);
document.getElementById("btn-init-paper")?.addEventListener("click", initPaper);
document.getElementById("btn-run-cycle")?.addEventListener("click", runCycle);
document.getElementById("btn-run-cull")?.addEventListener("click", runCull);

try {
  const baseEl = document.getElementById("backend-url-label");
  if (baseEl) baseEl.textContent = getApiBaseUrl();
} catch (err) {
  showError(err.message);
}

connectStateSocket(
  (payload) => renderState(payload),
  (wsStatus) => {
    const el = document.getElementById("ws-pill");
    if (!el) return;
    el.textContent = wsStatus.connected ? "WSS Live" : "Polling";
    el.className = "pill " + (wsStatus.connected ? "pill-ok" : "pill-warn");
  }
);

setInterval(refresh, 10000);
refresh();
