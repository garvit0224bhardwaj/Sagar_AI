import React from 'react';
import { ExternalLink, MapPin, Radio } from 'lucide-react';
import type { GDELTAlert } from '../types';

interface SignalIntelFeedProps {
  alerts: GDELTAlert[];
  isManualMode: boolean;
}

/** Extract a readable hostname from a URL */
function extractDomain(url: string): string {
  try {
    const { hostname } = new URL(url);
    return hostname.replace(/^www\./, '');
  } catch {
    return url.slice(0, 32);
  }
}

/** Format GDELT date string YYYYMMDD → DD MMM YYYY */
function formatDate(sqlDate: string): string {
  if (!sqlDate || sqlDate.length < 8) return 'Unknown';
  const y = sqlDate.slice(0, 4);
  const m = sqlDate.slice(4, 6);
  const d = sqlDate.slice(6, 8);
  const months = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
  return `${d} ${months[parseInt(m, 10) - 1]} ${y}`;
}

/** Map Goldstein scale (-10 to +10) to a fill percent and color */
function goldsteinStyle(scale: number | string): { pct: string; color: string } {
  const val = parseFloat(String(scale)) || 0;
  // Normalize: -10 → 0%, 0 → 50%, +10 → 100%. But negative = hostile.
  const normalized = ((val + 10) / 20) * 100;
  const pct = `${Math.max(0, Math.min(100, normalized)).toFixed(0)}%`;
  const color =
    val <= -5  ? 'var(--critical)' :
    val <= 0   ? 'var(--warning)'  :
    val <= 5   ? 'var(--stable)'   :
                 '#10b981';
  return { pct, color };
}

const SignalCard: React.FC<{ alert: GDELTAlert; index: number }> = ({ alert, index }) => {
  const { pct, color } = goldsteinStyle(alert.GoldsteinScale ?? 0);
  const domain = extractDomain(alert.URL || '');
  const dateStr = formatDate(alert.SQLDATE || '');
  const geo = alert.ActionGeo_FullName;
  const eventCode = alert.EventCode;
  const goldsteinVal = parseFloat(String(alert.GoldsteinScale ?? 0)).toFixed(1);

  return (
    <div className="signal-card animate-fade-in" style={{ animationDelay: `${index * 40}ms` }}>
      {/* Top row: date + geo + event badge */}
      <div className="signal-card-top">
        <div className="signal-date-geo">
          <span>{dateStr}</span>
          {geo && (
            <>
              <MapPin size={9} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
              <span style={{ maxWidth: 120, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {geo}
              </span>
            </>
          )}
        </div>
        {eventCode && (
          <span className="signal-event-badge">
            EVT {eventCode}
          </span>
        )}
      </div>

      {/* Headline link */}
      <a
        href={alert.URL}
        target="_blank"
        rel="noopener noreferrer"
        className="signal-headline"
        title={alert.URL}
      >
        {domain}
        <ExternalLink size={10} style={{ display: 'inline', marginLeft: 4, verticalAlign: 'middle', opacity: 0.6 }} />
      </a>

      {/* Goldstein scale bar */}
      <div className="goldstein-bar-wrap">
        <span className="goldstein-bar-label">Goldstein {goldsteinVal}</span>
        <div className="goldstein-bar-track">
          <div
            className="goldstein-bar-fill"
            style={{ width: pct, background: color }}
          />
        </div>
      </div>
    </div>
  );
};

export const SignalIntelFeed: React.FC<SignalIntelFeedProps> = ({ alerts, isManualMode }) => {
  const topAlerts = alerts.slice(0, 6);

  return (
    <div className={isManualMode ? 'faded-mode' : ''} style={{ display: 'flex', flexDirection: 'column', gap: 0 }}>
      {/* Header */}
      <div className="section-header">
        <span className="section-title">
          <Radio size={12} />
          Active Risk Signals
        </span>
        {topAlerts.length > 0 && (
          <span className="count-badge">{topAlerts.length}</span>
        )}
      </div>

      {/* Cards */}
      {topAlerts.length === 0 ? (
        <div style={{
          padding: '24px 0',
          textAlign: 'center',
          color: 'var(--text-muted)',
          fontSize: 12,
        }}>
          No active signals for this corridor.
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {topAlerts.map((alert, idx) => (
            <SignalCard key={idx} alert={alert} index={idx} />
          ))}
        </div>
      )}
    </div>
  );
};
