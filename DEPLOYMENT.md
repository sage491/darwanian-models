# Deployment Guide — Bushwood Stratton India (Darwinian AI Trading Desk)

This project is split into two independent parts:
- **Backend (`dashboard_server.py` + `trade_runner.py` + `darwin_evolution.py` + `indian_market.py`)**: Python REST API, Zerodha Kite Connect market feed adapter, local INR Paper Ledger, and Darwinian culling/evolution engine.
- **Frontend (`frontend/`)**: Static HTML/JS dashboard (`frontend/index.html`, `frontend/config.js`, `frontend/Dockerfile`) that connects to the backend API over HTTP/CORS.

> **Paper Trading & Real Data Guarantee**
> - All quotes come strictly from **Zerodha Kite Connect** (`KITE_API_KEY` + `KITE_ACCESS_TOKEN`).
> - No real orders are ever placed on Zerodha Kite.
> - Trades execute **only** during NSE/BSE hours (`09:15–15:30 IST`, Mon–Fri). Outside market hours, the system stays in standby with zero simulated ticks.

---

## 1. Prepare `.env`

A `.env` file is already created in the project root (and ignored by git). Open `.env` and fill in your Zerodha Kite credentials:

```env
KITE_API_KEY=your_kite_api_key
KITE_ACCESS_TOKEN=your_daily_access_token
PAPER_STARTING_CAPITAL=200
PORT=8050
TZ=Asia/Kolkata
OPEN_BROWSER=0
START_RUNNER=1
CORS_ORIGIN=*
```

> **Note:** Zerodha Kite Connect `KITE_ACCESS_TOKEN` expires daily at ~06:00 IST. Update it in `.env` or directly in the dashboard's **Connect Zerodha Kite Connect** box each trading morning.

---

## 2. Option A — Run Locally (Split Frontend + Backend)

### Start Backend (API + Autonomous Runner)
```powershell
pip install -r requirements.txt
python dashboard_server.py --with-runner
```
Backend runs on `http://localhost:8050` (`/health`, `/api/state`).

### Start Frontend (Separate Static Server)
In a second terminal:
```powershell
cd frontend
python -m http.server 3000
```
Open `http://localhost:3000` in your browser. (`frontend/config.js` automatically points to `http://localhost:8050`).

*(Alternatively, visiting `http://localhost:8050` directly also serves the dashboard.)*

---

## 3. Option B — Deploy with Docker Compose (Recommended for VPS / Server)

1. Fill in `.env` at the project root.
2. Build and start both containers:
   ```bash
   docker compose up -d --build
   ```
3. Access:
   - **Frontend UI**: `http://<server-ip>:3000`
   - **Backend API**: `http://<server-ip>:8050/api/state`
   - **Healthcheck**: `http://<server-ip>:8050/health`

State (`./state`) and backtest reports (`./runs`) are persisted on the host via Docker volumes.

---

## 4. Option C — Separate Cloud Deployment (Backend + Frontend)

### Deploy Backend (Render / Railway / Fly.io / EC2)
1. Deploy the root repository using `Dockerfile`.
2. Set environment variables from `.env.example`:
   - `KITE_API_KEY`, `KITE_ACCESS_TOKEN`
   - `PAPER_STARTING_CAPITAL=200` (or your chosen INR amount)
   - `START_RUNNER=1`, `OPEN_BROWSER=0`, `TZ=Asia/Kolkata`
   - `CORS_ORIGIN=https://your-frontend-domain.com` (or `*`)
3. Mount a persistent disk to `/app/state` so paper orders, fills, and generations persist across restarts.

### Deploy Frontend (Vercel / Netlify / Cloudflare Pages)
1. Point your static host to the `frontend/` directory (no build step required).
2. Update `frontend/config.js` to your deployed backend URL:
   ```js
   window.API_BASE_URL = "https://your-backend-domain.com";
   ```

---

## 5. Daily Operating Commands

- **Initialize / Reset 10-Agent Roster with Any Capital (e.g. ₹100, ₹200, ₹10,000)**:
  ```bash
  python darwin_evolution.py --init 200
  ```
- **Run One Trading Cycle Manually (during NSE hours 09:15–15:30 IST)**:
  ```bash
  python trade_runner.py
  ```
- **Trigger Darwinian Culling Manually (Keep Top 3, Cull 7, Spawn 6 Mutated Clones + 1 Mutant)**:
  ```bash
  python darwin_evolution.py
  ```
- **Backtest on Real Kite Historical Bars**:
  ```bash
  python options_backtest.py --symbol NSE:GOLDBEES --strategy micro_equity --cash 200 --days 180
  ```
