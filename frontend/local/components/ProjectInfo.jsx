import { useEffect, useRef, useState } from "react";
import {
  Info,
  X,
} from "@phosphor-icons/react";



export function ProjectInfo() {
  const [open, setOpen] = useState(false);
  const dialogRef = useRef(null);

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

  function close() {
    setOpen(false);
  }

  return (
    <>
      <button
        type="button"
        className="sidebar-nav__item sidebar-nav__item--secondary"
        aria-label="About this project"
        aria-haspopup="dialog"
        aria-expanded={open}
        onClick={() => setOpen(true)}
      >
        <span className="sidebar-nav__icon"><Info size={22} weight="regular" aria-hidden="true" /></span>
        <span className="sidebar-nav__label">About</span>
      </button>

      <dialog
        ref={dialogRef}
        className="app-dialog"
        aria-labelledby="project-info-title"
        onCancel={(event) => { event.preventDefault(); close(); }}
        onClose={() => setOpen(false)}
        onClick={(event) => { if (event.target === event.currentTarget) close(); }}
      >
        <section className="app-dialog__panel">
          <button type="button" className="app-dialog__close" aria-label="Close project information" onClick={close}>
            <X size={18} weight="bold" aria-hidden="true" />
          </button>

          <header className="app-dialog__header">
            <span className="app-dialog__icon"><Info size={22} weight="regular" aria-hidden="true" /></span>
            <div className="app-dialog__heading">
              <p className="app-dialog__eyebrow">About the project</p>
              <h2 id="project-info-title" className="app-dialog__title">US Momentum Terminal</h2>
              <p className="app-dialog__description">
                A research terminal for risk-adjusted US equity momentum.
              </p>
            </div>
          </header>

          <dl className="app-dialog__rows">
            <div>
              <dt>Data</dt>
              <dd>Validated Yahoo Finance observations stored locally.</dd>
            </div>
            <div>
              <dt>Method</dt>
              <dd>12–1 momentum, volatility-adjusted scoring, constrained portfolios.</dd>
            </div>
            <div>
              <dt>Backtesting</dt>
              <dd>Monthly to annual signals, next-session execution, transaction costs.</dd>
            </div>
            <div>
              <dt>Limitations</dt>
              <dd>Curated 200-stock universe, current fundamentals, end-of-day snapshots.</dd>
            </div>
          </dl>

          <p className="project-info__notice">Classroom research using daily Yahoo Finance observations.</p>
        </section>
      </dialog>
    </>
  );
}
