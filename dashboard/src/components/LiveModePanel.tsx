import { useState, useEffect, useCallback } from 'react';
import {
  Wifi, WifiOff, RefreshCw, Clock, TrendingUp,
  AlertTriangle, ExternalLink, Radio,
} from 'lucide-react';
import { fetchLiveData } from '../services/api';
import type { LiveResult } from '../services/api';
import {
  AreaChart, Area, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, ReferenceLine,
} from 'recharts';

interface LiveModePanelProps {
  corridor: string;
  result: LiveResult | null;
  setResult: (res: LiveResult | null) => void;
  loading: boolean;
  setLoading: (l: boolean) => void;
  errorMsg: string | null;
  setErrorMsg: (e: string | null) => void;
}

function formatTimestamp(iso: string): string {
  try {
    const d = new Date(iso);
    return d.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', hour12: false });
  } catch {
    return iso;
  }
}

function getRiskStyle(tier?: string): { color: string; bg: string; border: string } {
  if (tier === 'high')     return { color: 'var(--critical)', bg: 'var(--critical-bg)',  border: 'var(--critical-border)' };
  if (tier === 'moderate') return { color: 'var(--warning)',  bg: 'var(--warning-bg)',   border: 'var(--warning-border)'  };
  return                          { color: 'var(--stable)',   bg: 'var(--stable-bg)',    border: 'var(--stable-border)'   };
}

const FreshnessTag: React.FC<{ freshness: 'live' | 'cached'; asOf: string; error: string | null }> = ({
  freshness, asOf, error,
}) => {
  const isCached = freshness === 'cached';
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 4, alignItems: 'flex-end' }}>
      <span className="freshness-tag" style={
        isCached
          ? { background: 'var(--warning-bg)', border: '1px solid var(--warning-border)', color: 'var(--warning)' }
          : { background: 'var(--stable-bg)',  border: '1px solid var(--stable-border)',  color: 'var(--stable)' }
      }>
        {isCached ? <WifiOff size={10} /> : <Wifi size={10} />}
        {isCached ? 'Cached' : 'Live'}
      </span>
      <span style={{ fontSize: 9, color: 'var(--text-muted)', display: 'flex', alignItems: 'center', gap: 4, fontFamily: 'var(--font-mono)' }}>
        <Clock size={9} />
        {formatTimestamp(asOf)}
      </span>
      {error && (
        <span style={{ fontSize: 9, color: 'var(--warning)', display: 'flex', alignItems: 'center', gap: 4 }}>
          <AlertTriangle size={9} />
          {error}
        </span>
      )}
    </div>
  );
};

export function LiveModePanel({
  corridor, result, setResult, loading, setLoading, errorMsg, setErrorMsg,
}: LiveModePanelProps) {
  const [lastFetchedCorridor, setLastFetchedCorridor] = useState<string | null>(null);

  const triggerFetch = useCallback(async () => {
    setLoading(true);
    setErrorMsg(null);
    try {
      const data = await fetchLiveData(corridor);
      setResult(data);
      setLastFetchedCorridor(corridor);
    } catch (e: any) {
      setErrorMsg(e.message);
      setResult(null);
    } finally {
      setLoading(false);
    }
  }, [corridor, setResult, setLoading, setErrorMsg]);

  useEffect(() => {
    if (corridor !== lastFetchedCorridor) {
      setResult(null);
      setErrorMsg(null);
    }
  }, [corridor, lastFetchedCorridor, setResult, setErrorMsg]);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>

      {/* Header + Fetch Trigger */}
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', gap: 12 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
          <span style={{ position: 'relative', display: 'flex', width: 10, height: 10 }}>
            <span style={{
              position: 'absolute', inset: 0, borderRadius: '50%',
              background: 'var(--critical)', opacity: 0.6,
              animation: 'dot-pulse 1.8s ease-in-out infinite',
            }} />
            <span style={{
              position: 'relative', borderRadius: '50%',
              width: 10, height: 10,
              background: 'var(--critical)',
            }} />
          </span>
          <span style={{ fontSize: 11, fontWeight: 600, color: 'var(--text-primary)', letterSpacing: '0.02em' }}>
            Live GDELT Feed
          </span>
        </div>

        <button
          className="live-fetch-btn"
          onClick={triggerFetch}
          disabled={loading}
          id="live-fetch-btn"
        >
          <RefreshCw size={12} className={loading ? 'animate-spin' : ''} />
          {loading ? 'Ingesting…' : 'Fetch Intelligence'}
        </button>
      </div>

      {/* Loading */}
      {loading && (
        <div style={{
          padding: '20px 16px',
          border: '1px solid var(--border-subtle)',
          borderRadius: 'var(--radius-sm)',
          background: 'var(--bg-card)',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 8,
          textAlign: 'center',
        }}>
          <RefreshCw size={24} style={{ color: 'var(--critical)', animation: 'spin 1s linear infinite' }} />
          <p style={{ fontSize: 12, fontWeight: 500, color: 'var(--text-primary)' }}>
            Ingesting real-time GDELT stream…
          </p>
          <p style={{ fontSize: 10, color: 'var(--text-muted)', lineHeight: 1.5 }}>
            Co-occurrence filtering → Feature engineering → Mahalanobis scoring
          </p>
        </div>
      )}

      {/* Hard error */}
      {!loading && errorMsg && (
        <div style={{
          padding: '12px 14px',
          border: '1px solid var(--critical-border)',
          borderRadius: 'var(--radius-sm)',
          background: 'var(--critical-bg)',
          display: 'flex',
          flexDirection: 'column',
          gap: 6,
        }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, color: 'var(--critical)', fontWeight: 600, fontSize: 12 }}>
            <WifiOff size={13} />
            Ingestion Failed — No Cached Data
          </div>
          <p style={{ fontSize: 11, color: 'var(--text-secondary)' }}>{errorMsg}</p>
          <p style={{ fontSize: 10, color: 'var(--text-muted)' }}>
            Verify GDELT connectivity and retry.
          </p>
        </div>
      )}

      {/* Result */}
      {!loading && result && (() => {
        const rs = getRiskStyle(result.risk_tier);
        return (
          <>
            {/* Score card */}
            <div className="live-score-card" style={{ background: rs.bg, border: `1px solid ${rs.border}` }}>
              <div>
                <p style={{ fontSize: 9, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.10em', marginBottom: 4 }}>
                  Anomaly Score
                </p>
                <div className="live-score-number" style={{ color: rs.color }}>
                  {result.current_score.toFixed(1)}
                </div>
                <span style={{ fontSize: 11, fontWeight: 600, color: rs.color, marginTop: 4, display: 'block', textTransform: 'capitalize' }}>
                  {result.risk_tier} Risk
                </span>
              </div>
              <FreshnessTag
                freshness={result.data_freshness}
                asOf={result.as_of}
                error={result.error}
              />
            </div>

            {/* Trend chart */}
            {result.trend.length > 0 && (
              <div style={{
                background: 'var(--bg-card)',
                border: '1px solid var(--border-subtle)',
                borderRadius: 'var(--radius-sm)',
                padding: '10px 12px 8px',
              }}>
                <div style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 5,
                  fontSize: 9,
                  color: 'var(--text-muted)',
                  textTransform: 'uppercase',
                  letterSpacing: '0.10em',
                  marginBottom: 8,
                }}>
                  <TrendingUp size={11} />
                  Score Trend
                  <span style={{ marginLeft: 'auto', fontFamily: 'var(--font-mono)', fontSize: 9 }}>
                    {result.pull_window.start} → {result.pull_window.end}
                  </span>
                </div>
                <div style={{ height: 100 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={result.trend} margin={{ top: 2, right: 4, bottom: 0, left: -24 }}>
                      <defs>
                        <linearGradient id="liveGrad" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%"  stopColor="#ef4444" stopOpacity={0.28} />
                          <stop offset="95%" stopColor="#ef4444" stopOpacity={0.02} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="2 4" stroke="rgba(255,255,255,0.04)" />
                      <XAxis
                        dataKey="date"
                        stroke="transparent"
                        tick={{ fill: 'var(--text-muted)', fontSize: 9, fontFamily: 'var(--font-mono)' }}
                        tickFormatter={(v) => v.substring(5)}
                        tickLine={false}
                      />
                      <YAxis
                        stroke="transparent"
                        tick={{ fill: 'var(--text-muted)', fontSize: 9 }}
                        tickLine={false}
                      />
                      <Tooltip
                        contentStyle={{ background: 'rgba(8,12,22,0.95)', border: '1px solid var(--border-default)', borderRadius: 6, fontSize: 11 }}
                        labelStyle={{ color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}
                      />
                      <ReferenceLine y={40} stroke="var(--critical)" strokeDasharray="4 4" strokeOpacity={0.5} />
                      <Area
                        type="monotone"
                        dataKey="mah_score"
                        name="Anomaly Score"
                        stroke="#ef4444"
                        strokeWidth={1.5}
                        fill="url(#liveGrad)"
                        dot={false}
                        isAnimationActive={false}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}

            {/* Top articles */}
            {result.top_articles.length > 0 && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 0 }}>
                <div className="section-header" style={{ marginBottom: 8 }}>
                  <span className="section-title">
                    <Radio size={11} />
                    Intelligence Sources
                  </span>
                  <span className="count-badge">{result.top_articles.length}</span>
                </div>
                <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                  {result.top_articles.map((a, idx) => {
                    let domain = a.url;
                    try { domain = new URL(a.url).hostname.replace(/^www\./, ''); } catch {}
                    return (
                      <div key={idx} style={{
                        padding: '8px 10px',
                        borderRadius: 'var(--radius-sm)',
                        border: '1px solid var(--border-subtle)',
                        background: 'var(--bg-card)',
                        display: 'flex',
                        alignItems: 'flex-start',
                        gap: 8,
                      }}>
                        <span style={{
                          fontSize: 9,
                          color: 'var(--text-muted)',
                          fontFamily: 'var(--font-mono)',
                          whiteSpace: 'nowrap',
                          marginTop: 1,
                          flexShrink: 0,
                        }}>
                          {a.date}
                        </span>
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <a
                            href={a.url}
                            target="_blank"
                            rel="noopener noreferrer"
                            style={{
                              fontSize: 11,
                              color: 'var(--accent-light)',
                              display: 'flex',
                              alignItems: 'center',
                              gap: 4,
                              textDecoration: 'none',
                              lineHeight: 1.4,
                            }}
                          >
                            <span style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                              {domain}
                            </span>
                            <ExternalLink size={9} style={{ flexShrink: 0, opacity: 0.6 }} />
                          </a>
                          {a.keyword && (
                            <span style={{
                              fontSize: 9,
                              color: 'var(--text-muted)',
                              background: 'rgba(255,255,255,0.04)',
                              border: '1px solid var(--border-subtle)',
                              borderRadius: 3,
                              padding: '1px 5px',
                              marginTop: 3,
                              display: 'inline-block',
                            }}>
                              {a.keyword}
                            </span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </>
        );
      })()}

      {/* Idle state */}
      {!loading && !result && !errorMsg && (
        <div style={{
          padding: '28px 16px',
          border: '1px solid var(--border-subtle)',
          borderRadius: 'var(--radius-sm)',
          background: 'var(--bg-card)',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          gap: 8,
          textAlign: 'center',
        }}>
          <Wifi size={28} style={{ color: 'var(--text-muted)', opacity: 0.4 }} />
          <p style={{ fontSize: 12, fontWeight: 500, color: 'var(--text-secondary)' }}>
            No Intelligence Fetched
          </p>
          <p style={{ fontSize: 11, color: 'var(--text-muted)', lineHeight: 1.55 }}>
            Click "Fetch Intelligence" to ingest live GDELT signals for this corridor.
          </p>
        </div>
      )}
    </div>
  );
}
