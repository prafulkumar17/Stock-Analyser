import { useEffect, useState } from 'react';
import { ShieldAlert } from 'lucide-react';
import { api, apiErrorMessage } from '../apiClient';

const POLL_INTERVAL_MS = 30_000;

export default function ProposalsPanel() {
  const [rows, setRows] = useState([]);
  const [slots, setSlots] = useState(null);
  const [busy, setBusy] = useState(null);
  const [err, setErr] = useState('');
  const [loading, setLoading] = useState(true);

  const load = async () => {
    try {
      const [p, s] = await Promise.all([api.proposals(), api.proposalSlots()]);
      setRows(p);
      setSlots(s);
      setErr('');
    } catch (e) {
      setErr(apiErrorMessage(e));
    } finally {
      setLoading(false);
    }
  };

  // Initial fetch + 30s polling. `load()` sets state directly (loading spinner,
  // rows, slots) — that's the intended "fetch on mount" pattern, same as Portfolio.jsx.
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    load();
    const t = setInterval(load, POLL_INTERVAL_MS);
    return () => clearInterval(t);
  }, []);

  const act = async (id, kind) => {
    setBusy(id);
    try {
      if (kind === 'approve') await api.approveProposal(id);
      else await api.rejectProposal(id);
      await load();
    } catch (e) {
      setErr(apiErrorMessage(e));
    } finally {
      setBusy(null);
    }
  };

  const noSlots = Boolean(slots && slots.available <= 0);

  return (
    <div className="animate-fade-in">
      <section className="glass-card">
        <div className="card-header">
          <h3>
            Pending Trade Proposals
            {slots && (
              <span className="muted-count">
                {' '}
                · {slots.open}/{slots.max} open ({slots.available} free)
              </span>
            )}
          </h3>
        </div>

        {err && (
          <div className="error-message">
            <ShieldAlert color="var(--danger)" />
            <p>{err}</p>
          </div>
        )}

        {loading && !rows.length && !err && <p className="hint">Loading proposals…</p>}

        {!loading && rows.length === 0 && !err && <p className="hint">No pending proposals.</p>}

        {rows.length > 0 && (
          <ul className="news-list">
            {rows.map((p) => (
              <li key={p.proposal_id} className="news-item proposal-row">
                <div>
                  <strong>{p.instrument_summary || p.ticker}</strong>
                  <span className="news-meta">
                    {' '}
                    · {p.direction} · entry {p.proposed_entry_price} · SL {p.proposed_stop} · TGT{' '}
                    {p.proposed_target}
                  </span>
                </div>
                <div
                  className="proposal-actions"
                  style={{ display: 'flex', gap: '0.6rem', marginTop: '0.6rem' }}
                >
                  <button
                    type="button"
                    className="search-btn"
                    style={{ padding: '0.4rem 1.5rem' }}
                    disabled={busy === p.proposal_id || noSlots}
                    onClick={() => act(p.proposal_id, 'approve')}
                    title={noSlots ? 'No open trade slots available' : undefined}
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    className="search-btn"
                    style={{ padding: '0.4rem 1.5rem', background: 'var(--bg-secondary)' }}
                    disabled={busy === p.proposal_id}
                    onClick={() => act(p.proposal_id, 'reject')}
                  >
                    Reject
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
