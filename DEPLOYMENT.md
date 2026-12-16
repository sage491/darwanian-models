# Deployment Guide — Bushwood Stratton India (Darwinian AI Desk)

## Architecture
- **Backend (`dashboard_server.py`, `trade_runner.py`, `darwin_evolution.py`, `indian_market.py`)**:
  - Deployed via Docker on **Render** (`https://darwanian-models.onrender.com`), bound to `0.0.0.0:$PORT`.
  - Persistent disk mounted at `/app/state` (`STATE_DIR=/app/state`).
  - Exposes REST (`/health`, `/api/state`, `/api/init-paper`, `/api/cull`, `/api/kite`, `/api/run-cycle`) and WebSocket (`/ws` → `wss://darwanian-models.onrender.com/ws`).
- **Frontend (`frontend/`)**:
  - Vite app deployed on **Vercel** (`Root Directory: frontend`).
  - Centralized API + WSS client in `frontend/src/api.js` using `VITE_API_BASE_URL`.
  - Local dev falls back to `http://localhost:8050` (`ws://localhost:8050/ws`).

---

## 1. Render Backend Setup
1. Create a **Web Service** on Render using **Docker** (`Dockerfile`).
2. Mount a **Persistent Disk** at `/app/state`.
3. Set **Environment Variables** in Render:
   - `KITE_API_KEY` = *(your Zerodha Kite API key)*
   - `KITE_ACCESS_TOKEN` = *(your daily Kite access token)*
   - `PAPER_STARTING_CAPITAL` = `200`
   - `STATE_DIR` = `/app/state`
   - `TZ` = `Asia/Kolkata`
   - `START_RUNNER` = `1`
   - `OPEN_BROWSER` = `0`
   - `CORS_ORIGINS` = `https://your-frontend.vercel.app,http://localhost:5173` *(replace `your-frontend.vercel.app` with your real Vercel domain)*
4. Deploy and verify `https://darwanian-models.onrender.com/health` returns `200 OK`.

---

## 2. Vercel Frontend Setup
1. Import the GitHub repository on **Vercel**.
2. Set **Root Directory** to `frontend` (uses `frontend/vercel.json` and `npm run build`).
3. Add **Environment Variable** in Vercel:
   - `VITE_API_BASE_URL` = `https://darwanian-models.onrender.com`
4. Deploy!

---

## 3. Local Development
Terminal 1 (Backend):
```powershell
pip install -r requirements.txt
python dashboard_server.py --with-runner
```
Terminal 2 (Frontend):
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` (automatically connects to `http://localhost:8050` and `ws://localhost:8050/ws`).

---

## 4. Production Verification Commands
Run these against your live Render backend after deploying:
```bash
# 1. Health & State
curl -i https://darwanian-models.onrender.com/health
curl -i https://darwanian-models.onrender.com/api/state

# 2. CORS Preflight
curl -i -X OPTIONS https://darwanian-models.onrender.com/api/state \
  -H "Origin: https://your-frontend.vercel.app" \
  -H "Access-Control-Request-Method: GET"

# 3. Init Paper Capital & Darwinian Culling
curl -X POST https://darwanian-models.onrender.com/api/init-paper \
  -H "Content-Type: application/json" -d '{"capital": 200}'
curl -X POST https://darwanian-models.onrender.com/api/cull
```
