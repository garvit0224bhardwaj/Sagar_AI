import React from 'react';
import { Activity, AlertTriangle, Navigation, TrendingUp } from 'lucide-react';

interface KpiCardProps {
  label: string;
  value: string | number;
  meta: string;
  status: 'critical' | 'warning' | 'stable' | 'neutral';
  icon: React.ReactNode;
  pulse?: boolean;
}

function KpiCard({ label, value, meta, status, icon, pulse }: KpiCardProps) {
  return (
    <div className={`kpi-card ${status} ${pulse ? 'pulse-glow' : ''}`}>
      <div className={`kpi-icon-wrap ${status}`}>
        {icon}
      </div>
      <div className="kpi-body">
        <div className="kpi-label">{label}</div>
        <div className={`kpi-value ${status}`}>{value}</div>
        <div className={`kpi-meta ${status}`}>{meta}</div>
      </div>
      <div className={`kpi-status-dot ${status}`} />
    </div>
  );
}

interface KpiBarProps {
  anomalyScore: number;
  riskTier: string;
  activeDisruptions: number;
  pctVolumeExposed: string | null;
}

function getRiskStatus(tier: string): 'critical' | 'warning' | 'stable' | 'neutral' {
  if (tier === 'high')     return 'critical';
  if (tier === 'moderate') return 'warning';
  if (tier === 'low')      return 'stable';
  return 'neutral';
}

function getScoreStatus(score: number): 'critical' | 'warning' | 'stable' | 'neutral' {
  if (score >= 70) return 'critical';
  if (score >= 40) return 'warning';
  if (score > 0)   return 'stable';
  return 'neutral';
}

function getDisruptionStatus(count: number): 'critical' | 'warning' | 'stable' | 'neutral' {
  if (count >= 3) return 'critical';
  if (count >= 1) return 'warning';
  return 'stable';
}

export const KpiBar: React.FC<KpiBarProps> = ({
  anomalyScore,
  riskTier,
  activeDisruptions,
  pctVolumeExposed,
}) => {
  const scoreStatus = getScoreStatus(anomalyScore);
  const riskStatus  = getRiskStatus(riskTier);
  const disruptStatus = getDisruptionStatus(activeDisruptions);

  const tierLabel: Record<string, string> = {
    high:     'Critical Exposure',
    moderate: 'Elevated Exposure',
    low:      'Nominal Operations',
  };

  return (
    <div className="kpi-bar">
      <KpiCard
        label="Threat Level"
        value={anomalyScore > 0 ? anomalyScore.toFixed(1) : '—'}
        meta={
          scoreStatus === 'critical' ? 'Above Critical Threshold' :
          scoreStatus === 'warning'  ? `Above Alert Threshold (40.0)` :
          scoreStatus === 'stable'   ? 'Within Normal Range' : 'Awaiting Data'
        }
        status={scoreStatus}
        pulse={scoreStatus === 'critical'}
        icon={<Activity size={18} />}
      />

      <KpiCard
        label="Risk Tier"
        value={riskTier ? riskTier.toUpperCase() : '—'}
        meta={tierLabel[riskTier] ?? 'No Assessment Available'}
        status={riskStatus}
        pulse={riskStatus === 'critical'}
        icon={<AlertTriangle size={18} />}
      />

      <KpiCard
        label="Active Route Disruptions"
        value={activeDisruptions}
        meta={
          activeDisruptions === 0 ? 'Primary Corridor Clear' :
          `${activeDisruptions} Alternative${activeDisruptions > 1 ? 's' : ''} Engaged`
        }
        status={disruptStatus}
        icon={<Navigation size={18} />}
      />

      <KpiCard
        label="Volume at Risk"
        value={pctVolumeExposed ?? '—'}
        meta={pctVolumeExposed ? 'Cargo Volume Exposed' : 'No Exposure Data'}
        status={pctVolumeExposed ? 'warning' : 'neutral'}
        icon={<TrendingUp size={18} />}
      />
    </div>
  );
};
