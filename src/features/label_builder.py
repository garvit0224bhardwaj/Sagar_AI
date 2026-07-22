"""
SAGAR-AI :: Label Builder

Constructs per-day severity labels (0-100) for every chaos episode and chill
window in the v3 training pool. Two-part approach:

  Part 1 — Manual severity labels (used as model targets)
    Each chaos episode has a documented peak severity score anchored to
    real-world outcomes (Brent price moves, shipping disruption records).
    The curve is:
      - Flat at 10 (background noise) before the ramp-up window
      - Linear ramp from 10 -> peak over 7 days before the shock date
      - Peak = peak_score at verified shock date
      - Exponential decay from peak back toward 10 over 14 days after shock
      - Flat at 10 again once decay reaches background level
    Chill windows get a flat score of 10 (background risk is never zero).

  Part 2 — Forward volatility confirmation (NEVER a model feature)
    Compute N-day realized Brent volatility after each date.
    Flag rows where label and vol direction sharply disagree.
    This catches mislabeled rows or incorrect shock dates, not model issues.

USAGE
-----
    from src.features.label_builder import build_all_labels
    labeled = build_all_labels("data/real/manifest.json")
    # labeled["hormuz"]   -> DataFrame with risk_score, risk_binary, risk_3class
    # labeled["red_sea"]  -> same
"""

import json
import math
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.append(str(Path(__file__).resolve().parents[2]))
from src.ingestion.gdelt_ingest import truncate_to_window
from src.utils.logging_setup import get_logger

logger = get_logger("label_builder")

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# Severity metadata for every chaos episode (peak scores anchored to real outcomes)
EPISODE_SEVERITY = {
    "gulf_oman_2019": {
        "peak_score": 65,
        "evidence": "Insurance rates spiked, tankers diverted, US-Iran naval standoff",
    },
    "abqaiq_2019": {
        "peak_score": 85,
        "evidence": "Brent +14.6% on Sep 16 2019 — largest single-day spike in years",
    },
    "soleimani_2020": {
        "peak_score": 75,
        "evidence": "Brent +3% overnight, US Embassy evacuations, Iranian ballistic strikes on US bases",
    },
    "mercer_street_2021": {
        "peak_score": 60,
        "evidence": "IAEA condemnation, UK naval escort deployed, Iranian attribution confirmed",
    },
    "iran_israel_2024": {
        "peak_score": 70,
        "evidence": "Brent +1.2%, IDF confirmed intercepts of 300+ drones/missiles",
    },
    "swift_mason_2016": {
        "peak_score": 60,
        "evidence": (
            "PLACEHOLDER — confirm against verified price/shipping impact before finalizing. "
            "US destroyer targeted by anti-ship missiles; US retaliatory Tomahawk strikes."
        ),
    },
    "houthi_vlcc_2018": {
        "peak_score": 65,
        "evidence": "Saudi briefly halted Bab-el-Mandeb sailings, Brent +~2%",
    },
}

RAMP_DAYS  = 7   # linear ramp-up before shock date
DECAY_DAYS = 14  # exponential decay half-life reference (score drops 90% of excess by this day)
BACKGROUND = 10  # baseline risk score for chill / pre-ramp periods


# ─────────────────────────────────────────────────────────────────────────────
# Severity curve
# ─────────────────────────────────────────────────────────────────────────────

def severity_curve(
    dates: pd.Series,
    shock_date: str,
    peak_score: float,
    ramp_days: int = RAMP_DAYS,
    decay_days: int = DECAY_DAYS,
    background: float = BACKGROUND,
) -> pd.Series:
    """
    Compute per-day severity score for a chaos episode window.

    Parameters
    ----------
    dates       : Series of date values (date or datetime)
    shock_date  : VERIFIED shock date string (YYYY-MM-DD). Must be confirmed
                  by data_quality.py before calling this function.
    peak_score  : Severity at the shock peak (0-100).
    ramp_days   : Days of linear ramp-up before shock_date.
    decay_days  : Reference for exponential decay; score is ~90% recovered
                  (back toward background) by day decay_days after shock.
    background  : Floor score (default 10 — background risk is never zero).

    Returns
    -------
    pd.Series of float severity scores, same index as dates.
    """
    shock = pd.Timestamp(shock_date)
    dates_ts = pd.to_datetime(dates)

    # Decay constant: exp(-k * decay_days) = 0.1 => k = -ln(0.1) / decay_days
    k = -math.log(0.1) / decay_days

    scores = []
    for d in dates_ts:
        delta = (d - shock).days
        if delta < -ramp_days:
            # Before ramp-up window: flat background
            scores.append(background)
        elif -ramp_days <= delta < 0:
            # Linear ramp-up: background -> peak_score
            progress = (delta + ramp_days) / ramp_days  # 0 at ramp start, 1 at shock
            scores.append(background + (peak_score - background) * progress)
        elif delta == 0:
            # Shock day: peak
            scores.append(float(peak_score))
        else:
            # Post-shock exponential decay toward background
            excess = (peak_score - background) * math.exp(-k * delta)
            scores.append(background + excess)

    return pd.Series(scores, index=dates.index, name="risk_score")


def add_binary_labels(df: pd.DataFrame) -> pd.DataFrame:
    """
    Derive risk_binary and risk_3class from risk_score.
    risk_binary : 1 if risk_score >= 40, else 0
    risk_3class : 0=low (<30), 1=medium (30-60), 2=high (>60)
    """
    df = df.copy()
    # Binary label: 1 if risk_score >= 40 (captures ramp up & decay, not just the peak 1-2 days)
    df["risk_binary"] = (df["risk_score"] >= 40).astype(int)
    df["risk_3class"] = pd.cut(
        df["risk_score"],
        bins=[-np.inf, 30, 60, np.inf],
        labels=[0, 1, 2],
        right=False
    ).astype(int)
    return df


# ─────────────────────────────────────────────────────────────────────────────
# Build labels per episode
# ─────────────────────────────────────────────────────────────────────────────

def build_chaos_labels(daily_df: pd.DataFrame, episode_meta: dict) -> pd.DataFrame:
    """
    Apply severity_curve() to a corridor's daily GDELT aggregate for one chaos episode.

    Parameters
    ----------
    daily_df     : DataFrame with at least a 'date' column (output of aggregate_event_table)
    episode_meta : Dict from the manifest with verified shock_date and episode id.
                   MUST have 'shock_date_verified' set (not None) before calling.

    Returns
    -------
    DataFrame with risk_score, risk_binary, risk_3class added.
    """
    ep_id = episode_meta["id"]
    shock_date = episode_meta.get("shock_date_verified")
    if shock_date is None:
        raise ValueError(
            f"[{ep_id}] shock_date_verified is None. "
            "Run data_quality.py first to confirm the shock date."
        )

    severity_meta = EPISODE_SEVERITY.get(ep_id)
    if severity_meta is None:
        raise KeyError(f"No severity metadata found for episode '{ep_id}'. Add it to EPISODE_SEVERITY.")

    peak_score = severity_meta["peak_score"]
    df = daily_df.copy()
    df["date"] = pd.to_datetime(df["date"])

    # Drop any ghost SQLDATE rows via the canonical shared function
    df = truncate_to_window(df, episode_meta["pull_start"], episode_meta["pull_end"], date_col="date")
    
    df["episode_id"] = ep_id
    df["risk_score"] = severity_curve(df["date"], shock_date, peak_score)
    df = add_binary_labels(df)

    logger.info(
        f"[{ep_id}] Labels built — shock={shock_date}, peak={peak_score}, "
        f"high_risk_rows={df['risk_binary'].sum()}/{len(df)}"
    )
    return df


def build_chill_labels(daily_df: pd.DataFrame, episode_meta: dict) -> pd.DataFrame:
    """Assign flat risk_score = BACKGROUND (10) for all chill window rows."""
    df = daily_df.copy()
    df["date"] = pd.to_datetime(df["date"])

    # Drop any ghost SQLDATE rows via the canonical shared function
    df = truncate_to_window(df, episode_meta["pull_start"], episode_meta["pull_end"], date_col="date")
    
    df["episode_id"] = episode_meta["id"] + "_" + episode_meta["corridor"]
    df["risk_score"] = float(BACKGROUND)
    df = add_binary_labels(df)
    logger.info(f"[{episode_meta['id']}/{episode_meta['corridor']}] Chill labels: {len(df)} rows, all score={BACKGROUND}")
    return df


# ─────────────────────────────────────────────────────────────────────────────
# Forward volatility sanity-check (Part 2)
# ─────────────────────────────────────────────────────────────────────────────

def forward_volatility(price_path: str, n_days: int = 7) -> pd.Series:
    """
    Compute N-day forward realized Brent volatility for each date in a price file.
    THIS IS A SANITY CHECK ONLY — never returned as a model feature.

    Returns pd.Series indexed by date with annualized realized vol (%).
    """
    if not Path(price_path).exists():
        logger.warning(f"Price file not found for forward vol check: {price_path}")
        return pd.Series(dtype=float)

    prices = pd.read_csv(price_path, parse_dates=["date"])
    brent  = prices[prices["series"] == "brent_crude_usd_bbl"].copy()
    brent  = brent.sort_values("date").set_index("date")["price_usd_bbl"]
    brent_ret = brent.pct_change()

    # Forward N-day vol: std of returns over the NEXT n_days
    fwd_vol = pd.Series(index=brent.index, dtype=float)
    for i in range(len(brent) - n_days):
        idx  = brent.index[i]
        window_returns = brent_ret.iloc[i + 1 : i + 1 + n_days]
        fwd_vol.iloc[i] = window_returns.std() * 100  # as percentage
    return fwd_vol


def flag_vol_mismatches(
    label_df: pd.DataFrame,
    fwd_vol: pd.Series,
    high_label_threshold: float = 60,
    low_label_threshold: float = 30,
    vol_quantile_cutoff: float = 0.25,
) -> pd.DataFrame:
    """
    Flag rows with unexpected label/volatility disagreement for manual review.
    Does NOT auto-fix anything.

    Flags:
      - risk_score >= high_label_threshold but forward vol <= low quartile
      - risk_score <= low_label_threshold  but forward vol >= high quartile

    Returns DataFrame of flagged rows.
    """
    merged = label_df.set_index("date").join(fwd_vol.rename("fwd_vol"), how="left")
    vol = merged["fwd_vol"].dropna()
    if vol.empty:
        return pd.DataFrame()

    low_cutoff  = vol.quantile(vol_quantile_cutoff)
    high_cutoff = vol.quantile(1 - vol_quantile_cutoff)

    mask_overclaim = (merged["risk_score"] >= high_label_threshold) & (merged["fwd_vol"] <= low_cutoff)
    mask_underclaim = (merged["risk_score"] <= low_label_threshold)  & (merged["fwd_vol"] >= high_cutoff)

    flagged = merged[mask_overclaim | mask_underclaim].copy()
    flagged["flag_type"] = "overclaim"
    flagged.loc[mask_underclaim[mask_underclaim].index, "flag_type"] = "underclaim"
    return flagged.reset_index()


# ─────────────────────────────────────────────────────────────────────────────
# Top-level: build all labels from manifest
# ─────────────────────────────────────────────────────────────────────────────

def build_all_labels(manifest_path: str) -> dict:
    """
    Load manifest, apply severity labels to every chaos and chill window,
    run forward-volatility mismatch checks, and return per-corridor DataFrames.

    Parameters
    ----------
    manifest_path : Path to data/real/manifest.json

    Returns
    -------
    dict with keys 'hormuz' and 'red_sea', each a labeled DataFrame ready
    for feature_engineering.run().

    Raises
    ------
    ValueError if any chaos episode has shock_date_verified = None.
    """
    with open(manifest_path, "r") as f:
        manifest = json.load(f)

    labeled_by_corridor = {"hormuz": [], "red_sea": []}

    # ── Chaos episodes ─────────────────────────────────────────────────────
    for ep_meta in manifest.get("chaos_episodes", []):
        corridor   = ep_meta["corridor"]
        daily_path = ep_meta["gdelt_daily_path"]
        price_path = ep_meta["price_path"]

        if not Path(daily_path).exists():
            logger.warning(f"[{ep_meta['id']}] Daily GDELT file not found: {daily_path} — skipping")
            continue

        daily_df = pd.read_csv(daily_path, parse_dates=["date"])
        labeled  = build_chaos_labels(daily_df, ep_meta)
        labeled_by_corridor[corridor].append(labeled)

        # Part 2: forward vol mismatch check (sanity only)
        fwd_vol = forward_volatility(price_path)
        if not fwd_vol.empty:
            flagged = flag_vol_mismatches(labeled, fwd_vol)
            if not flagged.empty:
                logger.warning(
                    f"[{ep_meta['id']}] {len(flagged)} vol-mismatch rows flagged for review "
                    f"(label/vol direction disagrees). Check label correctness."
                )
                flag_path = Path(daily_path).parent / f"{ep_meta['id']}_vol_mismatch_flags.csv"
                flagged.to_csv(flag_path, index=False)
                logger.warning(f"  Flagged rows written to {flag_path}")

    # ── Chill windows ──────────────────────────────────────────────────────
    for cw_meta in manifest.get("chill_windows", []):
        corridor   = cw_meta["corridor"]
        daily_path = cw_meta["gdelt_daily_path"]

        if not Path(daily_path).exists():
            logger.warning(f"[{cw_meta['id']}/{corridor}] Daily GDELT file not found — skipping")
            continue

        if cw_meta.get("chill_qualified") == "DISQUALIFIED":
            logger.warning(f"[{cw_meta['id']}/{corridor}] Marked DISQUALIFIED by data_quality.py — skipping")
            continue

        daily_df = pd.read_csv(daily_path, parse_dates=["date"])
        labeled  = build_chill_labels(daily_df, cw_meta)
        labeled_by_corridor[corridor].append(labeled)

    # ── Concatenate per corridor ───────────────────────────────────────────
    result = {}
    for corridor, frames in labeled_by_corridor.items():
        if not frames:
            logger.warning(f"[{corridor}] No labeled data — check manifest and GDELT files")
            continue
        combined = pd.concat(frames, ignore_index=True)
        combined = combined.sort_values("date").reset_index(drop=True)
        n_chaos = combined[combined["risk_binary"] == 1]["episode_id"].nunique()
        n_chill = combined[combined["risk_score"] <= 15]["episode_id"].nunique()
        logger.info(
            f"[{corridor}] Combined: {len(combined)} rows | "
            f"high-risk rows={combined['risk_binary'].sum()} | "
            f"chaos episodes={n_chaos} | chill windows={n_chill}"
        )
        result[corridor] = combined

    return result


if __name__ == "__main__":
    import sys
    manifest = sys.argv[1] if len(sys.argv) > 1 else "data/real/manifest.json"
    labeled  = build_all_labels(manifest)
    for corridor, df in labeled.items():
        print(f"\n{corridor}: {len(df)} rows, high_risk={df['risk_binary'].sum()}")
        print(df[["date", "episode_id", "risk_score", "risk_binary"]].head(10).to_string(index=False))
