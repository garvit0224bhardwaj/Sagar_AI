import os
import sys
import json
import requests
from pathlib import Path
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env")

def test_everything():
    print("=" * 60)
    print("SAGAR-AI COMPLETE SYSTEM FUNCTIONALITY TEST")
    print("=" * 60)

    # 1. Test Gemini API Key
    gemini_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")
    print(f"\n[1] Testing Gemini API Key... Key Present: {bool(gemini_key)}")
    assert gemini_key, "Gemini API key is missing from environment!"

    # 2. Test Briefing Agent with Gemini
    from src.engine.briefing_agent import BriefingAgent
    agent = BriefingAgent()
    print("\n[2] Testing BriefingAgent (Gemini 2.5 Flash)...")
    briefing = agent.generate_briefing(
        episode_id="hormuz_shutdown_2026",
        date_str="2026-07-22",
        context_data={"mah_score": 151.0, "corridor": "hormuz", "display_name": "Strait of Hormuz"},
        force_live=True
    )
    print(f"    -> Generated At: {briefing.get('generated_at')}")
    print(f"    -> Model/Fallback: {briefing.get('model', 'cached/fallback')}")
    print(f"    -> Briefing Text Length: {len(briefing.get('text', ''))} chars")
    assert briefing.get('text'), "Briefing text is empty!"

    # 3. Test Recommendation Engine for all Corridors & Commodities
    from src.engine.recommendation_engine import get_recommendation
    corridors = ["hormuz", "red_sea", "malacca", "bab_el_mandeb"]
    scores = [30.0, 55.0, 151.0]

    print("\n[3] Testing Recommendation Engine across all Corridors & Risk Tiers...")
    for corr in corridors:
        for score in scores:
            rec = get_recommendation(corr, score)
            print(f"    -> Corridor: {corr:<15} | Score: {score:<5} | Tier: {rec['risk_tier']:<8} | Alternatives: {len(rec['ranked_alternatives'])} | Ports: {len(rec['impact_summary']['ports_affected'])}")
            assert "impact_summary" in rec
            assert "ranked_alternatives" in rec

    # 4. Test Live Pipeline for all Corridors
    from src.engine.live_pipeline import run_live_pipeline
    print("\n[4] Testing Live Intelligence Pipeline for all 4 Corridors...")
    for corr in corridors:
        live_res = run_live_pipeline(corr)
        print(f"    -> {corr:<15}: Freshness={live_res['data_freshness']:<6} | Current Score={live_res['current_score']:<6} | Tier={live_res['risk_tier']:<8} | Articles={len(live_res.get('top_articles', []))}")
        assert "current_score" in live_res
        assert "trend" in live_res

    print("\n" + "=" * 60)
    print("ALL BACKEND SYSTEM TESTS PASSED SUCCESSFULLY! (100% OK)")
    print("=" * 60)

if __name__ == "__main__":
    test_everything()
