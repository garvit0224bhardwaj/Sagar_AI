export interface AlternativeAction {
  option: string;
  tradeoff_note: string;
  added_transit_days?: string;
  added_cost_estimate?: string;
  ai_solution?: string;
}

export interface ImpactSummary {
  commodities_affected: string[];
  pct_volume_exposed: string | null;
  ports_affected: string[];
  cascading_impacts?: {
    commodity: string;
    impacts: {
      primary_downstream_sectors: string[];
      cascading_effects: string[];
    }
  }[] | {
    primary_downstream_sectors: string[];
    cascading_effects: string[];
  };
}

export interface RecommendationPayload {
  corridor: string;
  risk_score: number;
  risk_tier: 'low' | 'moderate' | 'high';
  source: 'live' | 'manual';
  impact_summary: ImpactSummary;
  ranked_alternatives: AlternativeAction[];
  rule_fired: string | null;
  timestamp: string;
}

export interface GDELTAlert {
  URL: string;
  SQLDATE: string;
  ActionGeo_FullName?: string;
  EventCode?: string;
  GoldsteinScale?: string;
}
