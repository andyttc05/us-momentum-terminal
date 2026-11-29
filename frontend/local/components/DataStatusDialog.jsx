import { useEffect, useId, useRef } from "react";
import { ArrowClockwise, Database, X } from "@phosphor-icons/react";
import { useMarket } from "../api/MarketProvider.jsx";
import { AppButton } from "./AppButton.jsx";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function formatDate(value) {
  if (!value) return "—";
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(value));
  if (!match) return String(value);
  return `${MONTHS[Number(match[2]) - 1]} ${Number(match[3])}, ${match[1]}`;
}

function formatAge(value) {
  if (!value) return "unknown";
  const timestamp = new Date(value).getTime();
  if (!Number.isFinite(timestamp)) return "unknown";
  const minutes = Math.max(0, Math.round((Date.now() - timestamp) / 60_000));
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} hr ago`;
  return `${Math.round(hours / 24)} days ago`;
}

export function DataStatusDialog({ open, onClose }) {
  const dialogRef = useRef(null);
  const titleId = useId();
  const { data, meta, error, refreshing, refresh, dataMode, changeDataMode, feed } = useMarket();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return undefined;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
    return undefined;
  }, [open]);

  useEffect(() => {
    if (!open) return undefined;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => { document.body.style.overflow = previousOverflow; };
  }, [open]);

  const live = dataMode === "live";
  const modeCopy = live ? "Yahoo Finance daily data" : "Fixed research dataset";
  const stateCopy = live ? (feed?.stage || (feed?.last_success ? "Locally stored daily closing observations." : "Showing the fixed snapshot until the first successful refresh.")) : "Frozen observations used by the research notebook.";

  const actionLabel = refreshing ? "Loading…" : live ? "Refresh from Yahoo" : "Reload snapshot";

  return (
    <dialog
      ref={dialogRef}
      className="app-dialog data-status-dialog"
      aria-labelledby={titleId}
      onCancel={(event) => { event.preventDefault(); onClose(); }}
      onClose={onClose}
      onClick={(event) => { if (event.target === event.currentTarget) onClose(); }}
    >
      <section className="app-dialog__panel">
        <button type="button" className="app-dialog__close" aria-label="Close data status" onClick={onClose}>
          <X size={18} weight="bold" aria-hidden="true" />
        </button>
        <div className="data-status-dialog__content">
          <header className="app-dialog__header">
            <span className="app-dialog__icon"><Database size={22} weight="regular" aria-hidden="true" /></span>
            <div className="app-dialog__heading">
              <p className="app-dialog__eyebrow">Data &amp; cache</p>
              <h2 id={titleId} className="app-dialog__title">{modeCopy}</h2>
              <p className="app-dialog__description" tabIndex={0} aria-live="polite">{error?.message || stateCopy}</p>
            </div>
          </header>
          <dl className="app-dialog__rows app-dialog__rows--compact">
            <div><dt><label htmlFor={titleId + "-mode"}>Dataset</label></dt><dd>
              <select id={titleId + "-mode"} value={dataMode} onChange={event => changeDataMode(event.target.value)}>
                <option value="live">Live application</option><option value="research">Fixed research</option>
              </select></dd></div>
            <div><dt>Market data</dt><dd>{formatDate(meta?.as_of)}</dd></div>
            <div><dt>Updated</dt><dd>{formatAge(meta?.generated_at)}</dd></div>
            <div><dt>Provider</dt><dd>{meta?.data_provider ?? "Unavailable"}</dd></div>
            <div><dt>Stocks</dt><dd>{data?.stocks?.length ?? "—"}</dd></div>
            <div><dt>Backtests</dt><dd>{data ? Object.keys(data.backtest ?? {}).length : "—"}</dd></div>
            <div><dt>Eligible at snapshot</dt><dd>{data?.overview?.snapshot?.eligibleStocks ?? "—"}</dd></div>
            <div><dt>Last successful refresh</dt><dd>{live ? (feed?.last_success ? new Date(feed.last_success).toLocaleString() : "No live cache yet") : "—"}</dd></div>
          </dl>
        </div>

        <footer className="data-status-dialog__footer">
          <AppButton
            variant="primary"
            icon={ArrowClockwise}
            disabled={refreshing}
            onClick={refresh}
            aria-busy={refreshing}
          >
            {actionLabel}
          </AppButton>
        </footer>
      </section>
    </dialog>
  );
}
