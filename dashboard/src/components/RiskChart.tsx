import React from 'react';
import {
  AreaChart, Area, XAxis, YAxis, CartesianGrid,
  Tooltip, ResponsiveContainer, ReferenceLine,
} from 'recharts';

interface RiskChartProps {
  data: any[];
  currentIndex: number;
}

const CustomTooltip: React.FC<any> = ({ active, payload, label }) => {
  if (!active || !payload?.length) return null;
  return (
    <div style={{
      background: 'rgba(8,12,22,0.95)',
      border: '1px solid var(--border-default)',
      borderRadius: 6,
      padding: '8px 12px',
      fontSize: 11,
    }}>
      <div style={{ color: 'var(--text-muted)', marginBottom: 4, fontFamily: 'var(--font-mono)' }}>{label}</div>
      {payload.map((p: any) => (
        <div key={p.dataKey} style={{ display: 'flex', alignItems: 'center', gap: 6, color: p.color }}>
          <span style={{ fontWeight: 600 }}>{p.name}</span>
          <span style={{ fontFamily: 'var(--font-mono)', marginLeft: 'auto', paddingLeft: 12 }}>
            {typeof p.value === 'number' ? p.value.toFixed(1) : p.value}
          </span>
        </div>
      ))}
    </div>
  );
};

export const RiskChart: React.FC<RiskChartProps> = ({ data, currentIndex }) => {
  const visibleData = data.slice(Math.max(0, currentIndex - 30), currentIndex + 1);

  return (
    <div className="risk-chart-compact">
      <div style={{
        fontSize: 9,
        fontWeight: 600,
        textTransform: 'uppercase',
        letterSpacing: '0.10em',
        color: 'var(--text-muted)',
        marginBottom: 8,
      }}>
        Anomaly Score — 30-Day Window
      </div>

      <div style={{ height: 110 }}>
        <ResponsiveContainer width="100%" height="100%">
          <AreaChart data={visibleData} margin={{ top: 4, right: 4, bottom: 0, left: -24 }}>
            <defs>
              <linearGradient id="scoreGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor="#ef4444" stopOpacity={0.30} />
                <stop offset="95%" stopColor="#ef4444" stopOpacity={0.02} />
              </linearGradient>
              <linearGradient id="brentGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="5%"  stopColor="#f59e0b" stopOpacity={0.20} />
                <stop offset="95%" stopColor="#f59e0b" stopOpacity={0.02} />
              </linearGradient>
            </defs>

            <CartesianGrid strokeDasharray="2 4" stroke="rgba(255,255,255,0.04)" />

            <XAxis
              dataKey="date"
              stroke="rgba(255,255,255,0.08)"
              tick={{ fill: 'var(--text-muted)', fontSize: 9, fontFamily: 'var(--font-mono)' }}
              tickFormatter={(v) => v.substring(5)}
              tickLine={false}
              axisLine={false}
            />

            <YAxis
              yAxisId="left"
              stroke="rgba(255,255,255,0.08)"
              tick={{ fill: 'var(--text-muted)', fontSize: 9, fontFamily: 'var(--font-mono)' }}
              tickLine={false}
              axisLine={false}
            />

            <YAxis
              yAxisId="right"
              orientation="right"
              stroke="rgba(255,255,255,0.08)"
              tick={{ fill: 'var(--text-muted)', fontSize: 9, fontFamily: 'var(--font-mono)' }}
              tickLine={false}
              axisLine={false}
              domain={['auto', 'auto']}
            />

            <Tooltip content={<CustomTooltip />} />

            {/* Alert threshold band */}
            <ReferenceLine
              yAxisId="left"
              y={40}
              stroke="var(--critical)"
              strokeDasharray="4 4"
              strokeOpacity={0.5}
              label={{
                value: 'Threshold',
                position: 'right',
                fill: 'var(--critical)',
                fontSize: 8,
                opacity: 0.7,
              }}
            />

            <Area
              yAxisId="left"
              type="monotone"
              dataKey="mah_score"
              name="Anomaly Score"
              stroke="#ef4444"
              strokeWidth={1.5}
              fill="url(#scoreGrad)"
              dot={false}
              isAnimationActive={false}
            />

            <Area
              yAxisId="right"
              type="monotone"
              dataKey="brent_price"
              name="Brent ($)"
              stroke="#f59e0b"
              strokeWidth={1.5}
              fill="url(#brentGrad)"
              dot={false}
              isAnimationActive={false}
            />
          </AreaChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
};
