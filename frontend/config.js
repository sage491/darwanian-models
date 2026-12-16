// Point this to your deployed backend URL (e.g. "https://api.yourdomain.com")
// Leave as "http://localhost:8050" for local split frontend/backend development.
window.API_BASE_URL = window.API_BASE_URL || (
  window.location.port === "8050" ? "" : "http://localhost:8050"
);
