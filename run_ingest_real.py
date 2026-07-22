"""
SAGAR-AI :: Real-Data Ingestion Orchestrator

Pulls real GDELT Event table data (mode=event, gives GoldsteinScale) and
real Brent price data for every window in the v3 training plan.

IMPORTANT DESIGN NOTES
-----------------------
1. All output goes to data/real/ (separate from data/processed/ which holds
   synthetic/sample data). This lets you compare real vs synthetic runs.
2. GDELT event-table bulk CSVs are ~50-100 MB/day uncompressed. To keep peak
   memory manageable, each window is pulled in 1-month sub-batches, then
   concatenated and aggregated once. Progress is shown per batch.
3. Chill windows are pulled TWICE — once per corridor — because the same
   calendar month produces different event counts through different actor
   and keyword filters. They are NOT a shared/reusable pull.
4. Shock dates below are PROVISIONAL. data_quality.py will verify them
   against the actual pulled data before any label is committed.
5. Holdout windows are pulled now (so data_quality.py can sanity-check them)
   but are written to data/real/holdout/ and are NEVER passed to training.

USAGE
-----
    python run_ingest_real.py               # pull everything
    python run_ingest_real.py --skip-gdelt  # price data only (if GDELT already done)
    python run_ingest_real.py --episode gulf_oman_2019  # single episode re-pull
"""

import argparse
import calendar
import json
import sys
import time
from datetime import datetime, date, timedelta
from pathlib import Path

import pandas as pd

sys.path.append(str(Path(__file__).resolve().parents[0]))
from src.utils.logging_setup import get_logger
from src.ingestion.gdelt_ingest import (
    load_corridor_config,
    pull_event_table,
    aggregate_event_table,
)
from src.ingestion.price_ingest import fetch_brent, load_indian_crude_basket_manual

logger = get_logger("run_ingest_real")

PROJECT_ROOT = Path(__file__).resolve().parent
REAL_DIR     = PROJECT_ROOT / "data" / "real"
GDELT_DIR    = REAL_DIR / "gdelt"
PRICE_DIR    = REAL_DIR / "prices"
HOLDOUT_DIR  = REAL_DIR / "holdout"


# ─────────────────────────────────────────────────────────────────────────────
# Episode manifests (v3 LOCKED)
# ─────────────────────────────────────────────────────────────────────────────

CHAOS_EPISODES = [
    # (id, corridor, pull_start, pull_end, provisional_shock_date)
    # Provisional dates MUST be verified by data_quality.py before labeling.
    ("gulf_oman_2019",     "hormuz",  "2019-04-01", "2019-07-31", "2019-06-13"),
    ("abqaiq_2019",        "hormuz",  "2019-08-01", "2019-10-31", "2019-09-14"),
    ("soleimani_2020",     "hormuz",  "2019-12-01", "2020-02-28", "2020-01-03"),
    ("mercer_street_2021", "hormuz",  "2021-06-01", "2021-09-30", "2021-07-29"),
    ("iran_israel_2024",   "hormuz",  "2024-03-01", "2024-05-31", "2024-04-13"),
    # Red Sea episodes — shock dates are LEAST CERTAIN; verify in DQ step
    ("swift_mason_2016",   "red_sea", "2016-09-01", "2016-11-15", "2016-10-09"),
    ("houthi_vlcc_2018",   "red_sea", "2018-06-01", "2018-08-31", "2018-07-25"),
]

# Chill windows: each will be pulled through BOTH corridor filters independently.
CHILL_WINDOWS = [
    # (id, pull_start, pull_end)
    ("chill_2016_06", "2016-06-01", "2016-06-30"),
    ("chill_2017_09", "2017-09-01", "2017-09-30"),
    ("chill_2018_04", "2018-04-01", "2018-04-30"),
    ("chill_2020_06", "2020-06-01", "2020-06-30"),
    ("chill_2023_07", "2023-07-01", "2023-07-31"),
    ("chill_2025_08", "2025-08-01", "2025-08-31"),
]

# Holdout windows: pulled for DQ reference only, never used in training.
HOLDOUT_WINDOWS = [
    # (id, corridor, pull_start, pull_end)
    ("red_sea_houthi_2023", "red_sea", "2023-10-01", "2024-03-31"),
    ("iran_standoff_2025",  "hormuz",  "2025-01-15", "2025-04-30"),
    ("hormuz_shutdown_2026","hormuz",  "2026-04-01", "2026-07-07"),
]


# ─────────────────────────────────────────────────────────────────────────────
# Monthly batching helpers
# ─────────────────────────────────────────────────────────────────────────────

def month_ranges(start_str: str, end_str: str) -> list:
    """Split a date range into (start, end) monthly sub-ranges (inclusive)."""
    start = datetime.strptime(start_str, "%Y-%m-%d").date()
    end   = datetime.strptime(end_str,   "%Y-%m-%d").date()
    ranges = []
    cur_year, cur_month = start.year, start.month
    while True:
        if cur_year > end.year or (cur_year == end.year and cur_month > end.month):
            break
        first_day = date(cur_year, cur_month, 1)
        last_day  = date(cur_year, cur_month, calendar.monthrange(cur_year, cur_month)[1])
        m_start = max(first_day, start)
        m_end   = min(last_day,  end)
        ranges.append((m_start.strftime("%Y-%m-%d"), m_end.strftime("%Y-%m-%d")))
        cur_month += 1
        if cur_month > 12:
            cur_month = 1
            cur_year += 1
    return ranges


# ─────────────────────────────────────────────────────────────────────────────
# GDELT pull with monthly batching
# ─────────────────────────────────────────────────────────────────────────────

def pull_event_window_batched(
    corridor: str,
    start: str,
    end: str,
    episode_id: str,
    cfg: dict,
    raw_dir: Path,
    daily_dir: Path,
    delay_between_batches: float = 5.0,
) -> tuple:
    """
    Pull GDELT event table in monthly sub-batches to keep peak memory low.
    Returns (raw_df, daily_df). Writes both to disk.

    Parameters
    ----------
    corridor  : 'hormuz' or 'red_sea'
    start/end : YYYY-MM-DD strings for the full window
    episode_id: used for output filenames
    cfg       : loaded corridors.json config dict
    raw_dir   : directory for raw CSV output
    daily_dir : directory for daily-aggregate CSV output
    delay_between_batches : seconds to sleep between GDELT API calls
    """
    batches = month_ranges(start, end)
    logger.info(f"[{episode_id}/{corridor}] Pulling {len(batches)} monthly batch(es): {start} -> {end}")

    all_raw = []
    for i, (b_start, b_end) in enumerate(batches, 1):
        logger.info(f"[{episode_id}/{corridor}] Batch {i}/{len(batches)}: {b_start} -> {b_end}")
        try:
            raw_batch = pull_event_table(corridor, b_start, b_end, cfg)
            if not raw_batch.empty:
                all_raw.append(raw_batch)
                logger.info(f"  -> {len(raw_batch)} events")
            else:
                logger.warning(f"  -> 0 events returned for this batch")
        except Exception as exc:
            logger.error(f"  -> FAILED: {exc}")
        if i < len(batches):
            time.sleep(delay_between_batches)

    if not all_raw:
        logger.warning(f"[{episode_id}/{corridor}] No events returned for any batch. Check config.")
        return pd.DataFrame(), pd.DataFrame()

    raw_df = pd.concat(all_raw, ignore_index=True)
    # De-duplicate GLOBALEVENTID (same event can appear in overlapping batches)
    if "GLOBALEVENTID" in raw_df.columns:
        raw_df = raw_df.drop_duplicates(subset=["GLOBALEVENTID"])

    daily_df = aggregate_event_table(raw_df, pull_start=start, pull_end=end)

    # Write to disk
    raw_dir.mkdir(parents=True, exist_ok=True)
    daily_dir.mkdir(parents=True, exist_ok=True)
    raw_path   = raw_dir   / f"{episode_id}_{corridor}_raw.csv"
    daily_path = daily_dir / f"{episode_id}_{corridor}_daily.csv"
    raw_df.to_csv(raw_path, index=False)
    daily_df.to_csv(daily_path, index=False)
    logger.info(f"[{episode_id}/{corridor}] Written: {len(raw_df)} raw rows, {len(daily_df)} daily rows")
    return raw_df, daily_df


# ─────────────────────────────────────────────────────────────────────────────
# Price pull
# ─────────────────────────────────────────────────────────────────────────────

def pull_price_window(start: str, end: str, episode_id: str, price_dir: Path) -> pd.DataFrame:
    """
    Fetch Brent price data and Indian crude basket (manual CSV or synthetic proxy).
    Returns combined long-format DataFrame (date, price_usd_bbl, series).
    Writes to price_dir/{episode_id}_prices.csv.
    """
    price_dir.mkdir(parents=True, exist_ok=True)

    brent_df = fetch_brent(start, end)
    if brent_df.empty:
        logger.warning(f"[{episode_id}] No Brent data returned for {start}->{end}")
        return pd.DataFrame()

    # Build long-format combined price series
    brent_long = brent_df[["date", "close", "series"]].rename(columns={"close": "price_usd_bbl"})

    # Indian basket: try manual CSV first (best) then fallback to Brent - $1.50 proxy
    basket_df = load_indian_crude_basket_manual()
    if not basket_df.empty and "price_usd_bbl" in basket_df.columns:
        basket_df["date"] = pd.to_datetime(basket_df["date"])
        # Filter to the relevant date range
        basket_df = basket_df[
            (basket_df["date"] >= start) & (basket_df["date"] <= end)
        ].copy()

    if basket_df.empty:
        logger.info(f"[{episode_id}] No manual basket data for this range — using Brent-$1.50 proxy")
        basket_long = brent_long.copy()
        basket_long["price_usd_bbl"] = basket_long["price_usd_bbl"] - 1.50
        basket_long["series"] = "indian_crude_basket_usd_bbl"
    else:
        basket_long = basket_df[["date", "price_usd_bbl", "series"]]

    combined = pd.concat([brent_long, basket_long], ignore_index=True)
    combined["date"] = pd.to_datetime(combined["date"])
    combined = combined.sort_values("date").reset_index(drop=True)

    out_path = price_dir / f"{episode_id}_prices.csv"
    combined.to_csv(out_path, index=False)
    logger.info(f"[{episode_id}] Price data written: {len(combined)} rows -> {out_path}")
    return combined


# ─────────────────────────────────────────────────────────────────────────────
# Manifest writer
# ─────────────────────────────────────────────────────────────────────────────

def write_manifest(
    chaos_results: list,
    chill_results: list,
    holdout_results: list,
    out_path: Path,
):
    """
    Write data/real/manifest.json with all episode metadata.
    Provisional shock dates are flagged as unverified until data_quality.py confirms.
    """
    manifest = {
        "_note": (
            "Provisional shock dates must be verified by data_quality.py before "
            "any label is committed. Files under holdout/ are NEVER used in training."
        ),
        "chaos_episodes": chaos_results,
        "chill_windows": chill_results,
        "holdout_windows": holdout_results,
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, default=str)
    logger.info(f"Manifest written: {out_path}")


# ─────────────────────────────────────────────────────────────────────────────
# Pull summary table
# ─────────────────────────────────────────────────────────────────────────────

def print_summary(chaos_results, chill_results, holdout_results):
    logger.info("\n" + "=" * 72)
    logger.info("INGESTION SUMMARY")
    logger.info("=" * 72)
    logger.info(f"{'Episode / Window':<35} {'Corridor':<10} {'GDELT rows':>10} {'Price rows':>10}")
    logger.info("-" * 72)
    for r in chaos_results:
        logger.info(
            f"[CHAOS] {r['id']:<28} {r['corridor']:<10} "
            f"{r.get('gdelt_rows', 'ERR'):>10} {r.get('price_rows', 'ERR'):>10}"
        )
    for r in chill_results:
        logger.info(
            f"[CHILL] {r['id']+'_'+r['corridor']:<28} {r['corridor']:<10} "
            f"{r.get('gdelt_rows', 'ERR'):>10} {r.get('price_rows', 'ERR'):>10}"
        )
    for r in holdout_results:
        logger.info(
            f"[HOLD ] {r['id']:<28} {r['corridor']:<10} "
            f"{r.get('gdelt_rows', 'ERR'):>10} {r.get('price_rows', 'ERR'):>10}"
        )
    logger.info("=" * 72)
    logger.info("Next step: python src/features/data_quality.py")
    logger.info("=" * 72 + "\n")


# ─────────────────────────────────────────────────────────────────────────────
# Main orchestrator
# ─────────────────────────────────────────────────────────────────────────────

def main(skip_gdelt: bool = False, only_episode: str = None):
    cfg = load_corridor_config()
    REAL_DIR.mkdir(parents=True, exist_ok=True)

    chaos_results   = []
    chill_results   = []
    holdout_results = []

    # ── 1. Chaos episodes ──────────────────────────────────────────────────
    for (ep_id, corridor, start, end, shock_date_provisional) in CHAOS_EPISODES:
        if only_episode and ep_id != only_episode:
            continue
        logger.info(f"\n>>> CHAOS: {ep_id} | corridor={corridor} | {start}->{end}")

        result = {
            "id": ep_id,
            "type": "chaos",
            "corridor": corridor,
            "pull_start": start,
            "pull_end": end,
            "shock_date_provisional": shock_date_provisional,
            "shock_date_verified": None,
            "gdelt_daily_path": str(GDELT_DIR / f"{ep_id}_{corridor}_daily.csv"),
            "gdelt_raw_path":   str(GDELT_DIR / f"{ep_id}_{corridor}_raw.csv"),
            "price_path":       str(PRICE_DIR / f"{ep_id}_prices.csv"),
        }

        if not skip_gdelt:
            raw_df, daily_df = pull_event_window_batched(
                corridor, start, end, ep_id, cfg, GDELT_DIR, GDELT_DIR
            )
            result["gdelt_rows"] = len(daily_df)
        else:
            p = Path(result["gdelt_daily_path"])
            result["gdelt_rows"] = len(pd.read_csv(p)) if p.exists() else 0

        price_df = pull_price_window(start, end, ep_id, PRICE_DIR)
        result["price_rows"] = len(price_df)
        chaos_results.append(result)

    # ── 2. Chill windows (pulled TWICE — once per corridor) ────────────────
    for (cw_id, start, end) in CHILL_WINDOWS:
        if only_episode and cw_id != only_episode:
            continue
        for corridor in ["hormuz", "red_sea"]:
            logger.info(f"\n>>> CHILL: {cw_id} | corridor={corridor} | {start}->{end}")

            result = {
                "id": cw_id,
                "type": "chill",
                "corridor": corridor,
                "pull_start": start,
                "pull_end": end,
                "chill_qualified": None,  # filled in by data_quality.py
                "gdelt_daily_path": str(GDELT_DIR / f"{cw_id}_{corridor}_daily.csv"),
                "gdelt_raw_path":   str(GDELT_DIR / f"{cw_id}_{corridor}_raw.csv"),
                "price_path":       str(PRICE_DIR / f"{cw_id}_prices.csv"),
            }

            if not skip_gdelt:
                raw_df, daily_df = pull_event_window_batched(
                    corridor, start, end, cw_id, cfg, GDELT_DIR, GDELT_DIR
                )
                result["gdelt_rows"] = len(daily_df)
            else:
                p = Path(result["gdelt_daily_path"])
                result["gdelt_rows"] = len(pd.read_csv(p)) if p.exists() else 0

            # Price pull only once per chill window (same prices regardless of corridor)
            price_path = PRICE_DIR / f"{cw_id}_prices.csv"
            if not price_path.exists():
                price_df = pull_price_window(start, end, cw_id, PRICE_DIR)
                result["price_rows"] = len(price_df)
            else:
                result["price_rows"] = len(pd.read_csv(price_path))

            chill_results.append(result)

    # ── 3. Holdout windows ─────────────────────────────────────────────────
    for (ho_id, corridor, start, end) in HOLDOUT_WINDOWS:
        if only_episode and ho_id != only_episode:
            continue
        logger.info(f"\n>>> HOLDOUT: {ho_id} | corridor={corridor} | {start}->{end}")

        result = {
            "id": ho_id,
            "type": "holdout",
            "corridor": corridor,
            "pull_start": start,
            "pull_end": end,
            "gdelt_daily_path": str(HOLDOUT_DIR / f"{ho_id}_{corridor}_daily.csv"),
            "gdelt_raw_path":   str(HOLDOUT_DIR / f"{ho_id}_{corridor}_raw.csv"),
            "price_path":       str(HOLDOUT_DIR / f"{ho_id}_prices.csv"),
        }

        if not skip_gdelt:
            raw_df, daily_df = pull_event_window_batched(
                corridor, start, end, ho_id, cfg, HOLDOUT_DIR, HOLDOUT_DIR
            )
            result["gdelt_rows"] = len(daily_df)
        else:
            p = Path(result["gdelt_daily_path"])
            result["gdelt_rows"] = len(pd.read_csv(p)) if p.exists() else 0

        price_df = pull_price_window(start, end, ho_id, HOLDOUT_DIR)
        result["price_rows"] = len(price_df)
        holdout_results.append(result)

    # ── 4. Write manifest ──────────────────────────────────────────────────
    write_manifest(
        chaos_results, chill_results, holdout_results,
        out_path=REAL_DIR / "manifest.json",
    )

    print_summary(chaos_results, chill_results, holdout_results)


def parse_args():
    p = argparse.ArgumentParser(description="SAGAR-AI real data ingestion orchestrator")
    p.add_argument("--skip-gdelt", action="store_true",
                   help="Skip GDELT pulls (use existing files), only re-pull prices and rewrite manifest.")
    p.add_argument("--episode", default=None,
                   help="Pull only a single episode by id (e.g. gulf_oman_2019). For debugging.")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    main(skip_gdelt=args.skip_gdelt, only_episode=args.episode)
