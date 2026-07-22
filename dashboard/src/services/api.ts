import type { RecommendationPayload, GDELTAlert } from '../types';

const API_BASE = 'http://localhost:8000/api';

export async function fetchRecommendation(corridor: string, risk_score: number, commodity: string | null = null): Promise<RecommendationPayload> {
  const res = await fetch(`${API_BASE}/recommendation`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      corridor,
      risk_score,
      commodity,
      source: 'manual'
    })
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch recommendation: ${res.statusText}`);
  }
  return res.json();
}

export async function fetchTimeline(corridor: string): Promise<any[]> {
  const res = await fetch(`${API_BASE}/timeline/${corridor}`);
  if (!res.ok) return [];
  return res.json();
}

export async function fetchAlerts(corridor: string): Promise<GDELTAlert[]> {
  const res = await fetch(`${API_BASE}/alerts/${corridor}`);
  if (!res.ok) return [];
  return res.json();
}

export async function fetchPorts(): Promise<any> {
  const res = await fetch(`${API_BASE}/kb/ports`);
  return res.json();
}

export async function fetchChokepoints(): Promise<any> {
  const res = await fetch(`${API_BASE}/kb/chokepoints`);
  return res.json();
}

export async function fetchAlternativeRoutes(): Promise<any> {
  const res = await fetch(`${API_BASE}/kb/alternative_routes`);
  return res.json();
}

export async function fetchReplayData(episodeId: string): Promise<any[]> {
  const res = await fetch(`${API_BASE}/replay/${episodeId}`);
  if (!res.ok) {
    throw new Error(`Failed to fetch replay data: ${res.statusText}`);
  }
  return res.json();
}

export async function fetchBriefing(episodeId: string, dateStr: string, contextData: any): Promise<any> {
  const res = await fetch(`${API_BASE}/briefing`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      episode_id: episodeId,
      date_str: dateStr,
      context_data: contextData
    })
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch briefing: ${res.statusText}`);
  }
  return res.json();
}

export interface LiveResult {
  corridor: string;
  display_name: string;
  data_freshness: 'live' | 'cached';
  as_of: string;
  pull_window: { start: string; end: string };
  current_score: number;
  risk_tier: 'low' | 'moderate' | 'high';
  trend: { date: string; mah_score: number; event_count: number; avg_goldstein: number }[];
  top_articles: { date: string; url: string; keyword: string }[];
  error: string | null;
}

export async function fetchLiveData(corridor: string): Promise<LiveResult> {
  const res = await fetch(`${API_BASE}/live/${corridor}`);
  if (res.status === 503) {
    const body = await res.json();
    throw new Error(body.detail?.message || 'Live pull failed, no cached data available.');
  }
  if (!res.ok) {
    throw new Error(`Live fetch failed: ${res.statusText}`);
  }
  return res.json();
}

