import os
import sys
import csv
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")
sys.path.append(str(PROJECT_ROOT))

from src.engine.live_pipeline import run_live_pipeline, LivePipelineError
from src.engine.briefing_agent import BriefingAgent, CACHE_DIR
from src.engine.recommendation_engine import get_recommendation, load_json, KB_DIR
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uvicorn

app = FastAPI()

# Allow CORS for local dev
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
SAMPLE_OUTPUTS_DIR = PROJECT_ROOT / "data" / "sample_outputs"


class RecommendationRequest(BaseModel):
    corridor: str
    risk_score: float
    commodity: Optional[str] = None
    source: str = "manual"


class BriefingRequest(BaseModel):
    episode_id: str
    date_str: str
    context_data: dict


briefing_agent = BriefingAgent()
# Re-instantiated dynamically on recommendation engine update




@app.post("/api/briefing")
def get_briefing(req: BriefingRequest):
    try:
        # force_live=True will attempt API call if key exists, otherwise fallback to cache
        res = briefing_agent.generate_briefing(
            req.episode_id, req.date_str, req.context_data, force_live=True)
        return res
    except Exception as e:
        # If live generation failed, try to serve any existing cached briefing for the episode
        try:
            # Look for any cached file matching the episode (use the first match)
            cached_files = list(CACHE_DIR.glob(f"{req.episode_id}_*.json"))
            if cached_files:
                import json
                with open(cached_files[0], "r", encoding="utf-8") as f:
                    cached = json.load(f)
                cached["is_cached_fallback"] = True
                cached["error_note"] = f"Live generation failed: {str(e)}; served cached file {cached_files[0].name}"
                return cached
        except Exception:
            # ignore any error while trying to read cache and fall through to raise
            pass
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/live/{corridor_key}")
def get_live(corridor_key: str):
    """
    Run the validated anomaly detection pipeline against real, current GDELT data.
    Returns data_freshness='live' on success, 'cached' on fallback.
    Raises 503 with explicit message if no cache exists — never silently fails.
    """
    try:
        result = run_live_pipeline(corridor_key)
        return result
    except LivePipelineError as e:
        # Loud failure: no cache exists — explicit error state, never blank/fake
        raise HTTPException(
            status_code=503,
            detail={
                "error": "live_pull_failed_no_cache",
                "message": str(e),
                "corridor": corridor_key,
            }
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/replay/{episode_id}")
def get_replay(episode_id: str):
    import json
    # e.g., hormuz_shutdown_2026_scores.json
    scores_file = SAMPLE_OUTPUTS_DIR / f"{episode_id}_scores.json"
    if not scores_file.exists():
        raise HTTPException(
            status_code=404, detail=f"Replay data not found for episode: {episode_id}")

    with open(scores_file, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data


@app.post("/api/recommendation")
def get_rec(req: RecommendationRequest):
    try:
        res = get_recommendation(
            corridor=req.corridor,
            risk_score=req.risk_score,
            commodity=req.commodity,
            source=req.source
        )
        return res
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/timeline/{corridor}")
def get_timeline(corridor: str):
    file_path = SAMPLE_OUTPUTS_DIR / f"gdelt_{corridor}_daily_sample.csv"
    if not file_path.exists():
        raise HTTPException(
            status_code=404, detail=f"Timeline for {corridor} not found")

    data = []
    with open(file_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            data.append(row)
    return data


@app.get("/api/alerts/{corridor}")
def get_alerts(corridor: str):
    file_path = SAMPLE_OUTPUTS_DIR / f"gdelt_{corridor}_raw_sample.csv"
    if not file_path.exists():
        raise HTTPException(
            status_code=404, detail=f"Alerts for {corridor} not found")

    data = []
    with open(file_path, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        # Just grab the top 20 alerts
        for i, row in enumerate(reader):
            if i >= 20:
                break
            data.append(row)
    return data


@app.get("/api/kb/ports")
def get_ports():
    return load_json(KB_DIR / "ports.json")


@app.get("/api/kb/chokepoints")
def get_chokepoints():
    return load_json(KB_DIR / "chokepoints.json")


@app.get("/api/kb/alternative_routes")
def get_alternative_routes():
    return load_json(KB_DIR / "alternative_routes.json")


if __name__ == "__main__":
    uvicorn.run("src.engine.api_server:app",
                host="0.0.0.0", port=8000, reload=True)
