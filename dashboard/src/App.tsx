import { useState, useEffect, useRef } from 'react';
import GeospatialMap from './components/Map';
import RecommendationCard from './components/RecommendationCard';
import { ReplayControls } from './components/ReplayControls';
import { BriefingPanel } from './components/BriefingPanel';
import { RiskChart } from './components/RiskChart';
import { LiveModePanel } from './components/LiveModePanel';
import { SignalIntelFeed } from './components/SignalIntelFeed';
import { KpiBar } from './components/KpiBar';
import { fetchRecommendation, fetchAlerts, fetchReplayData, fetchBriefing } from './services/api';
import type { RecommendationPayload, GDELTAlert } from './types';
import {
  Activity, Play, Settings, Wifi,
  ChevronDown, ChevronUp, PanelLeft, FileText, Radio,
} from 'lucide-react';

/* ─── Sidebar collapsible section ─── */
interface SidebarSectionProps {
  title: string;
  defaultOpen?: boolean;
  children: React.ReactNode;
}

function SidebarSection({ title, defaultOpen = true, children }: SidebarSectionProps) {
  const [open, setOpen] = useState(defaultOpen);

  return (
    <div className="sb-section">
      <div className="sb-section-header" onClick={() => setOpen(o => !o)}>
        <span className="sb-section-title">{title}</span>
        {open
          ? <ChevronUp  size={12} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
          : <ChevronDown size={12} style={{ color: 'var(--text-muted)', flexShrink: 0 }} />
        }
      </div>
      <div className={`sb-section-body${open ? '' : ' collapsed'}`}>
        {children}
      </div>
    </div>
  );
}

/* ─── Right panel tab types ─── */
type RightTab = 'briefing' | 'signals' | 'live';

/* ─── Main App ─── */
function App() {
  const [corridor, setCorridor]   = useState('hormuz');
  const [commodity, setCommodity] = useState('all');

  /* App Modes */
  const [isManualMode,  setIsManualMode]  = useState(false);
  const [isReplayMode,  setIsReplayMode]  = useState(true);
  const [isLiveMode,    setIsLiveMode]    = useState(false);

  /* Sidebar collapsed */
  const [sidebarOpen, setSidebarOpen] = useState(true);

  /* Replay State */
  const [replayData,  setReplayData]  = useState<any[]>([]);
  const [replayIndex, setReplayIndex] = useState(0);
  const [isPlaying,   setIsPlaying]   = useState(false);

  /* Briefing State */
  const [briefing,          setBriefing]          = useState<any>(null);
  const [isLoadingBriefing, setIsLoadingBriefing] = useState(false);

  /* Live State */
  const [liveResult,   setLiveResult]   = useState<any>(null);
  const [loadingLive,  setLoadingLive]  = useState(false);
  const [errorLive,    setErrorLive]    = useState<string | null>(null);

  /* Data State */
  const [recommendation, setRecommendation] = useState<RecommendationPayload | null>(null);
  const [alerts,         setAlerts]         = useState<GDELTAlert[]>([]);

  /* Manual State */
  const [riskScore,    setRiskScore]    = useState(50);
  const [debouncedRisk, setDebouncedRisk] = useState(riskScore);

  /* Right panel active tab */
  const [rightTab, setRightTab] = useState<RightTab>('briefing');

  /* ── Debounce manual risk ── */
  useEffect(() => {
    const t = setTimeout(() => setDebouncedRisk(riskScore), 300);
    return () => clearTimeout(t);
  }, [riskScore]);

  /* ── Load Replay Data ── */
  useEffect(() => {
    if (isReplayMode && corridor === 'hormuz') {
      fetchReplayData('hormuz_shutdown_2026')
        .then(data => { setReplayData(data); setReplayIndex(0); })
        .catch(console.error);
    } else {
      setReplayData([]);
    }
  }, [isReplayMode, corridor]);

  /* ── Playback interval ── */
  const timerRef = useRef<number | null>(null);
  useEffect(() => {
    if (isPlaying && replayData.length > 0) {
      timerRef.current = window.setInterval(() => {
        setReplayIndex(prev => {
          if (prev >= replayData.length - 1) { setIsPlaying(false); return prev; }
          return prev + 1;
        });
      }, 500);
    }
    return () => { if (timerRef.current) clearInterval(timerRef.current); };
  }, [isPlaying, replayData.length]);

  /* ── Active risk score ── */
  const activeRiskScore =
    isReplayMode && replayData.length > 0 ? (replayData[replayIndex]?.mah_score ?? 0) :
    isLiveMode   && liveResult            ? liveResult.current_score :
    isManualMode                          ? debouncedRisk : 45;

  /* ── Fetch Recommendation ── */
  useEffect(() => {
    const run = async () => {
      try {
        const commParam = commodity === 'all' ? null : commodity;
        const rec = await fetchRecommendation(corridor, activeRiskScore, commParam);
        setRecommendation(rec);
      } catch (err) { console.error(err); }
    };
    run();
  }, [corridor, commodity, activeRiskScore]);

  /* ── Fetch Alerts ── */
  useEffect(() => {
    fetchAlerts(corridor).then(setAlerts).catch(console.error);
  }, [corridor]);

  /* ── Briefing Generation — fires whenever score exceeds threshold ── */
  useEffect(() => {
    setBriefing(null);

    if (activeRiskScore <= 40) {
      return;
    }

    // Build context based on available data
    let episodeId: string;
    let dateStr: string;
    let contextData: Record<string, any>;

    if (isReplayMode && corridor === 'hormuz' && replayData[replayIndex]) {
      // Best case: full replay frame data for Hormuz
      episodeId   = `replay_${corridor}`;
      dateStr     = replayData[replayIndex].date;
      contextData = {
        ...replayData[replayIndex],
        corridor,
        display_name: corridorLabels[corridor] ?? corridor,
      };
    } else if (isLiveMode && liveResult && liveResult.corridor === corridor) {
      // Live data fetched — use full live context
      dateStr   = liveResult.as_of.substring(0, 10);
      episodeId = `live_${corridor}`;
      contextData = {
        date:         dateStr,
        mah_score:    liveResult.current_score,
        event_count:  liveResult.trend[liveResult.trend.length - 1]?.event_count  || 0,
        avg_goldstein:liveResult.trend[liveResult.trend.length - 1]?.avg_goldstein || 0,
        corridor:     liveResult.corridor,
        display_name: liveResult.display_name,
        top_articles: liveResult.top_articles,
      };
    } else {
      // Fallback: Manual mode, Live mode before fetch, or any other state.
      // Generate a corridor-level situation briefing from current score.
      dateStr     = new Date().toISOString().substring(0, 10);
      episodeId   = `${isLiveMode ? 'live' : isReplayMode ? 'replay' : 'manual'}_${corridor}`;
      contextData = {
        date:         dateStr,
        mah_score:    activeRiskScore,
        corridor,
        display_name: corridorLabels[corridor] ?? corridor,
        event_count:  0,
        avg_goldstein: 0,
      };
    }

    const debounceMs = isReplayMode ? 400 : 300;
    const h = setTimeout(() => {
      setIsLoadingBriefing(true);
      fetchBriefing(episodeId, dateStr, contextData)
        .then(setBriefing)
        .catch((err) => {
          console.error('Briefing generation failed:', err);
          setBriefing(null);
        })
        .finally(() => setIsLoadingBriefing(false));
    }, debounceMs);

    return () => clearTimeout(h);
  }, [isReplayMode, isLiveMode, activeRiskScore, replayIndex, replayData, liveResult, corridor]);

  /* ── Derive active alternatives ── */
  const activeAlternatives = recommendation?.ranked_alternatives.map(a => {
    if (a.option.includes('Cape of Good Hope'))   return 'cape_of_good_hope';
    if (a.option.includes('INSTC'))               return 'instc';
    if (a.option.includes('IMEC'))                return 'imec';
    if (a.option.includes('Chennai-Vladivostok')) return 'chennai_vladivostok';
    if (a.option.includes('Lombok'))              return 'lombok_strait';
    if (a.option.includes('Sunda'))               return 'sunda_strait';
    if (a.option.includes('SPRS'))                return 'sprs_drawdown';
    return '';
  }).filter(Boolean) ?? [];

  /* ── Derived KPI values ── */
  const kpiRiskTier       = recommendation?.risk_tier ?? '';
  const kpiDisruptions    = activeAlternatives.length;
  const kpiVolExposed     = recommendation?.impact_summary?.pct_volume_exposed ?? null;
  const portsAffected     = recommendation?.impact_summary?.ports_affected ?? [];

  /* ── Mode switch helper ── */
  const setMode = (mode: 'replay' | 'manual' | 'live') => {
    setIsReplayMode(mode === 'replay');
    setIsManualMode(mode === 'manual');
    setIsLiveMode  (mode === 'live');
    if (mode === 'live') setRightTab('live');
    else                 setRightTab('briefing');
  };

  /* ── Corridor label ── */
  const corridorLabels: Record<string, string> = {
    hormuz:       'Strait of Hormuz',
    red_sea:      'Red Sea / Suez',
    malacca:      'Strait of Malacca',
    bab_el_mandeb:'Bab-el-Mandeb',
  };

  return (
    <div className="app-shell">

      {/* ═══════════════ TOP BAR ═══════════════ */}
      <header className="topbar">
        <div className="topbar-brand">
          <div className="topbar-logo-mark">
            <Activity size={16} color="#fff" />
          </div>
          <div>
            <div className="topbar-title">SAGAR-AI</div>
            <div className="topbar-subtitle">Energy Supply Chain Intelligence</div>
          </div>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          {/* Sidebar toggle */}
          <button
            onClick={() => setSidebarOpen(o => !o)}
            title={sidebarOpen ? 'Collapse Sidebar' : 'Expand Sidebar'}
            style={{
              display: 'flex', alignItems: 'center', justifyContent: 'center',
              width: 32, height: 32, borderRadius: 8,
              border: '1px solid var(--border-subtle)',
              background: sidebarOpen ? 'rgba(59,130,246,0.12)' : 'transparent',
              color: sidebarOpen ? 'var(--accent-light)' : 'var(--text-muted)',
              cursor: 'pointer', transition: 'all 0.15s',
            }}
          >
            <PanelLeft size={15} />
          </button>

          {/* Mode switcher */}
          <div className="mode-switcher">
            <button
              id="mode-live"
              className={`mode-btn ${isLiveMode ? 'active-live' : ''}`}
              onClick={() => setMode('live')}
            >
              <span style={{ position: 'relative', display: 'flex', width: 8, height: 8 }}>
                {isLiveMode && (
                  <span style={{
                    position: 'absolute', inset: 0, borderRadius: '50%',
                    background: 'var(--critical)', opacity: 0.7,
                    animation: 'dot-pulse 1.8s ease-in-out infinite',
                  }} />
                )}
                <span style={{
                  position: 'relative', borderRadius: '50%', width: 8, height: 8,
                  background: isLiveMode ? 'var(--critical)' : 'var(--text-muted)',
                }} />
              </span>
              <Wifi size={12} />
              LIVE
            </button>
            <button
              id="mode-scenario"
              className={`mode-btn ${isManualMode ? 'active' : ''}`}
              onClick={() => setMode('manual')}
            >
              <Settings size={12} />
              Scenario Override
            </button>
            <button
              id="mode-replay"
              className={`mode-btn ${isReplayMode ? 'active' : ''}`}
              onClick={() => setMode('replay')}
            >
              <Play size={12} />
              Historical Replay
            </button>
          </div>

          {/* Corridor status chip */}
          <div style={{
            display: 'flex', alignItems: 'center', gap: 6,
            padding: '4px 10px',
            borderRadius: 6,
            background: 'rgba(255,255,255,0.04)',
            border: '1px solid var(--border-subtle)',
            fontSize: 11,
            color: 'var(--text-secondary)',
          }}>
            <span style={{ width: 6, height: 6, borderRadius: '50%', background: 'var(--accent)', display: 'inline-block' }} />
            {corridorLabels[corridor] ?? corridor}
          </div>
        </div>
      </header>

      {/* ═══════════════ KPI BAR ═══════════════ */}
      <KpiBar
        anomalyScore={activeRiskScore}
        riskTier={kpiRiskTier}
        activeDisruptions={kpiDisruptions}
        pctVolumeExposed={kpiVolExposed}
      />

      {/* ═══════════════ MAIN BODY ═══════════════ */}
      <div className="main-body">

        {/* ─── LEFT SIDEBAR ─── */}
        <aside className={`left-sidebar${sidebarOpen ? '' : ' collapsed'}`}>

          {/* Parameters */}
          <SidebarSection title="Parameters" defaultOpen={true}>
            <div>
              <label className="form-label">Target Corridor</label>
              <select
                id="corridor-select"
                className="form-select"
                value={corridor}
                onChange={e => setCorridor(e.target.value)}
              >
                <option value="red_sea">Red Sea / Suez</option>
                <option value="hormuz">Strait of Hormuz</option>
                <option value="malacca">Strait of Malacca</option>
                <option value="bab_el_mandeb">Bab-el-Mandeb</option>
              </select>
            </div>

            <div>
              <label className="form-label">Commodity Sector</label>
              <select
                id="commodity-select"
                className="form-select"
                value={commodity}
                onChange={e => setCommodity(e.target.value)}
              >
                <option value="all">Global Fallback (All)</option>
                <option value="crude_oil">Crude Oil</option>
                <option value="lng">LNG</option>
                <option value="textiles_apparel">Textiles &amp; Apparel</option>
                <option value="pharmaceuticals">Pharmaceuticals</option>
              </select>
            </div>

            {isManualMode && (
              <div className="risk-slider-wrap">
                <div className="risk-slider-row">
                  <label className="form-label" style={{ marginBottom: 0 }}>Manual Risk Score</label>
                  <span className="risk-slider-val">{riskScore}</span>
                </div>
                <input
                  id="risk-slider"
                  type="range"
                  min={0}
                  max={300}
                  value={riskScore}
                  onChange={e => setRiskScore(parseInt(e.target.value))}
                  className="form-range"
                />
              </div>
            )}
          </SidebarSection>

          {/* Replay timeline (only in replay mode) */}
          {isReplayMode && replayData.length > 0 && (
            <>
              <SidebarSection title="Anomaly Timeline" defaultOpen={true}>
                <RiskChart data={replayData} currentIndex={replayIndex} />
              </SidebarSection>

              <SidebarSection title="Scenario Replay" defaultOpen={true}>
                <ReplayControls
                  isPlaying={isPlaying}
                  onTogglePlay={() => setIsPlaying(!isPlaying)}
                  onReset={() => setReplayIndex(0)}
                  currentIndex={replayIndex}
                  totalDays={replayData.length}
                  onScrub={setReplayIndex}
                  currentDate={replayData[replayIndex]?.date}
                />
              </SidebarSection>
            </>
          )}

          {/* Reroute recommendations */}
          {recommendation && (
            <SidebarSection
              title={
                recommendation.rule_fired
                  ? `Reroute Actions · ${recommendation.rule_fired.replace(/_/g,' ').toUpperCase()}`
                  : 'Reroute Actions'
              }
              defaultOpen={true}
            >
              <RecommendationCard
                riskTier={recommendation.risk_tier}
                ruleFired={recommendation.rule_fired}
                impactSummary={recommendation.impact_summary}
                rankedAlternatives={recommendation.ranked_alternatives}
              />
            </SidebarSection>
          )}
        </aside>

        {/* ─── MAP CENTER ─── */}
        <main className="map-center">
          <GeospatialMap
            activeCorridor={corridor}
            isManualMode={isManualMode}
            activeAlternatives={activeAlternatives}
            portsAffected={portsAffected}
          />

          {/* Map overlay: mode badge + connectivity status */}
          <div className="map-overlay" style={{ top: 16, left: 16 }}>
            {isManualMode && (
              <div className="map-mode-badge" style={{ color: 'var(--warning)' }}>
                <span style={{
                  width: 7, height: 7, borderRadius: '50%',
                  background: 'var(--warning)',
                  boxShadow: '0 0 6px var(--warning)',
                  display: 'inline-block',
                }} />
                Scenario Override Active
              </div>
            )}
            {isLiveMode && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div className="map-mode-badge" style={{ color: 'var(--critical)' }}>
                  <span style={{
                    width: 7, height: 7, borderRadius: '50%',
                    background: 'var(--critical)',
                    animation: 'dot-pulse 1.8s ease-in-out infinite',
                    display: 'inline-block',
                  }} />
                  Live Intelligence Feed
                </div>
                {/* Connectivity status badge */}
                <div className="map-mode-badge" style={{
                  color: liveResult && liveResult.data_freshness === 'live'
                    ? 'var(--stable)'
                    : errorLive
                    ? 'var(--warning)'
                    : 'var(--text-muted)',
                  fontSize: 10,
                }}>
                  <span style={{
                    width: 6, height: 6, borderRadius: '50%',
                    background: liveResult && liveResult.data_freshness === 'live'
                      ? 'var(--stable)'
                      : errorLive ? 'var(--warning)' : 'var(--text-muted)',
                    display: 'inline-block',
                  }} />
                  {liveResult && liveResult.data_freshness === 'live'
                    ? 'LIVE FEED (ONLINE)'
                    : liveResult && liveResult.data_freshness === 'cached'
                    ? 'SIMULATED ENGINE'
                    : errorLive
                    ? 'SIMULATED ENGINE'
                    : 'AWAITING FEED'}
                </div>
              </div>
            )}
            {isReplayMode && (
              <div className="map-mode-badge" style={{ color: 'var(--accent-light)' }}>
                <span style={{
                  width: 7, height: 7, borderRadius: '50%',
                  background: 'var(--accent)',
                  boxShadow: '0 0 6px var(--accent-glow)',
                  display: 'inline-block',
                }} />
                Historical Replay — {replayData[replayIndex]?.date ?? '…'}
              </div>
            )}
          </div>
        </main>

        {/* ─── RIGHT PANEL ─── */}
        <aside className="right-panel">

          {/* Tabs */}
          <div className="panel-tabs">
            <button
              id="tab-briefing"
              className={`panel-tab ${rightTab === 'briefing' ? 'active' : ''}`}
              onClick={() => setRightTab('briefing')}
            >
              <FileText size={12} />
              Briefing
            </button>
            <button
              id="tab-signals"
              className={`panel-tab ${rightTab === 'signals' ? 'active' : ''}`}
              onClick={() => setRightTab('signals')}
            >
              <Radio size={12} />
              Signals
              {alerts.length > 0 && (
                <span className="count-badge" style={{ marginLeft: 2 }}>{alerts.slice(0,6).length}</span>
              )}
            </button>
            {isLiveMode && (
              <button
                id="tab-live"
                className={`panel-tab ${rightTab === 'live' ? 'active' : ''}`}
                onClick={() => setRightTab('live')}
                style={{ color: rightTab === 'live' ? '#fca5a5' : undefined }}
              >
                <span style={{
                  width: 7, height: 7, borderRadius: '50%',
                  background: 'var(--critical)',
                  animation: 'dot-pulse 1.8s ease-in-out infinite',
                  display: 'inline-block',
                }} />
                Live
              </button>
            )}
          </div>

          {/* Tab content */}
          <div className="panel-tab-content">
            {rightTab === 'briefing' && (
              <BriefingPanel briefing={briefing} loading={isLoadingBriefing} />
            )}

            {rightTab === 'signals' && (
              <SignalIntelFeed alerts={alerts} isManualMode={isManualMode} />
            )}

            {rightTab === 'live' && isLiveMode && (
              <LiveModePanel
                corridor={corridor}
                result={liveResult}
                setResult={setLiveResult}
                loading={loadingLive}
                setLoading={setLoadingLive}
                errorMsg={errorLive}
                setErrorMsg={setErrorLive}
              />
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}

export default App;
