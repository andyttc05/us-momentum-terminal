const BASE = "/api";
async function request(path, { method = "GET", body, timeout = 90_000 } = {}) {
  const controller = new AbortController();
  const timer = window.setTimeout(() => controller.abort(), timeout);
  try {
    const response = await fetch(`${BASE}${path}`, {
      method,
      headers: { Accept: "application/json", ...(body ? { "Content-Type": "application/json" } : {}) },
      body: body ? JSON.stringify(body) : undefined,
      signal: controller.signal,
    });
    if (!response.ok) {
      const payload = await response.json().catch(() => ({}));
      throw new Error(payload.detail || `Local data request failed (HTTP ${response.status}).`);
    }
    return await response.json();
  } finally {
    window.clearTimeout(timer);
  }
}
export const readMode = () => sessionStorage.getItem("market-mode") === "research" ? "research" : "live";
const query = (mode) => "?mode=" + mode;
export const status = () => request("/status");
export const refresh = () => request("/refresh", { method: "POST" });
export const snapshot = (mode) => request("/snapshot" + query(mode));
export const stock = (symbol, mode) => request(`/stock/${encodeURIComponent(symbol)}${query(mode)}`);
export const backtest = (config, mode) => request("/backtest" + query(mode), { method: "POST", body: config, timeout: 180_000 });
