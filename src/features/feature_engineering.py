"""
SAGAR-AI :: Module 2 — Feature Engineering Pipeline

Loads GDELT daily event aggregates + crude price data and computes rolling-window
features per corridor for the risk scoring model.

Rolling windows (daily granularity):
  - 3-day  : short-term spike detection (72-hour proxy)
  - 7-day  : week-level escalation trend
  - 14-day : fortnight — catches slower-building crises

Feature families per window
----------------------------
  GDELT-side:
    * event_count_rollNd_{mean,sum,std}    — volume of conflict-coded events
    * goldstein_rollNd_{mean,std}          — Goldstein conflict score (more negative = more conflict)
    * goldstein_rollNd_min                 — worst single day in the window
    * tone_rollNd_{mean,std}               — article tone (corroborates Goldstein)
    * escalation_vel_rollNd_{mean,std}     — rate of Goldstein decline (d/d)

  Price-side:
    * brent_return_rollNd                  — cumulative Brent % return over window
    * brent_vol_rollNd                     — rolling std of daily Brent returns (realised vol)
    * basket_return_rollNd                 — same for Indian crude basket
    * basket_vol_rollNd
    * brent_basket_spread_mean_rollNd      — Brent minus basket spread (widens under stress)

  Point-in-time (no window):
    * brent_close                          — latest Brent close (USD/bbl)
    * basket_price                         — latest Indian basket price
    * day_of_week                          — 0=Mon … 6=Sun (weekend gaps affect GDELT coverage)

Data sources
------------
  Priority 1 — real processed data: data/processed/
      gdelt: <corridor>_events_daily_*.csv or <corridor>_docapi_daily_*.csv
      prices: prices_combined_*.csv
  Priority 2 — sample/mock data: data/sample_outputs/
      gdelt: gdelt_{corridor}_daily_sample.csv
      prices: prices_combined_sample.csv

USAGE
-----
    python src/features/feature_engineering.py
    python src/features/feature_engineering.py --corridor hormuz
    python src/features/feature_engineering.py --sample   # force sample data

OUTPUT
------
    data/processed/features/{corridor}_features.csv
"""
import argparse
import sys
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd

sys.path.append(str(Path(__file__).resolve().parents[2]))
from src.utils.logging_setup import get_logger

logger = get_logger("feature_engineering")

PROJECT_ROOT  = Path(__file__).resolve().parents[2]
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
SAMPLE_DIR    = PROJECT_ROOT / "data" / "sample_outputs"
FEATURES_DIR  = PROCESSED_DIR / "features"

CORRIDORS     = ["hormuz", "red_sea"]
ROLL_WINDOWS  = [3, 7, 14]          # days


# ─────────────────────────────────────────────────────────────────────────────
# Data loaders
# ─────────────────────────────────────────────────────────────────────────────

def _latest_file(directory: Path, pattern: str) -> Optional[Path]:
    """Return the most recently modified file matching a glob, or None."""
    candidates = sorted(directory.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0] if candidates else None


def load_gdelt_daily(corridor: str, force_sample: bool = False) -> pd.DataFrame:
    """
    Load GDELT daily aggregate for a corridor.
    Tries real processed data first; falls back to sample data.
    Returns DataFrame with columns: date, corridor, event_count, avg_goldstein,
    avg_tone, escalation_velocity.
    """
    df = pd.DataFrame()

    if not force_sample:
        # Try event-table aggregates (has Goldstein) first, then docapi
        for kind in ("events_daily", "docapi_daily"):
            path = _latest_file(PROCESSED_DIR, f"{corridor}_{kind}_*.csv")
            if path:
                logger.info(f"[{corridor}] Loading real GDELT daily from {path.name}")
                df = pd.read_csv(path, parse_dates=["date"])
                break

    if df.empty:
        sample_path = SAMPLE_DIR / f"gdelt_{corridor}_daily_sample.csv"
        if sample_path.exists():
            logger.info(f"[{corridor}] Using sample GDELT daily data ({sample_path.name})")
            df = pd.read_csv(sample_path, parse_dates=["date"])
        else:
            raise FileNotFoundError(
                f"No GDELT daily data for corridor '{corridor}'. "
                f"Run gdelt_ingest.py first, or regenerate sample data with mock_data_generator.py."
            )

    # Normalise column names: docapi uses 'article_count' instead of 'event_count'
    if "article_count" in df.columns and "event_count" not in df.columns:
        df = df.rename(columns={"article_count": "event_count"})

    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)
    return df


def load_prices(price_df: pd.DataFrame = None, force_sample: bool = False) -> pd.DataFrame:
    """
    Load combined price series (Brent + Indian basket).
    Returns wide-format DataFrame: date, brent_close, basket_price.
    """
    df = pd.DataFrame()

    if price_df is not None:
        logger.info("Using provided price_df")
        df = price_df.copy()
    elif not force_sample:
        path = _latest_file(PROCESSED_DIR, "prices_combined_*.csv")
        if path:
            logger.info(f"Loading real price data from {path.name}")
            df = pd.read_csv(path, parse_dates=["date"])

    if df.empty:
        sample_path = SAMPLE_DIR / "prices_combined_sample.csv"
        if sample_path.exists():
            logger.info(f"Using sample price data ({sample_path.name})")
            df = pd.read_csv(sample_path, parse_dates=["date"])
        else:
            raise FileNotFoundError("No price data found. Run price_ingest.py or mock_data_generator.py.")

    # Pivot long → wide
    brent = (
        df[df["series"] == "brent_crude_usd_bbl"][["date", "price_usd_bbl"]]
        .rename(columns={"price_usd_bbl": "brent_close"})
    )
    basket = (
        df[df["series"] == "indian_crude_basket_usd_bbl"][["date", "price_usd_bbl"]]
        .rename(columns={"price_usd_bbl": "basket_price"})
    )
    wide = brent.merge(basket, on="date", how="outer").sort_values("date").reset_index(drop=True)
    wide["date"] = pd.to_datetime(wide["date"])
    return wide


# ─────────────────────────────────────────────────────────────────────────────
# Feature computation
# ─────────────────────────────────────────────────────────────────────────────

def _rolling(series: pd.Series, window: int, func: str, min_periods: int = 1, dates: pd.Series = None) -> pd.Series:
    """Thin wrapper for a rolling aggregation; respects date gaps if provided."""
    if dates is not None:
        diffs = pd.to_datetime(dates).diff()
        gaps = (diffs > pd.Timedelta(days=2)) | (diffs < pd.Timedelta(days=0))
        group_ids = gaps.cumsum()
        r = series.groupby(group_ids, group_keys=False).rolling(window=window, min_periods=min_periods)
        res = getattr(r, func)()
        if isinstance(res.index, pd.MultiIndex):
            res = res.reset_index(level=0, drop=True)
        return res
    r = series.rolling(window=window, min_periods=min_periods)
    return getattr(r, func)()


def compute_gdelt_features(df: pd.DataFrame) -> pd.DataFrame:
    """Compute rolling GDELT features in-place and return the enriched DataFrame."""
    df = df.copy()
    dates = df["date"]

    # Fill NaN escalation_velocity (first row after diff()) with 0
    if "escalation_velocity" in df.columns:
        df["escalation_velocity"] = df["escalation_velocity"].fillna(0)
    else:
        df["escalation_velocity"] = 0.0

    if "avg_tone" not in df.columns:
        df["avg_tone"] = np.nan

    for w in ROLL_WINDOWS:
        tag = f"roll{w}d"

        # Event count
        df[f"event_count_{tag}_mean"] = _rolling(df["event_count"], w, "mean", dates=dates)
        df[f"event_count_{tag}_sum"]  = _rolling(df["event_count"], w, "sum", dates=dates)
        df[f"event_count_{tag}_std"]  = _rolling(df["event_count"], w, "std", dates=dates).fillna(0)

        # Goldstein score (more negative = more conflict)
        df[f"goldstein_{tag}_mean"] = _rolling(df["avg_goldstein"], w, "mean", dates=dates)
        df[f"goldstein_{tag}_std"]  = _rolling(df["avg_goldstein"], w, "std", dates=dates).fillna(0)
        df[f"goldstein_{tag}_min"]  = _rolling(df["avg_goldstein"], w, "min", dates=dates)

        # Tone
        df[f"tone_{tag}_mean"] = _rolling(df["avg_tone"], w, "mean", dates=dates)
        df[f"tone_{tag}_std"]  = _rolling(df["avg_tone"], w, "std", dates=dates).fillna(0)

        # Escalation velocity
        df[f"esc_vel_{tag}_mean"] = _rolling(df["escalation_velocity"], w, "mean", dates=dates)
        df[f"esc_vel_{tag}_std"]  = _rolling(df["escalation_velocity"], w, "std", dates=dates).fillna(0)

    return df


def compute_price_features(price_df: pd.DataFrame) -> pd.DataFrame:
    """Compute rolling price features and return enriched price DataFrame."""
    df = price_df.copy()
    dates = df["date"]

    # Daily log returns
    df["brent_return_1d"]  = df["brent_close"].pct_change()
    df["basket_return_1d"] = df["basket_price"].pct_change()
    df["brent_basket_spread"] = df["brent_close"] - df["basket_price"]

    for w in ROLL_WINDOWS:
        tag = f"roll{w}d"

        # Cumulative return over window (approx as sum of daily log returns × 100)
        df[f"brent_return_{tag}"]  = _rolling(df["brent_return_1d"], w, "sum", dates=dates) * 100
        df[f"basket_return_{tag}"] = _rolling(df["basket_return_1d"], w, "sum", dates=dates) * 100

        # Realised volatility = rolling std of daily returns
        df[f"brent_vol_{tag}"]  = _rolling(df["brent_return_1d"], w, "std", dates=dates).fillna(0) * 100
        df[f"basket_vol_{tag}"] = _rolling(df["basket_return_1d"], w, "std", dates=dates).fillna(0) * 100

        # Spread mean
        df[f"brent_basket_spread_{tag}_mean"] = _rolling(df["brent_basket_spread"], w, "mean", dates=dates)

    return df


def build_feature_matrix(corridor: str, gdelt_df: pd.DataFrame = None, price_df: pd.DataFrame = None, force_sample: bool = False) -> pd.DataFrame:
    """
    Full pipeline: load → compute features → merge → add point-in-time features.
    Returns one DataFrame with all features, indexed by date.
    """
    if gdelt_df is None:
        gdelt_df  = load_gdelt_daily(corridor, force_sample=force_sample)
        
    if price_df is None:
        price_df  = load_prices(force_sample=force_sample)
    else:
        # If passed manually, still need to pivot it!
        price_df = load_prices(price_df=price_df, force_sample=force_sample)
        
    price_feats = compute_price_features(price_df)

    # Only keep the date overlap
    gdelt_df["date"] = pd.to_datetime(gdelt_df["date"])
    price_df["date"] = pd.to_datetime(price_df["date"])

    # Compute feature groups
    gdelt_feats  = compute_gdelt_features(gdelt_df)
    price_feats  = compute_price_features(price_df)

    # Merge on date (left join: GDELT is the spine)
    price_cols_to_merge = ["date"] + [c for c in price_feats.columns if c.startswith(("brent_", "basket_"))]
    merged = gdelt_feats.merge(
        price_feats[price_cols_to_merge],
        on="date",
        how="left",
    )

    # Point-in-time features
    merged["day_of_week"] = pd.to_datetime(merged["date"]).dt.dayofweek

    # Forward-fill price gaps (weekends / missing)
    price_cols = [c for c in merged.columns if c.startswith(("brent_", "basket_"))]
    merged[price_cols] = merged[price_cols].ffill()

    merged = merged.sort_values("date").reset_index(drop=True)

    logger.info(
        f"[{corridor}] Feature matrix: {len(merged)} rows × {len(merged.columns)} columns"
    )
    return merged


# ─────────────────────────────────────────────────────────────────────────────
# Label generation
# ─────────────────────────────────────────────────────────────────────────────

def compute_risk_label(df: pd.DataFrame) -> pd.DataFrame:
    """
    Compute a 0–100 composite risk score as the supervised target.

    Formula (transparent, auditable — per PRD Section 8 guidance):
      score = 0.40 * goldstein_component
            + 0.30 * event_volume_component
            + 0.20 * price_volatility_component
            + 0.10 * tone_component

    Each component is min-max scaled 0–100 WITHIN the column (percentile-based
    across the available history), so the score is relative to the observed
    data range, not an absolute value.

    The binary label (disruption=1) is score > 60.
    The 3-class label: low=0 (<30), medium=1 (30–60), high=2 (>60).

    HONEST CAVEAT (state in deck): in a real deployment, labels would come from
    confirmed disruption events (AIS vessel count drops, Lloyd's List incident
    database, etc.). Here we use a rule-based composite as a credible proxy — the
    model learns to predict this composite from the raw features, which is the
    correct proof-of-concept framing for a hackathon.
    """
    df = df.copy()

    def minmax(s: pd.Series) -> pd.Series:
        lo, hi = s.min(), s.max()
        return (s - lo) / (hi - lo + 1e-9) * 100

    # Goldstein component: more negative Goldstein → higher risk
    # Use 7-day mean as the representative window
    gold_col = "goldstein_roll7d_mean" if "goldstein_roll7d_mean" in df.columns else "avg_goldstein"
    gold_component = minmax(-df[gold_col])  # negate so higher = more risk

    # Event volume component: more events → higher risk
    count_col = "event_count_roll7d_mean" if "event_count_roll7d_mean" in df.columns else "event_count"
    volume_component = minmax(df[count_col])

    # Price volatility component: higher Brent vol → higher risk
    vol_col = "brent_vol_roll7d" if "brent_vol_roll7d" in df.columns else "brent_close"
    if vol_col == "brent_close":
        vol_series = df["brent_close"].pct_change().abs().fillna(0) * 100
    else:
        vol_series = df[vol_col].fillna(0)
    price_vol_component = minmax(vol_series)

    # Tone component: more negative tone → higher risk
    tone_col = "tone_roll7d_mean" if "tone_roll7d_mean" in df.columns else "avg_tone"
    tone_series = df[tone_col].fillna(df[tone_col].mean())
    tone_component = minmax(-tone_series)

    # Weighted composite
    df["risk_score"] = (
        0.40 * gold_component
        + 0.30 * volume_component
        + 0.20 * price_vol_component
        + 0.10 * tone_component
    ).round(2)

    # Derived labels
    df["risk_binary"] = (df["risk_score"] > 60).astype(int)
    df["risk_3class"] = pd.cut(
        df["risk_score"],
        bins=[-1, 30, 60, 101],
        labels=[0, 1, 2],  # low, medium, high
    ).astype(int)

    return df


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

def run(corridors: list, labeled_df: pd.DataFrame = None, price_df: pd.DataFrame = None, force_sample: bool = False) -> dict:
    FEATURES_DIR.mkdir(parents=True, exist_ok=True)

    results = {}
    for corridor in corridors:
        logger.info(f"Building feature matrix for corridor: {corridor}")
        try:
            feat_df = build_feature_matrix(corridor, gdelt_df=labeled_df, price_df=price_df, force_sample=force_sample)
            
            # If labeled_df is passed, it already has risk_score/risk_binary from label_builder.
            if labeled_df is None:
                feat_df = compute_risk_label(feat_df)

            out_path = FEATURES_DIR / f"{corridor}_features.csv"
            feat_df.to_csv(out_path, index=False)
            logger.info(f"[{corridor}] Features + labels written to {out_path}")
            results[corridor] = feat_df
        except Exception as exc:
            logger.error(f"[{corridor}] Feature engineering failed: {exc}")

    return results


def parse_args():
    p = argparse.ArgumentParser(description="SAGAR-AI feature engineering")
    p.add_argument("--corridor", choices=CORRIDORS + ["all"], default="all")
    p.add_argument("--sample", action="store_true", help="Force use of sample/mock data")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    corridors = CORRIDORS if args.corridor == "all" else [args.corridor]
    run(corridors, force_sample=args.sample)
