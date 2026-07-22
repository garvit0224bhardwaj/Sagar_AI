import React from 'react';
import { Play, Pause, SkipBack, SkipForward } from 'lucide-react';

interface ReplayControlsProps {
  isPlaying: boolean;
  onTogglePlay: () => void;
  onReset: () => void;
  currentIndex: number;
  totalDays: number;
  onScrub: (index: number) => void;
  currentDate: string;
}

export const ReplayControls: React.FC<ReplayControlsProps> = ({
  isPlaying,
  onTogglePlay,
  onReset,
  currentIndex,
  totalDays,
  onScrub,
  currentDate,
}) => {
  const progress = totalDays > 1 ? ((currentIndex / (totalDays - 1)) * 100).toFixed(0) : '0';

  return (
    <div className="replay-controls">
      {/* Date + progress */}
      <div className="replay-controls-header">
        <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
          <span style={{ fontSize: 9, color: 'var(--text-muted)', textTransform: 'uppercase', letterSpacing: '0.08em' }}>
            Scenario Date
          </span>
        </div>
        <span className="replay-date">{currentDate || '—'}</span>
      </div>

      {/* Progress label */}
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 9, color: 'var(--text-muted)', fontFamily: 'var(--font-mono)' }}>
        <span>Day {currentIndex + 1}</span>
        <span>{progress}%</span>
        <span>{totalDays} days</span>
      </div>

      {/* Scrubber */}
      <input
        type="range"
        min={0}
        max={totalDays - 1}
        value={currentIndex}
        onChange={(e) => onScrub(parseInt(e.target.value))}
        className="replay-scrubber"
        style={{ width: '100%' }}
      />

      {/* Controls */}
      <div className="replay-btn-row">
        <button
          onClick={onReset}
          className="replay-btn"
          title="Reset to Day 1"
        >
          <SkipBack size={13} />
        </button>

        <button
          onClick={onTogglePlay}
          className={`replay-btn play ${isPlaying ? 'active' : ''}`}
          title={isPlaying ? 'Pause Replay' : 'Play Replay'}
        >
          {isPlaying
            ? <Pause size={14} />
            : <Play  size={14} style={{ marginLeft: 1 }} />
          }
        </button>

        <button
          onClick={() => onScrub(Math.min(totalDays - 1, currentIndex + 1))}
          className="replay-btn"
          title="Advance One Day"
        >
          <SkipForward size={13} />
        </button>

        <div style={{ flex: 1 }} />

        {/* Speed indicator (decorative) */}
        <span style={{
          fontSize: 9,
          color: 'var(--text-muted)',
          fontFamily: 'var(--font-mono)',
          background: 'rgba(255,255,255,0.04)',
          border: '1px solid var(--border-subtle)',
          padding: '2px 6px',
          borderRadius: 4,
        }}>
          500ms/day
        </span>
      </div>
    </div>
  );
};
