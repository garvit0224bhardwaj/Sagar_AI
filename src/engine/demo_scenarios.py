import json
import sys
from pathlib import Path

# Add project root to sys.path so we can import src
sys.path.append(str(Path(__file__).resolve().parent.parent.parent))

from src.engine.recommendation_engine import get_recommendation

def run_demos():
    print("=" * 60)
    print("SAGAR-AI :: Module 4 Demo Scenarios")
    print("=" * 60)

    # Scenario 1: Hormuz / Crude / Risk=85 (High)
    print("\n[Scenario 1] Hormuz | Crude Oil | Risk Score: 85 (Source: manual)")
    res1 = get_recommendation(
        corridor="hormuz",
        risk_score=85.0,
        commodity="crude_oil",
        source="manual"
    )
    print(json.dumps(res1, indent=2))

    # Scenario 2: Red Sea / Textiles / Risk=80 (High)
    print("\n[Scenario 2] Red Sea | Textiles & Apparel | Risk Score: 80 (Source: manual)")
    res2 = get_recommendation(
        corridor="red_sea",
        risk_score=80.0,
        commodity="textiles_apparel",
        source="manual"
    )
    print(json.dumps(res2, indent=2))
    
    # Scenario 3: Hormuz / Unknown Commodity (Fallback) / Risk=55 (Moderate)
    print("\n[Scenario 3] Hormuz | Commodity: None (Fallback) | Risk Score: 55 (Source: manual)")
    res3 = get_recommendation(
        corridor="hormuz",
        risk_score=55.0,
        commodity=None,
        source="manual"
    )
    print(json.dumps(res3, indent=2))

    # Scenario 4: Deliberately broken scenario - Fake commodity (Loud Failure)
    print("\n[Scenario 4] Hormuz | Fake Commodity (Loud Failure Test) | Risk Score: 85")
    try:
        get_recommendation(
            corridor="hormuz",
            risk_score=85.0,
            commodity="unobtanium",
            source="manual"
        )
    except Exception as e:
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    run_demos()
