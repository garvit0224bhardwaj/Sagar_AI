"""
SAGAR-AI :: Module 1 - Signal Ingestion Engine (GDELT side)

Pulls GDELT event data for the two priority corridors defined in
config/corridors.json:
    - Strait of Hormuz   (actors: Iran, US, Israel, Gulf states; conflict-coded events)
    - Red Sea / Suez     (actors: Yemen/Houthis + regional states; conflict-coded events)

Two ingestion modes, both wired up here (pick with --mode):

  1. "event"   -> uses the `gdelt` PyPI package to pull GDELT 2.0 Event table rows.
                  This is the only GDELT table that has the Goldstein score, which
                  Module 2 (risk scoring) needs. Filters by CAMEO actor country codes
                  + EventRootCode in the conflict bucket (14-20).

  2. "docapi"  -> hits the GDELT 2.0 DOC API (api.gdeltproject.org/api/v2/doc/doc)
                  directly with keyword queries per corridor. No Goldstein score,
                  but gives per-article tone and doesn't depend on the heavier
                  `gdelt` package's bulk CSV downloads. Good as a fast/light
                  secondary signal or a fallback if the Event table pull is slow.

Both modes write:
  - a raw filtered CSV to data/raw/gdelt/
  - a daily aggregated feature CSV to data/processed/
    (event_count, avg_goldstein or avg_tone, escalation_velocity)

USAGE
-----
    python src/ingestion/gdelt_ingest.py --mode event --corridor hormuz --start 2026-06-01 --end 2026-06-30
    python src/ingestion/gdelt_ingest.py --mode docapi --corridor red_sea --start 2026-06-01 --end 2026-06-30
    python src/ingestion/gdelt_ingest.py --mode event --corridor all --start 2026-06-01 --end 2026-06-30

REQUIREMENTS
------------
    pip install -r requirements.txt

NOTE ON NETWORK ACCESS
-----------------------
This script needs outbound access to data.gdeltproject.org (event mode) or
api.gdeltproject.org (docapi mode). Both are free / unauthenticated, but if
you're running this from a locked-down sandbox/CI box, it will fail on
DNS/connect - run it from your laptop or a normal cloud VM instead.
"""
import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import requests

sys.path.append(str(Path(__file__).resolve().parents[2]))
from src.utils.logging_setup import get_logger

logger = get_logger("gdelt_ingest")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config" / "corridors.json"
RAW_DIR = PROJECT_ROOT / "data" / "raw" / "gdelt"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

DOC_API_BASE = "https://api.gdeltproject.org/api/v2/doc/doc"


def load_corridor_config() -> dict:
    with open(CONFIG_PATH, "r") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# MODE 1: GDELT Event table (via the `gdelt` PyPI package) -> has Goldstein
# ---------------------------------------------------------------------------
def _gdelt_daily_csv_url(date_str: str) -> str:
    """
    Return the URL for GDELT 1.0 Event export CSV for a given date (YYYYMMDD format).
    GDELT v1 publishes one daily export CSV per day.
    These are ~10-20MB compressed; we download, filter by corridor, and discard raw.
    """
    d = date_str.replace("-", "")  # YYYYMMDD
    return f"http://data.gdeltproject.org/events/{d}.export.CSV.zip"


def pull_event_table(corridor_key: str, start: str, end: str, cfg: dict) -> pd.DataFrame:
    """
    Pulls GDELT Event table rows for a date range using direct daily CSV downloads.

    Uses one CSV file per day from data.gdeltproject.org (GDELT v1 daily exports).

    Each daily export CSV is ~15-25MB compressed. We download it, filter to corridor
    actor codes + conflict root codes, append to results, and discard the raw data.
    The caller batches this into monthly chunks to keep memory manageable.

    Requires: pip install requests pandas
    """
    import io
    import zipfile

    corridor    = cfg["corridors"][corridor_key]
    actor_codes = set(k for k in corridor["actor_codes"].keys() if not k.startswith("_comment"))
    root_codes  = set(corridor["event_root_codes"])

    # GDELT 1.0 Event CSV column headers (fixed schema)
    GDELT_COLS = [
        'GLOBALEVENTID','SQLDATE','MonthYear','Year','FractionDate',
        'Actor1Code','Actor1Name','Actor1CountryCode','Actor1KnownGroupCode',
        'Actor1EthnicCode','Actor1Religion1Code','Actor1Religion2Code',
        'Actor1Type1Code','Actor1Type2Code','Actor1Type3Code',
        'Actor2Code','Actor2Name','Actor2CountryCode','Actor2KnownGroupCode',
        'Actor2EthnicCode','Actor2Religion1Code','Actor2Religion2Code',
        'Actor2Type1Code','Actor2Type2Code','Actor2Type3Code',
        'IsRootEvent','EventCode','EventBaseCode','EventRootCode',
        'QuadClass','GoldsteinScale','NumMentions','NumSources','NumArticles',
        'AvgTone','Actor1Geo_Type','Actor1Geo_FullName','Actor1Geo_CountryCode',
        'Actor1Geo_ADM1Code','Actor1Geo_Lat','Actor1Geo_Long','Actor1Geo_FeatureID',
        'Actor2Geo_Type','Actor2Geo_FullName','Actor2Geo_CountryCode',
        'Actor2Geo_ADM1Code','Actor2Geo_Lat','Actor2Geo_Long','Actor2Geo_FeatureID',
        'ActionGeo_Type','ActionGeo_FullName','ActionGeo_CountryCode',
        'ActionGeo_ADM1Code','ActionGeo_Lat','ActionGeo_Long','ActionGeo_FeatureID',
        'DATEADDED','SOURCEURL'
    ]

    KEEP_COLS = [
        "GLOBALEVENTID", "SQLDATE", "Actor1CountryCode", "Actor2CountryCode",
        "Actor1Type1Code", "Actor2Type1Code", "EventCode", "EventRootCode",
        "GoldsteinScale", "NumMentions", "NumSources", "NumArticles",
        "AvgTone", "ActionGeo_Lat", "ActionGeo_Long", "SOURCEURL",
    ]

    start_dt = datetime.strptime(start, "%Y-%m-%d")
    end_dt   = datetime.strptime(end,   "%Y-%m-%d")

    all_filtered = []
    current = start_dt
    while current <= end_dt:
        date_str = current.strftime("%Y-%m-%d")
        url = _gdelt_daily_csv_url(date_str)
        logger.info(f"[{corridor_key}] Downloading {date_str} from {url}")

        try:
            resp = requests.get(url, timeout=60)
            if resp.status_code == 404:
                logger.warning(f"  [{date_str}] No GDELT export found (404) — skipping day")
                current += timedelta(days=1)
                continue
            resp.raise_for_status()

            # Unzip in memory
            with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
                csv_name = z.namelist()[0]
                with z.open(csv_name) as csv_file:
                    df = pd.read_csv(
                        csv_file,
                        sep="\t",
                        header=None,
                        names=GDELT_COLS,
                        dtype=str,
                        low_memory=False,
                    )

            # Filter by actor codes and root codes
            df["Actor1CountryCode"] = df["Actor1CountryCode"].fillna("")
            df["Actor2CountryCode"] = df["Actor2CountryCode"].fillna("")
            df["EventRootCode"]     = pd.to_numeric(df["EventRootCode"], errors="coerce")

            actor_mask = (
                df["Actor1CountryCode"].isin(actor_codes) |
                df["Actor2CountryCode"].isin(actor_codes)
            )
            root_mask = df["EventRootCode"].isin(root_codes)
            filtered = df[actor_mask & root_mask].copy()

            if not filtered.empty:
                available = [c for c in KEEP_COLS if c in filtered.columns]
                filtered = filtered[available].copy()
                filtered["SQLDATE"] = pd.to_datetime(filtered["SQLDATE"], format="%Y%m%d", errors="coerce")
                filtered["corridor"] = corridor_key
                filtered["GoldsteinScale"] = pd.to_numeric(filtered["GoldsteinScale"], errors="coerce")
                filtered["AvgTone"]        = pd.to_numeric(filtered["AvgTone"], errors="coerce")
                all_filtered.append(filtered)
                logger.info(f"  [{date_str}] {len(filtered)} events matched")
            else:
                logger.info(f"  [{date_str}] 0 events matched")

        except zipfile.BadZipFile:
            logger.warning(f"  [{date_str}] Bad zip file — skipping")
        except requests.RequestException as e:
            logger.warning(f"  [{date_str}] Download failed: {e} — skipping")
        except Exception as e:
            logger.warning(f"  [{date_str}] Unexpected error: {e} — skipping")

        current += timedelta(days=1)
        time.sleep(0.5)  # polite delay between daily downloads

    if not all_filtered:
        logger.warning(f"[{corridor_key}] No events matched for {start} -> {end}")
        return pd.DataFrame()

    result = pd.concat(all_filtered, ignore_index=True)
    logger.info(f"[{corridor_key}] Total: {len(result)} events matched for {start} -> {end}")
    return result


def truncate_to_window(
    df: pd.DataFrame,
    pull_start: str,
    pull_end: str,
    date_col: str = "SQLDATE",
) -> pd.DataFrame:
    """
    Drop any row whose ``date_col`` falls outside [pull_start, pull_end].

    This is the **single source of truth** for fixing GDELT ghost-date rows.
    GDELT indexes articles by their *publish* date, not the date of the events
    they reference.  An article published in 2024 discussing a 2014 anniversary
    therefore arrives under a 2024 query with SQLDATE values reaching back a
    decade.  This function must be called immediately after every GDELT
    aggregation — for every window type (chaos, chill, holdout) and every script
    that touches raw GDELT output.

    Do NOT duplicate this filter in label_builder.py or backtest.py; call this
    function instead.
    """
    if df.empty:
        return df

    dates = pd.to_datetime(df[date_col], errors="coerce")
    start_ts = pd.Timestamp(pull_start)
    end_ts   = pd.Timestamp(pull_end)

    mask    = (dates >= start_ts) & (dates <= end_ts)
    dropped = (~mask).sum()
    if dropped > 0:
        bad_min = dates[~mask].min().date()
        bad_max = dates[~mask].max().date()
        logger.warning(
            f"truncate_to_window: dropped {dropped} out-of-window rows "
            f"(date range of dropped: {bad_min} to {bad_max}; "
            f"window: {pull_start} to {pull_end})"
        )
    return df[mask].copy()


def aggregate_event_table(
    df: pd.DataFrame,
    pull_start: str = None,
    pull_end: str = None,
) -> pd.DataFrame:
    """
    Daily rollup: event count, avg Goldstein, avg tone, escalation velocity.

    Parameters
    ----------
    df          : raw filtered GDELT event rows (SQLDATE already as datetime)
    pull_start  : ISO date string — if provided, ghost rows outside the window
                  are dropped via ``truncate_to_window()`` before aggregation.
    pull_end    : ISO date string — paired with pull_start.
    """
    if df.empty:
        return pd.DataFrame(
            columns=["date", "corridor", "event_count", "maritime_event_count",
                     "avg_goldstein", "avg_tone", "escalation_velocity"]
        )

    # ── Drop ghost rows immediately, before any aggregation ─────────────────
    if pull_start is not None and pull_end is not None:
        df = truncate_to_window(df, pull_start, pull_end, date_col="SQLDATE")

    # Add maritime flag based on RED_SEA_MARITIME_KEYWORDS matching SOURCEURL
    maritime_keywords = [
        "ship", "vessel", "tanker", "cargo", "maritime", "attack", "missile",
        "bab-el-mandeb", "suez", "shipping lane"
    ]
    pattern = "|".join(maritime_keywords)
    if "SOURCEURL" in df.columns:
        # Convert to string and fillna to avoid errors with .str.contains
        urls = df["SOURCEURL"].astype(str).fillna("")
        df["is_maritime"] = urls.str.contains(pattern, case=False, regex=True).astype(int)
    else:
        df["is_maritime"] = 0

    daily = (
        df.groupby([df["SQLDATE"].dt.date, "corridor"])
        .agg(
            event_count=("GLOBALEVENTID", "count"),
            maritime_event_count=("is_maritime", "sum"),
            avg_goldstein=("GoldsteinScale", "mean"),
            avg_tone=("AvgTone", "mean"),
        )
        .reset_index()
        .rename(columns={"SQLDATE": "date"})
        .sort_values("date")
    )
    # escalation velocity = day-over-day change in avg_goldstein (more negative = escalating conflict)
    daily["escalation_velocity"] = daily.groupby("corridor")["avg_goldstein"].diff()
    return daily


# ---------------------------------------------------------------------------
# MODE 2: GDELT 2.0 DOC API -> keyword/tone based, no Goldstein
# ---------------------------------------------------------------------------
def pull_doc_api(corridor_key: str, start: str, end: str, cfg: dict, max_records: int = 250) -> pd.DataFrame:
    """
    Queries the GDELT DOC 2.0 API per keyword for the corridor and concatenates
    results. Free, no API key, rate-limit-friendly (small sleep between calls).
    """
    corridor = cfg["corridors"][corridor_key]
    keywords = corridor["doc_api_keywords"]

    start_dt = datetime.strptime(start, "%Y-%m-%d").strftime("%Y%m%d000000")
    end_dt = datetime.strptime(end, "%Y-%m-%d").strftime("%Y%m%d235959")

    all_rows = []
    for kw in keywords:
        params = {
            "query": f'"{kw}"',
            "mode": "ArtList",
            "format": "json",
            "startdatetime": start_dt,
            "enddatetime": end_dt,
            "maxrecords": str(max_records),
            "sort": "DateDesc",
        }
        logger.info(f"[{corridor_key}] DOC API query: {kw}")
        
        retries = 3
        delay = 5
        for attempt in range(retries):
            try:
                resp = requests.get(DOC_API_BASE, params=params, timeout=30)
                if resp.status_code == 429:
                    logger.warning(f"[{corridor_key}] Received 429 (Too Many Requests) for '{kw}'. Retrying in {delay}s...")
                    time.sleep(delay)
                    delay *= 2
                    continue
                resp.raise_for_status()
                data = resp.json()
                articles = data.get("articles", [])
                for a in articles:
                    a["matched_keyword"] = kw
                    a["corridor"] = corridor_key
                all_rows.extend(articles)
                break
            except Exception as e:
                logger.warning(f"[{corridor_key}] Connection failed for '{kw}' (attempt {attempt+1}/{retries}): {e}")
                if attempt < retries - 1:
                    time.sleep(delay)
                    delay *= 2
                else:
                    logger.error(f"[{corridor_key}] DOC API query failed for '{kw}' after {retries} attempts.")
        
        time.sleep(3)  # be polite to the free API

    if not all_rows:
        logger.warning(f"[{corridor_key}] No DOC API articles returned")
        return pd.DataFrame()

    df = pd.DataFrame(all_rows)
    if "seendate" in df.columns:
        df["seendate"] = pd.to_datetime(df["seendate"], errors="coerce")
    logger.info(f"[{corridor_key}] {len(df)} articles pulled from DOC API")
    return df


def aggregate_doc_api(df: pd.DataFrame) -> pd.DataFrame:
    """Daily rollup for DOC API mode: article count + avg tone (if present)."""
    if df.empty or "seendate" not in df.columns:
        return pd.DataFrame(columns=["date", "corridor", "article_count", "avg_tone", "escalation_velocity"])

    df["tone"] = pd.to_numeric(df.get("tone"), errors="coerce")
    daily = (
        df.groupby([df["seendate"].dt.date, "corridor"])
        .agg(article_count=("url", "count"), avg_tone=("tone", "mean"))
        .reset_index()
        .rename(columns={"seendate": "date"})
        .sort_values("date")
    )
    daily["escalation_velocity"] = daily.groupby("corridor")["avg_tone"].diff()
    return daily


# ---------------------------------------------------------------------------
def run(mode: str, corridor_arg: str, start: str, end: str):
    cfg = load_corridor_config()
    corridors = list(cfg["corridors"].keys()) if corridor_arg == "all" else [corridor_arg]

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    for corridor_key in corridors:
        if corridor_key not in cfg["corridors"]:
            logger.error(f"Unknown corridor '{corridor_key}'. Valid: {list(cfg['corridors'].keys())}")
            continue

        if mode == "event":
            raw_df = pull_event_table(corridor_key, start, end, cfg)
            agg_df = aggregate_event_table(raw_df)
            raw_path = RAW_DIR / f"{corridor_key}_events_raw_{start}_{end}.csv"
            agg_path = PROCESSED_DIR / f"{corridor_key}_events_daily_{start}_{end}.csv"
        elif mode == "docapi":
            raw_df = pull_doc_api(corridor_key, start, end, cfg)
            agg_df = aggregate_doc_api(raw_df)
            raw_path = RAW_DIR / f"{corridor_key}_docapi_raw_{start}_{end}.csv"
            agg_path = PROCESSED_DIR / f"{corridor_key}_docapi_daily_{start}_{end}.csv"
        else:
            raise ValueError(f"Unknown mode '{mode}'. Use 'event' or 'docapi'.")

        if not raw_df.empty:
            raw_df.to_csv(raw_path, index=False)
            logger.info(f"[{corridor_key}] Raw data written to {raw_path}")
        if not agg_df.empty:
            agg_df.to_csv(agg_path, index=False)
            logger.info(f"[{corridor_key}] Daily aggregate written to {agg_path}")


def parse_args():
    p = argparse.ArgumentParser(description="SAGAR-AI GDELT ingestion")
    p.add_argument("--mode", choices=["event", "docapi"], default="docapi",
                    help="event = GDELT Event table w/ Goldstein (needs `gdelt` package). "
                         "docapi = GDELT 2.0 DOC API keyword search (lighter, no key needed).")
    p.add_argument("--corridor", choices=["hormuz", "red_sea", "all"], default="all")
    p.add_argument("--start", required=True, help="YYYY-MM-DD")
    p.add_argument("--end", required=True, help="YYYY-MM-DD")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run(args.mode, args.corridor, args.start, args.end)
