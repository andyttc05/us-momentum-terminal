import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import * as api from "./client.js";

const MarketContext = createContext(null);
export function MarketProvider({ children }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [refreshing, setRefreshing] = useState(true);
  const [strategyRebalanceFrequency, setStrategyRebalanceFrequency] = useState(null);
  const [statusOpen, setStatusOpen] = useState(false);
  const [feed, setFeed] = useState(null);
  const [dataMode, setDataMode] = useState(api.readMode);
  const requestId = useRef(0);

  const load = useCallback(async (manual = false) => {
    const id = ++requestId.current;
    const active = () => id === requestId.current;
    setRefreshing(true);
    try {
      let next = dataMode === "live" ? await (manual ? api.refresh() : api.status()) : null;
      if (!active()) return;
      setFeed(next);
      if (!manual && next?.state === "Updating") {
        const cached = await api.snapshot(dataMode);
        if (!active()) return;
        setData(cached);
      }
      while (active() && next?.state === "Updating") {
        await new Promise(resolve => setTimeout(resolve, 1800));
        if (!active()) return;
        next = await api.status();
        if (!active()) return;
        setFeed(next);
      }
      const snapshot = await api.snapshot(dataMode);
      if (!active()) return;
      setData(snapshot);
      setError(["Offline", "Refresh failed"].includes(next?.state)
        ? { message: next.stage + " Showing the last available dataset." } : null);
    } catch (failure) {
      if (active()) setError({ message: failure.message });
    } finally {
      if (active()) setRefreshing(false);
    }
  }, [dataMode]);

  const refresh = useCallback(() => load(true), [load]);
  const runBacktest = useCallback(config => api.backtest(config, dataMode), [dataMode]);
  const changeDataMode = (mode) => {
    if (mode === dataMode) return;
    requestId.current++;
    sessionStorage.setItem("market-mode", mode);
    setDataMode(mode);
    setData(null);
    setFeed(null);
    setStrategyRebalanceFrequency(null);
    setError(null);
    setRefreshing(true);
  };

  useEffect(() => {
    load();
    return () => { requestId.current++; };
  }, [load]);
  const status = data ? "ready" : error ? "error" : "loading";
  return <MarketContext.Provider value={{ data, error, status, refreshing, refresh,
    serverAccountView: true, meta: data?.meta, dataMode, changeDataMode, feed, runBacktest, statusOpen, setStatusOpen,
    strategyRebalanceFrequency, setStrategyRebalanceFrequency
  }}>{children}</MarketContext.Provider>;
}
export function useMarket() {
  return useContext(MarketContext);
}
export function useStockDetail(ticker) {
  const [state, setState] = useState({ status: "loading" });
  const { meta, dataMode } = useMarket();
  const [version, setVersion] = useState(0);
  useEffect(() => {
    let active = true;
    setState({ status: "loading" });
    if (ticker) api.stock(ticker, dataMode).then(data => {
      if (active) setState({ data, status: "ready" });
    }).catch(error => {
      if (active) setState({ error: error.message, status: "error" });
    });
    return () => { active = false; };
  }, [ticker, version, dataMode, meta?.generated_at]);
  return { ...state, reload: () => setVersion(v => v + 1) };
}
