import { useCallback, useEffect, useRef, useState } from 'react';
import { api, apiErrorMessage } from '../../apiClient';
import SummaryCards from './SummaryCards';
import HoldingsTable from './HoldingsTable';
import ClosedTradesTable from './ClosedTradesTable';
import PerformanceChart from './PerformanceChart';
import { timeOnly } from './format';
import './portfolio.css';

const POLL_INTERVAL_MS = 30_000;

export default function Portfolio() {
  const [tab, setTab] = useState('holdings'); // holdings | trades | performance

  const [holdings, setHoldings] = useState(null);
  const [holdingsErr, setHoldingsErr] = useState(null);
  const [holdingsLoading, setHoldingsLoading] = useState(false);
  const [lastUpdated, setLastUpdated] = useState(null);

  const [trades, setTrades] = useState(null);
  const [tradesErr, setTradesErr] = useState(null);
  const [tradesLoading, setTradesLoading] = useState(false);

  const [equityCurve, setEquityCurve] = useState(null);
  const [equityErr, setEquityErr] = useState(null);
  const [equityLoading, setEquityLoading] = useState(false);

  // Race guard: only commit the most recent in-flight response
  const reqIdRef = useRef(0);

  const fetchHoldings = useCallback(async () => {
    const myId = ++reqIdRef.current;
    setHoldingsLoading(true);
    try {
      const data = await api.portfolioHoldings();
      if (myId !== reqIdRef.current) return;
      setHoldings(data);
      setHoldingsErr(null);
      setLastUpdated(new Date());
    } catch (err) {
      if (myId !== reqIdRef.current) return;
      setHoldingsErr(apiErrorMessage(err));
      // Keep last-good `holdings` intact — don't wipe on transient failure
    } finally {
      if (myId === reqIdRef.current) setHoldingsLoading(false);
    }
  }, []);

  const fetchTrades = useCallback(async () => {
    setTradesLoading(true);
    try {
      const data = await api.portfolioTrades();
      setTrades(data);
      setTradesErr(null);
    } catch (err) {
      setTradesErr(apiErrorMessage(err));
    } finally {
      setTradesLoading(false);
    }
  }, []);

  const fetchEquity = useCallback(async () => {
    setEquityLoading(true);
    try {
      const data = await api.portfolioEquityCurve(14);
      setEquityCurve(data);
      setEquityErr(null);
    } catch (err) {
      setEquityErr(apiErrorMessage(err));
    } finally {
      setEquityLoading(false);
    }
  }, []);

  // Initial holdings load + 30s polling, paused when the tab is hidden.
  // The setState calls inside fetchHoldings are intentional — that's how
  // we drive the loading spinner; the eslint hint is too strict for the
  // standard "fetch on mount" pattern.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    fetchHoldings();

    let intervalId = null;
    const start = () => {
      if (intervalId) return;
      intervalId = setInterval(fetchHoldings, POLL_INTERVAL_MS);
    };
    const stop = () => {
      if (!intervalId) return;
      clearInterval(intervalId);
      intervalId = null;
    };
    const onVis = () => {
      if (document.visibilityState === 'hidden') stop();
      else { fetchHoldings(); start(); }
    };

    start();
    document.addEventListener('visibilitychange', onVis);
    return () => {
      stop();
      document.removeEventListener('visibilitychange', onVis);
    };
  }, [fetchHoldings]);

  // Lazy-load trades / equity-curve when their tabs are first opened
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    if (tab === 'trades' && trades == null && !tradesLoading) fetchTrades();
    if (tab === 'performance' && equityCurve == null && !equityLoading) fetchEquity();
  }, [tab, trades, equityCurve, tradesLoading, equityLoading, fetchTrades, fetchEquity]);
  /* eslint-enable react-hooks/set-state-in-effect */

  const manualRefresh = () => {
    if (tab === 'holdings') fetchHoldings();
    else if (tab === 'trades') fetchTrades();
    else if (tab === 'performance') fetchEquity();
  };

  const renderToolbar = () => (
    <div className="pf-toolbar">
      <div /> {/* left slot reserved for tab-specific filters (HoldingsTable renders its own pills) */}
      <div className="pf-updated">
        <span className="pf-live-dot" />
        {lastUpdated
          ? <>Updated {timeOnly(lastUpdated)} · auto-refresh 30s</>
          : <>Connecting…</>}
        <button
          type="button"
          className="pf-refresh"
          onClick={manualRefresh}
          disabled={holdingsLoading || tradesLoading || equityLoading}
        >
          {holdingsLoading || tradesLoading || equityLoading
            ? <span className="pf-spinner" />
            : '↻ Refresh'}
        </button>
      </div>
    </div>
  );

  const renderHoldings = () => {
    if (holdingsErr && !holdings) {
      return <div className="pf-banner error">{holdingsErr}</div>;
    }
    if (!holdings) {
      return <div className="pf-empty">Loading portfolio…</div>;
    }
    return (
      <>
        {holdingsErr && (
          <div className="pf-banner">
            Retrying after error: {holdingsErr}. Showing last-good snapshot.
          </div>
        )}
        <SummaryCards summary={holdings.summary} />
        {renderToolbar()}
        <HoldingsTable holdings={holdings.holdings} />
      </>
    );
  };

  const renderTrades = () => {
    if (tradesErr && !trades) {
      return <div className="pf-banner error">{tradesErr}</div>;
    }
    if (!trades) {
      return <div className="pf-empty">Loading closed trades…</div>;
    }
    return (
      <>
        {renderToolbar()}
        {tradesErr && (
          <div className="pf-banner">Retrying after error: {tradesErr}.</div>
        )}
        <ClosedTradesTable payload={trades} />
      </>
    );
  };

  const renderPerformance = () => {
    if (equityErr && !equityCurve) {
      return <div className="pf-banner error">{equityErr}</div>;
    }
    if (!equityCurve) {
      return <div className="pf-empty">Loading performance…</div>;
    }
    return (
      <>
        {renderToolbar()}
        {equityErr && (
          <div className="pf-banner">Retrying after error: {equityErr}.</div>
        )}
        <PerformanceChart payload={equityCurve} />
      </>
    );
  };

  return (
    <div className="animate-fade-in">
      <div className="pf-tabs">
        <button
          type="button"
          className={`pf-tab ${tab === 'holdings' ? 'active' : ''}`}
          onClick={() => setTab('holdings')}
        >
          Holdings
        </button>
        <button
          type="button"
          className={`pf-tab ${tab === 'trades' ? 'active' : ''}`}
          onClick={() => setTab('trades')}
        >
          Trade history
        </button>
        <button
          type="button"
          className={`pf-tab ${tab === 'performance' ? 'active' : ''}`}
          onClick={() => setTab('performance')}
        >
          Performance
        </button>
      </div>

      {tab === 'holdings' && renderHoldings()}
      {tab === 'trades' && renderTrades()}
      {tab === 'performance' && renderPerformance()}
    </div>
  );
}
