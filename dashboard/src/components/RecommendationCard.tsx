import type { AlternativeAction, ImpactSummary } from '../types';
import { AlertCircle, Route, Ship, ArrowRight, Clock, DollarSign, Sparkles } from 'lucide-react';
import { formatLabelList } from '../utils/formatLabel';

interface RecommendationCardProps {
  riskTier: string;
  ruleFired: string | null;
  impactSummary: ImpactSummary | null;
  rankedAlternatives: AlternativeAction[];
}

export default function RecommendationCard({
  riskTier,
  impactSummary,
  rankedAlternatives,
}: RecommendationCardProps) {
  if (!riskTier) return null;

  return (
    <div className="animate-fade-in" style={{ display: 'flex', flexDirection: 'column', gap: 0 }}>

      {/* Impact Summary */}
      {impactSummary && (
        <div className="impact-summary-card" style={{ marginBottom: 14 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 6 }}>
            <AlertCircle size={13} style={{ color: 'var(--critical)', flexShrink: 0 }} />
            <span style={{ fontSize: 10, fontWeight: 600, color: 'var(--critical)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
              Impact Analysis
            </span>
          </div>

          {impactSummary.pct_volume_exposed && (
            <div className="impact-row">
              <span className="impact-label">Volume Exposed</span>
              <span className="impact-value" style={{ color: 'var(--critical)', fontWeight: 700 }}>
                {impactSummary.pct_volume_exposed}
              </span>
            </div>
          )}

          {impactSummary.commodities_affected?.length > 0 && (
            <div className="impact-row">
              <span className="impact-label">Commodities</span>
              <span className="impact-value">
                {formatLabelList(impactSummary.commodities_affected)}
              </span>
            </div>
          )}

          {impactSummary.ports_affected?.length > 0 && (
            <div className="impact-row">
              <span className="impact-label">Ports at Risk</span>
              <span className="impact-value">
                {formatLabelList(impactSummary.ports_affected)}
              </span>
            </div>
          )}

          {/* Cascading impacts */}
          {impactSummary.cascading_impacts && (() => {
            const cascades = Array.isArray(impactSummary.cascading_impacts)
              ? impactSummary.cascading_impacts
              : [{ commodity: '', impacts: impactSummary.cascading_impacts as any }];

            const allEffects = cascades.flatMap(c =>
              c.impacts?.cascading_effects ?? []
            ).slice(0, 3);

            return allEffects.length > 0 ? (
              <div style={{ marginTop: 6, paddingTop: 6, borderTop: '1px solid var(--critical-border)' }}>
                <div style={{ fontSize: 9, color: 'var(--critical)', textTransform: 'uppercase', letterSpacing: '0.08em', marginBottom: 4 }}>
                  Cascading Effects
                </div>
                {allEffects.map((effect, i) => (
                  <div key={i} style={{ display: 'flex', alignItems: 'flex-start', gap: 5, fontSize: 11, color: 'var(--text-secondary)', marginBottom: 2, lineHeight: 1.4 }}>
                    <span style={{ color: 'var(--critical)', marginTop: 3, flexShrink: 0 }}>›</span>
                    {effect}
                  </div>
                ))}
              </div>
            ) : null;
          })()}
        </div>
      )}

      {/* Ranked Alternatives */}
      <div className="rec-section-title">Ranked Alternatives</div>

      {rankedAlternatives.length === 0 ? (
        <div style={{
          padding: '12px',
          fontSize: 12,
          color: 'var(--text-muted)',
          background: 'var(--bg-card)',
          border: '1px solid var(--border-subtle)',
          borderRadius: 'var(--radius-sm)',
          textAlign: 'center',
        }}>
          No immediate action required for current risk tier.
        </div>
      ) : (
        <>
          {rankedAlternatives.map((alt, idx) => (
            <div key={idx} className={`route-card ${idx === 0 ? 'top-rank' : ''}`}>
              <div className="route-rank-label">
                {idx === 0 ? '★ PRIMARY RECOMMENDATION' : `ALTERNATIVE ${idx + 1}`}
              </div>
              <div className="route-name">
                {idx === 0
                  ? <Route size={12} style={{ display: 'inline', marginRight: 5, color: 'var(--accent-light)', verticalAlign: 'middle' }} />
                  : <Ship  size={12} style={{ display: 'inline', marginRight: 5, color: 'var(--text-muted)', verticalAlign: 'middle' }} />
                }
                {alt.option}
              </div>
              {alt.ai_solution ? (
                <div className="route-tradeoff" style={{ color: 'var(--accent-light)', display: 'flex', alignItems: 'flex-start', gap: 4, marginTop: 4 }}>
                  <Sparkles size={11} style={{ color: 'var(--accent)', flexShrink: 0, marginTop: 2 }} />
                  <span>{alt.ai_solution}</span>
                </div>
              ) : alt.tradeoff_note ? (
                <div className="route-tradeoff">{alt.tradeoff_note}</div>
              ) : null}
              {(alt.added_transit_days || alt.added_cost_estimate) && (
                <div className="route-badges">
                  {alt.added_transit_days && (
                    <span className="route-badge transit">
                      <Clock size={9} />
                      {alt.added_transit_days}
                    </span>
                  )}
                  {alt.added_cost_estimate && (
                    <span className="route-badge cost">
                      <DollarSign size={9} />
                      {alt.added_cost_estimate}
                    </span>
                  )}
                </div>
              )}
            </div>
          ))}

        </>
      )}
    </div>
  );
}
