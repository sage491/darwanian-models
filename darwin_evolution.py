#!/usr/bin/env python3
"""
Bushwood Stratton India — Darwinian Evolution & Culling Engine
==============================================================
Manages the 10-agent evolutionary lifecycle:
  - Initializes a clean 10-agent Indian market roster (Generation 1)
    with distinct strategy families and tunable parameters.
  - At End-of-Day (15:30 IST) or manual trigger:
      * Ranks all 10 agents by P&L %
      * Top 3 SURVIVE (chair retained, generation + 1)
      * Bottom 7 are CULLED (terminated, logged to evolution_log.json)
      * Spawns 6 CLONES (2 per survivor, mutating strategy parameters)
        + 1 BLANK-SLATE MUTANT (new strategy family + fresh parameters)
      * Reallocates current fund equity evenly across the 10 chairs
        (works for any capital size: ₹100, ₹200, ₹10,000, ₹10,00,000).
"""

import json
import random
from pathlib import Path
from typing import Dict, List

from indian_market import PaperBroker, now_ist

ROOT_DIR = Path(__file__).resolve().parent
STATE_DIR = ROOT_DIR / "state"
DASHBOARD = STATE_DIR / "dashboard.json"
EVOLUTION_LOG = STATE_DIR / "evolution_log.json"

STRATEGY_FAMILIES = [
    "momentum_breakout",
    "mean_reversion",
    "sma_crossover",
    "vwap_reclaim",
    "rsi_pullback",
]

SEED_ROSTER = [
    ("Arjun Mehta", "momentum_breakout", {"entry_pct": 0.4, "tp_pct": 1.8, "sl_pct": 0.9}),
    ("Kavita Sharma", "mean_reversion", {"entry_pct": -0.6, "tp_pct": 1.5, "sl_pct": 0.8}),
    ("Vikram Singhania", "sma_crossover", {"fast": 5, "slow": 15, "tp_pct": 2.0, "sl_pct": 1.0}),
    ("Rohan Deshmukh", "vwap_reclaim", {"entry_pct": 0.2, "tp_pct": 1.4, "sl_pct": 0.7}),
    ("Pooja Hegde", "rsi_pullback", {"rsi_low": 35, "tp_pct": 1.6, "sl_pct": 0.8}),
    ("Sameer Joshi", "mean_reversion", {"entry_pct": -0.9, "tp_pct": 2.0, "sl_pct": 1.0}),
    ("Ananya Roy", "momentum_breakout", {"entry_pct": 0.7, "tp_pct": 2.2, "sl_pct": 1.1}),
    ("Harsh Vardhan", "sma_crossover", {"fast": 3, "slow": 10, "tp_pct": 1.5, "sl_pct": 0.8}),
    ("Deepak Nair", "vwap_reclaim", {"entry_pct": 0.35, "tp_pct": 1.7, "sl_pct": 0.85}),
    ("Kabir Sen", "rsi_pullback", {"rsi_low": 30, "tp_pct": 2.1, "sl_pct": 1.0}),
]

MUTANT_NAMES = [
    "Aarav Patel", "Neha Kulkarni", "Siddharth Rao", "Meera Iyer",
    "Karan Malhotra", "Divya Menon", "Aditya Verma", "Tara Deshpande",
]


def _atomic_write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(path)


def _mutate_params(params: Dict) -> Dict:
    out = dict(params)
    for k, v in out.items():
        if isinstance(v, float):
            factor = random.uniform(0.85, 1.15)
            out[k] = round(v * factor, 2)
        elif isinstance(v, int):
            delta = random.choice([-1, 0, 1])
            out[k] = max(2, v + delta)
    if "fast" in out and "slow" in out and out["fast"] >= out["slow"]:
        out["slow"] = out["fast"] + 3
    return out


def _random_params(strategy: str) -> Dict:
    if strategy == "momentum_breakout":
        return {"entry_pct": round(random.uniform(0.2, 0.9), 2), "tp_pct": round(random.uniform(1.2, 2.5), 2), "sl_pct": round(random.uniform(0.6, 1.2), 2)}
    if strategy == "mean_reversion":
        return {"entry_pct": round(-random.uniform(0.4, 1.2), 2), "tp_pct": round(random.uniform(1.2, 2.2), 2), "sl_pct": round(random.uniform(0.6, 1.1), 2)}
    if strategy == "sma_crossover":
        fast = random.randint(3, 8)
        return {"fast": fast, "slow": fast + random.randint(4, 12), "tp_pct": round(random.uniform(1.4, 2.4), 2), "sl_pct": round(random.uniform(0.7, 1.2), 2)}
    if strategy == "vwap_reclaim":
        return {"entry_pct": round(random.uniform(0.15, 0.5), 2), "tp_pct": round(random.uniform(1.2, 2.0), 2), "sl_pct": round(random.uniform(0.6, 1.0), 2)}
    return {"rsi_low": random.randint(25, 40), "tp_pct": round(random.uniform(1.4, 2.3), 2), "sl_pct": round(random.uniform(0.7, 1.1), 2)}


def init_indian_roster(starting_capital: float = 200.0) -> dict:
    """Initialize a clean 10-agent Darwinian Indian trading system (zero hackathon data)."""
    per_agent = round(starting_capital / 10.0, 2)
    agents = []
    for i, (name, strat, params) in enumerate(SEED_ROSTER, start=1):
        agents.append({
            "id": f"agent-{i:02d}",
            "name": name,
            "lineage": name.split()[-1],
            "parent": None,
            "generation": 1,
            "strategy_family": strat,
            "params": params,
            "allocation": per_agent,
            "current_value": per_agent,
            "daily_pnl": 0.0,
            "daily_pnl_pct": 0.0,
            "strikes": 0,
            "status": "active",
        })

    dash = {
        "fund": {
            "name": "Bushwood Stratton India — Darwinian AI Desk",
            "tagline": "10 Autonomous AI Traders • Daily Natural Selection (Top 3 Survive, Bottom 7 Culled)",
            "currency": "INR",
            "starting_capital": round(starting_capital, 2),
            "current_equity": round(starting_capital, 2),
            "total_pnl": 0.0,
            "total_pnl_pct": 0.0,
            "day_pnl": 0.0,
            "generation": 1,
            "status": "ACTIVE — NSE/BSE Paper Mode",
            "account_id": "KITE-PAPER-IN",
            "last_updated": now_ist().isoformat(timespec="seconds"),
        },
        "agents": agents,
        "daily_history": [],
        "risk": {},
    }
    _atomic_write(DASHBOARD, dash)
    _atomic_write(EVOLUTION_LOG, [{
        "timestamp": now_ist().isoformat(timespec="seconds"),
        "generation": 1,
        "event": "SYSTEM_INITIALIZED",
        "detail": f"Initialized 10 Generation-1 AI traders with ₹{starting_capital:,.2f} (₹{per_agent:,.2f}/agent).",
    }])
    return dash


def run_culling_cycle() -> dict:
    """
    Execute one Darwinian selection cycle:
      - Top 3 agents survive
      - Bottom 7 agents are culled
      - 6 mutated clones (2 per survivor) + 1 fresh mutant fill the 10 chairs
    """
    if not DASHBOARD.exists():
        return init_indian_roster(200.0)

    dash = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    broker = PaperBroker(STATE_DIR)
    acct = broker.get_account()
    positions = broker.get_positions()
    cash = float(acct.get("cash", 0))
    mv = sum(float(p.get("market_value", 0) or 0) for p in positions)
    total_equity = round(cash + mv, 2)

    active = [a for a in dash.get("agents", []) if a.get("status") == "active"]
    if len(active) < 3:
        return dash

    ranked = sorted(active, key=lambda a: (float(a.get("daily_pnl_pct", 0) or 0), float(a.get("daily_pnl", 0) or 0)), reverse=True)
    survivors = ranked[:3]
    culled = ranked[3:]

    next_gen = int(dash["fund"].get("generation", 1)) + 1
    per_agent = round(total_equity / 10.0, 2)
    ts = now_ist().isoformat(timespec="seconds")

    new_roster: List[Dict] = []
    chair_idx = 1

    # 1. Keep Top 3 Survivors
    for s in survivors:
        new_roster.append({
            "id": f"agent-{chair_idx:02d}",
            "name": s["name"],
            "lineage": s.get("lineage", s["name"].split()[-1]),
            "parent": s.get("parent"),
            "generation": next_gen,
            "strategy_family": s["strategy_family"],
            "params": s.get("params", {}),
            "allocation": per_agent,
            "current_value": per_agent,
            "daily_pnl": 0.0,
            "daily_pnl_pct": 0.0,
            "strikes": 0,
            "status": "active",
        })
        chair_idx += 1

    # 2. Spawn 6 Mutated Clones (2 per survivor)
    clone_tags = ["Alpha", "Beta", "Prime", "Quant", "Sigma", "Delta"]
    tag_i = 0
    for s in survivors:
        surname = s.get("lineage", s["name"].split()[-1])
        for _ in range(2):
            new_roster.append({
                "id": f"agent-{chair_idx:02d}",
                "name": f"{clone_tags[tag_i % len(clone_tags)]} {surname}",
                "lineage": surname,
                "parent": s["name"],
                "generation": next_gen,
                "strategy_family": s["strategy_family"],
                "params": _mutate_params(s.get("params", {})),
                "allocation": per_agent,
                "current_value": per_agent,
                "daily_pnl": 0.0,
                "daily_pnl_pct": 0.0,
                "strikes": 0,
                "status": "active",
            })
            chair_idx += 1
            tag_i += 1

    # 3. Spawn 1 Blank-Slate Mutant
    mutant_name = random.choice(MUTANT_NAMES)
    mutant_strat = random.choice(STRATEGY_FAMILIES)
    new_roster.append({
        "id": f"agent-{chair_idx:02d}",
        "name": f"{mutant_name} (Mutant)",
        "lineage": mutant_name.split()[-1],
        "parent": None,
        "generation": next_gen,
        "strategy_family": mutant_strat,
        "params": _random_params(mutant_strat),
        "allocation": per_agent,
        "current_value": per_agent,
        "daily_pnl": 0.0,
        "daily_pnl_pct": 0.0,
        "strikes": 0,
        "status": "active",
    })

    dash["fund"]["generation"] = next_gen
    dash["fund"]["current_equity"] = total_equity
    dash["fund"]["last_updated"] = ts
    dash["agents"] = new_roster
    dash.setdefault("daily_history", []).append({
        "generation": next_gen - 1,
        "timestamp": ts,
        "equity": total_equity,
        "survivors": [f"{s['name']} ({s.get('daily_pnl_pct', 0):+.2f}%)" for s in survivors],
        "culled": [f"{c['name']} ({c.get('daily_pnl_pct', 0):+.2f}%)" for c in culled],
    })
    _atomic_write(DASHBOARD, dash)

    evo_log = json.loads(EVOLUTION_LOG.read_text(encoding="utf-8")) if EVOLUTION_LOG.exists() else []
    evo_log.insert(0, {
        "timestamp": ts,
        "generation": next_gen,
        "event": "DARWINIAN_CULLING",
        "detail": (
            f"Gen {next_gen - 1} -> Gen {next_gen} | Equity: ₹{total_equity:,.2f} (₹{per_agent:,.2f}/chair) | "
            f"Kept Top 3: {', '.join(s['name'] for s in survivors)} | "
            f"Culled 7: {', '.join(c['name'] for c in culled)}"
        ),
    })
    _atomic_write(EVOLUTION_LOG, evo_log[:100])
    return dash


if __name__ == "__main__":
    import sys
    if "--init" in sys.argv:
        cap = float(sys.argv[sys.argv.index("--init") + 1]) if len(sys.argv) > sys.argv.index("--init") + 1 else 200.0
        init_indian_roster(cap)
        print(f"Initialized 10-agent Darwinian Indian roster with ₹{cap:,.2f}.")
    else:
        res = run_culling_cycle()
        print(f"Darwinian culling complete -> Generation {res['fund']['generation']} (Equity: ₹{res['fund']['current_equity']:,.2f})")
