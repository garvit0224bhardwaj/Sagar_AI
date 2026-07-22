import os
import json
import requests
from pathlib import Path
from datetime import datetime
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")
CACHE_DIR = PROJECT_ROOT / "data" / "sample_outputs" / "briefings_cache"

class BriefingAgent:
    def __init__(self):
        self.gemini_key = os.environ.get("GEMINI_API_KEY")
        
        if not CACHE_DIR.exists():
            CACHE_DIR.mkdir(parents=True, exist_ok=True)

    def generate_briefing(self, episode_id: str, date_str: str, context_data: dict, force_live: bool = False) -> dict:
        """
        Generate an executive briefing using Gemini API key,
        with strictly isolated corridor caching and fallback synthesis.
        """
        corridor_key = context_data.get('corridor', 'hormuz')
        cache_file = CACHE_DIR / f"{corridor_key}_{episode_id}_{date_str}.json"
        
        if not force_live and cache_file.exists():
            with open(cache_file, "r", encoding="utf-8") as f:
                cached = json.load(f)
                cached["is_cached_fallback"] = True
                return cached

        prompt = self._build_prompt(context_data)
        
        # 1. Try Gemini API if key is present
        if self.gemini_key:
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent?key={self.gemini_key}"
                payload = {
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0.2,
                        "maxOutputTokens": 1000
                    }
                }
                resp = requests.post(url, json=payload, timeout=15)
                if resp.status_code == 200:
                    res_json = resp.json()
                    candidates = res_json.get('candidates', [])
                    if candidates and 'content' in candidates[0]:
                        parts = candidates[0]['content'].get('parts', [])
                        if parts and 'text' in parts[0]:
                            content = parts[0]['text'].strip()
                            if len(content) > 50:
                                briefing = {
                                    "text": content,
                                    "generated_at": datetime.utcnow().isoformat() + "Z",
                                    "is_cached_fallback": False,
                                    "model": "gemini-2.5-flash"
                                }
                                with open(cache_file, "w", encoding="utf-8") as f:
                                    json.dump(briefing, f, indent=2)
                                return briefing
            except Exception as e:
                print(f"[BriefingAgent] Gemini API call failed: {e}")

        # 3. Fallback to exact corridor cache file if available
        if cache_file.exists():
            with open(cache_file, "r", encoding="utf-8") as f:
                cached = json.load(f)
                cached["is_cached_fallback"] = True
                cached["error_note"] = "Live API unavailable/failed, using cache."
                return cached

        # 4. Fallback to any existing cache file matching THIS corridor key
        cached_files = list(CACHE_DIR.glob(f"{corridor_key}_*.json"))
        if cached_files:
            with open(cached_files[0], "r", encoding="utf-8") as f:
                cached = json.load(f)
                cached["is_cached_fallback"] = True
                return cached

        # 5. Rule-based synthetic briefing fallback strictly for THIS corridor
        synthetic_text = self._generate_fallback_briefing(context_data)
        briefing = {
            "text": synthetic_text,
            "generated_at": datetime.utcnow().isoformat() + "Z",
            "is_cached_fallback": True,
            "error_note": "Generated rule-based synthesis."
        }
        with open(cache_file, "w", encoding="utf-8") as f:
            json.dump(briefing, f, indent=2)
        return briefing

    def _generate_fallback_briefing(self, context: dict) -> str:
        score = context.get('mah_score', 50)
        corridor_name = context.get('display_name', context.get('corridor', 'Key Corridor'))
        date_str = context.get('date', datetime.utcnow().strftime('%Y-%m-%d'))
        
        tier = "CRITICAL" if score > 100 else ("HIGH" if score > 40 else "MODERATE")
        
        return f"""### 1. Situation Update
* Threat score reached {score:.1f} ({tier} tier) for **{corridor_name}** as of {date_str}.
* Elevated signal density and maritime anomaly triggers active monitoring across {corridor_name} shipping lanes.

### 2. Cascading Economic Impact
* Primary exposure identified in key commodity imports, energy transit, and industrial inputs moving through {corridor_name}.
* Potential landed cost increases and extended transit times for primary receiving ports in India.

### 3. Recommended Action
* Trigger strategic reserve buffer evaluations and initiate tactical vessel rerouting/escort protocols for {corridor_name} traffic.
* Coordinate with Ministry of Ports & Shipping to prioritize strategic vessel unloading and port clearance.
"""

    def _build_prompt(self, context: dict) -> str:
        corridor_name = context.get("display_name", context.get("corridor", "Selected Maritime Corridor"))
        score = context.get("mah_score", 50)
        date_str = context.get("date", datetime.utcnow().strftime("%Y-%m-%d"))

        return f"""You are an elite geopolitical supply chain risk analyst for the Government of India.
Generate an Executive Briefing specifically for the **{corridor_name}** trade corridor based on the following real-time risk data:

Context Data:
{json.dumps(context, indent=2)}

CRITICAL INSTRUCTIONS:
- You MUST write the briefing strictly about **{corridor_name}**. Do NOT mention any other corridor unless relevant for rerouting!
- Format the response into exactly three concise sections using Markdown:

### 1. Situation Update
Summarize the anomaly severity (threat score {score:.1f}) on {date_str} specifically for {corridor_name}. Mention key maritime signals or price volatility.

### 2. Cascading Economic Impact
Describe the primary downstream sectors and cascading economic effects in India for commodities transiting {corridor_name}.

### 3. Recommended Action
Summarize actionable mitigation recommendations (e.g. strategic reserve drawdown, Cape of Good Hope rerouting, naval escort convoys).

Keep the tone professional, objective, and urgent. Complete all 3 sections fully without cutting off.
"""

