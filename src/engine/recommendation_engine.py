import json
from pathlib import Path
from datetime import datetime
import logging

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
KB_DIR = PROJECT_ROOT / "knowledge_base"
CONFIG_DIR = PROJECT_ROOT / "config"

def load_json(path: Path) -> dict:
    if not path.exists():
        raise FileNotFoundError(f"Missing required file: {path}")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

import os
import requests

def _enrich_alternatives_with_gemini(corridor: str, risk_score: float, ranked_alternatives: list):
    gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    if not gemini_key or not ranked_alternatives:
        return

    try:
        options_list = [alt["option"] for alt in ranked_alternatives]
        prompt = f"""You are a senior maritime logistics supply chain strategist for India.
Given the corridor '{corridor}' at risk score {risk_score}, provide a concise, tactical 1-sentence AI solution advice for each of these options:
{json.dumps(options_list)}

Return a JSON array of strings corresponding 1-to-1 with the input options array. Return ONLY valid JSON array."""

        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={gemini_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "responseMimeType": "application/json"}
        }
        resp = requests.post(url, json=payload, timeout=8)
        if resp.status_code == 200:
            res_json = resp.json()
            candidates = res_json.get('candidates', [])
            if candidates and 'content' in candidates[0]:
                parts = candidates[0]['content'].get('parts', [])
                if parts and 'text' in parts[0]:
                    tips = json.loads(parts[0]['text'])
                    if isinstance(tips, list):
                        for i, tip in enumerate(tips):
                            if i < len(ranked_alternatives):
                                ranked_alternatives[i]["ai_solution"] = tip
    except Exception as e:
        logger.warning(f"Gemini enrichment for ranked alternatives skipped/failed: {e}")


def get_recommendation(corridor: str, risk_score: float, commodity: str = None, source: str = "manual") -> dict:
    """
    Generate a transparent, rules-based rerouting/mitigation recommendation,
    enriched with Gemini AI strategic solutions.
    """
    # 1. Load Knowledge Base and Config
    try:
        rules_config = load_json(CONFIG_DIR / "rerouting_rules.json")
        port_mapping = load_json(KB_DIR / "commodity_corridor_port_mapping.json")
        alt_routes = load_json(KB_DIR / "alternative_routes.json")
        downstream_impacts = load_json(KB_DIR / "downstream_impacts.json")
    except Exception as e:
        raise RuntimeError(f"Failed to load Knowledge Base or Config: {e}")

    # 2. Determine Risk Tier
    risk_tier = "Low"
    for tier in rules_config.get("tiers", []):
        if tier["min_score"] <= risk_score <= tier["max_score"]:
            risk_tier = tier["name"]
            break

    # 3. Find matching rule
    matched_rule = None
    fallback_rule = None

    for rule in rules_config.get("rules", []):
        if rule["corridor"] == corridor and rule["min_tier"] == risk_tier:
            if commodity and commodity in rule["commodities"]:
                matched_rule = rule
                break
            elif "*" in rule["commodities"]:
                fallback_rule = rule
            elif not commodity and "*" in rule["commodities"]:
                fallback_rule = rule

    active_rule = matched_rule if matched_rule else fallback_rule

    # 4. Calculate Impact Summary from Knowledge Base
    kb_corridor = "red_sea_suez" if corridor in ["red_sea", "bab_el_mandeb"] else corridor
    
    flows = port_mapping.get("flows", [])
    relevant_flows = []
    
    for f in flows:
        if f.get("corridor") == kb_corridor:
            if commodity and f.get("commodity_category") == commodity:
                relevant_flows.append(f)
            elif not commodity:
                relevant_flows.append(f)

    if commodity and not relevant_flows:
        raise ValueError(f"Commodity '{commodity}' for corridor '{corridor}' not found in Knowledge Base.")
    if not relevant_flows and risk_tier != "Low":
        raise ValueError(f"No flows found for corridor '{corridor}' in Knowledge Base.")

    commodities_affected = list(set([f.get("commodity_category") for f in relevant_flows if f.get("commodity_category")]))
    
    ports_affected = set()
    for f in relevant_flows:
        ports_affected.update(f.get("destination_ports", []))
        ports_affected.update(f.get("origin_ports", []))
        if f.get("primary_receiving_port"):
            ports_affected.add(f.get("primary_receiving_port"))
        if f.get("primary_origin_port"):
            ports_affected.add(f.get("primary_origin_port"))
    
    pct_exposed = "Unknown"
    if relevant_flows:
        lows = []
        highs = []
        for f in relevant_flows:
            exp = f.get("exposure", {})
            if "pct_range" in exp:
                lows.append(exp["pct_range"]["low"])
                highs.append(exp["pct_range"]["high"])
            elif "pct_of_india_total_commodity_imports" in exp:
                lows.append(exp["pct_of_india_total_commodity_imports"])
                highs.append(exp["pct_of_india_total_commodity_imports"])
            elif "pct_of_commodity_exports_via_suez" in exp:
                lows.append(exp["pct_of_commodity_exports_via_suez"])
                highs.append(exp["pct_of_commodity_exports_via_suez"])
        
        if lows and highs:
            min_val = min(lows)
            max_val = max(highs)
            if min_val == max_val:
                pct_exposed = f"{min_val}%"
            else:
                pct_exposed = f"{min_val}-{max_val}%"

    cascading = None
    if commodity:
        if commodity not in downstream_impacts.get("impacts", {}):
            raise ValueError(f"No cascading impact data available in downstream_impacts.json for commodity '{commodity}'.")
        cascading = downstream_impacts["impacts"][commodity]
    elif commodities_affected:
        cascading = []
        for comm in commodities_affected:
            if comm not in downstream_impacts.get("impacts", {}):
                raise ValueError(f"No cascading impact data available in downstream_impacts.json for commodity '{comm}'.")
            cascading.append({
                "commodity": comm,
                "impacts": downstream_impacts["impacts"][comm]
            })

    impact_summary = {
        "commodities_affected": commodities_affected,
        "pct_volume_exposed": pct_exposed if pct_exposed != "Unknown" else None,
        "ports_affected": sorted(list(ports_affected)),
        "cascading_impacts": cascading
    }

    # 5. Process Ranked Alternatives
    ranked_alternatives = []
    rule_fired = None

    if active_rule and risk_tier != "Low":
        rule_fired = active_rule["id"]
        for action in active_rule.get("actions", []):
            alt_entry = {
                "option": action["option"],
                "tradeoff_note": action.get("tradeoff_note", "")
            }

            if action.get("is_reroute") and "route_id" in action:
                route_id = action["route_id"]
                route_data = alt_routes.get("alternatives", {}).get(route_id)
                
                if not route_data:
                    raise KeyError(f"Route ID '{route_id}' referenced in rule '{rule_fired}' not found in alternative_routes.json.")
                
                comp = route_data.get("comparison", {}).get("vs_suez_route", {})
                
                days = None
                if "additional_transit_days_range" in comp:
                    days = f"{comp['additional_transit_days_range']['low']}-{comp['additional_transit_days_range']['high']} days"
                elif "additional_transit_days" in comp:
                    days = f"{comp['additional_transit_days']} days"
                
                cost = None
                if "total_additional_cost_range_usd" in comp:
                    cost = f"${comp['total_additional_cost_range_usd']['low']:,} - ${comp['total_additional_cost_range_usd']['high']:,}"
                elif "total_additional_cost_per_vessel_usd" in comp:
                    cost = f"${comp['total_additional_cost_per_vessel_usd']:,}"

                alt_entry["added_transit_days"] = days
                alt_entry["added_cost_estimate"] = cost

            ranked_alternatives.append(alt_entry)

        # Enrich with Gemini AI solutions
        _enrich_alternatives_with_gemini(corridor, risk_score, ranked_alternatives)

    # 6. Format Final Output
    output = {
        "corridor": corridor,
        "risk_score": risk_score,
        "risk_tier": risk_tier.lower(),
        "source": source,
        "impact_summary": impact_summary,
        "ranked_alternatives": ranked_alternatives,
        "rule_fired": rule_fired,
        "timestamp": datetime.utcnow().isoformat() + "Z"
    }

    return output


