import { ArrowClockwise } from "@phosphor-icons/react";
import { AppButton } from "./AppButton.jsx";
import { useMarket } from "../api/MarketProvider.jsx";
import { getFetchDisplayState, hasMarketData } from "../utils/dataStatus.js";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Always render "Nov 11, 2026", whatever form the page passes in. */
function formatDateLabel(iso) {
  if (!iso) return "—";
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso));
  if (!match) return String(iso);
  const [, year, month, day] = match;
  return `${MONTHS[Number(month) - 1]} ${Number(day)}, ${year}`;
}

export function UpdateBar({ ariaLabel = "Reload local snapshot", onRefresh, busy = false, className = "" }) {
  const { data, meta, status, error, refreshing, refresh, dataMode, feed, statusOpen, setStatusOpen } = useMarket();
  const hasData = hasMarketData(data);
  const fetching = refreshing || busy;
  const fetchState = getFetchDisplayState({ data, status, meta, error, refreshing: fetching });
  const shownDate = hasData ? meta?.as_of || "" : "";
  const live = dataMode === "live";
  const label = live ? (feed?.state === "Up to date" ? "Latest daily close" : feed?.state ?? "Loading…") : "Fixed research";
  const tooltip = [label, feed?.stage, "Open data status to change modes"].filter(Boolean).join(" · ");
  return (
    <div className={`update-bar update-bar--${fetchState} ${className}`.trim()} title={tooltip}>
      <button
        type="button"
        className="update-bar__summary"
        aria-haspopup="dialog"
        aria-expanded={statusOpen}
        aria-label="Open data and cache status"
        onClick={() => setStatusOpen(true)}
      >
        <span className="update-bar__dot" aria-hidden="true" />
        <span className="update-bar__label">{label}</span>
        <time className="update-bar__date" dateTime={shownDate}>{formatDateLabel(shownDate)}</time>
      </button>
      <span className="update-bar__divider" aria-hidden="true" />
      <AppButton
        variant="quiet"
        icon={ArrowClockwise}
        iconOnly
        ariaLabel={ariaLabel}
        title={ariaLabel}
        className="refresh-button"
        onClick={onRefresh ?? (() => refresh())}
        disabled={fetching}
      />
    </div>
  );
}
