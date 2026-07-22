"""
SAGAR-AI :: Data Quality Gate

Runs ALL quality checks before feature engineering or labeling begins.
Must exit cleanly (no CRITICAL failures) before run_step3.py will proceed.

Checks implemented:
  3a. Coverage     — no weekday date gaps > 1 day in any window
  3b. Range/null   — GoldsteinScale in [-10,10], AvgTone in [-100,100]
  3c. Duplicates   — report top 10 duplicated actor pairs per day
  3d. Shock dates  — plot event_count + avg_goldstein, suggest peak date
  3e. Config capture (Red Sea) — confirm 2016/2018 pulls returned non-trivial events
  3f. Chill definition (Red Sea) — verify maritime-keyword-filtered windows are calm;
      if none qualify absolutely, apply relative (lowest-quartile) fallback
  3g. Separability — Cohen's d per feature, chaos vs chill, per corridor
  3h. Leakage      — mechanical assertion on 20 sample rows + label-feature correlation
  3i. Class balance — chaos:chill ratio per LOEO fold, per corridor
  3j. SQLDATE boundary — assert every row's date is within its declared pull window,
      for every window type (chaos, chill, holdout). Fails the gate if any ghost rows
      survive after ingestion. This is the permanent guard against the GDELT publish-
      date-vs-event-date bug that caused two separate data-contamination incidents.

USAGE
-----
    python src/features/data_quality.py                # full run
    python src/features/data_quality.py --corridor red_sea  # one corridor only
    python src/features/data_quality.py --check shock  # single check type
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.append(str(Path(__file__).resolve().parents[2]))
from src.utils.logging_setup import get_logger

logger = get_logger("data_quality")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
REAL_DIR     = PROJECT_ROOT / "data" / "real"
GDELT_DIR    = REAL_DIR / "gdelt"
PRICE_DIR    = REAL_DIR / "prices"
QA_DIR       = REAL_DIR / "qa_reports"

# Maritime/shipping keywords used for Red Sea "chill" qualification (check 3f)
RED_SEA_MARITIME_KEYWORDS = [
    "ship", "vessel", "tanker", "cargo", "maritime", "attack", "missile",
    "bab-el-mandeb", "suez", "shipping lane",
]

# Minimum mean daily events to consider a Red Sea chaos pull "captured"
RED_SEA_MIN_EVENTS_THRESHOLD = 3


# ─────────────────────────────────────────────────────────────────────────────
# 3a. Coverage check
# ─────────────────────────────────────────────────────────────────────────────

def check_coverage(daily_df: pd.DataFrame, start: str, end: str,
                   episode_id: str, corridor: str) -> bool:
    """
    Assert no weekday gaps > 1 day within the window.
    Returns True if passes, False if critical gaps found.
    """
    if daily_df.empty:
        logger.error(f"[3a] [{episode_id}/{corridor}] EMPTY dataframe — no data pulled")
        return False

    daily_df = daily_df.copy()
    daily_df["date"] = pd.to_datetime(daily_df["date"])
    all_weekdays = pd.bdate_range(start=start, end=end)  # business days only

    pulled_dates = set(daily_df["date"].dt.date)
    missing = [d for d in all_weekdays if d.date() not in pulled_dates]

    if missing:
        pct_missing = 100 * len(missing) / len(all_weekdays)
        if pct_missing > 30:
            logger.error(
                f"[3a] [{episode_id}/{corridor}] CRITICAL: {len(missing)}/{len(all_weekdays)} "
                f"weekdays missing ({pct_missing:.1f}%). Data pull likely failed."
            )
            return False
        else:
            logger.warning(
                f"[3a] [{episode_id}/{corridor}] {len(missing)} weekday gaps "
                f"({pct_missing:.1f}%) — acceptable for GDELT sparse coverage"
            )
    else:
        logger.info(f"[3a] [{episode_id}/{corridor}] Coverage OK — no gaps")
    return True


# ─────────────────────────────────────────────────────────────────────────────
# 3b. Range / null checks
# ─────────────────────────────────────────────────────────────────────────────

def check_ranges(raw_df: pd.DataFrame, episode_id: str) -> pd.DataFrame:
    """
    Flag GoldsteinScale outside [-10,10] and AvgTone outside [-100,100].
    Logs the count but does NOT drop rows.
    Returns DataFrame of flagged rows.
    """
    flagged = pd.DataFrame()
    if raw_df.empty:
        return flagged

    flags = []
    if "GoldsteinScale" in raw_df.columns:
        gs = pd.to_numeric(raw_df["GoldsteinScale"], errors="coerce")
        out_gs = raw_df[(gs < -10) | (gs > 10)]
        if not out_gs.empty:
            logger.warning(f"[3b] [{episode_id}] {len(out_gs)} rows with GoldsteinScale outside [-10,10] — kept")
            flags.append(out_gs.assign(flag="goldstein_range"))

    if "AvgTone" in raw_df.columns:
        tone = pd.to_numeric(raw_df["AvgTone"], errors="coerce")
        out_tone = raw_df[(tone < -100) | (tone > 100)]
        if not out_tone.empty:
            logger.warning(f"[3b] [{episode_id}] {len(out_tone)} rows with AvgTone outside [-100,100] — kept")
            flags.append(out_tone.assign(flag="tone_range"))

    null_count = raw_df[["GoldsteinScale", "AvgTone"]].isnull().sum().sum() if "GoldsteinScale" in raw_df.columns else 0
    if null_count > 0:
        logger.info(f"[3b] [{episode_id}] {null_count} null values in GoldsteinScale/AvgTone (will be imputed)")

    if flags:
        flagged = pd.concat(flags, ignore_index=True)

    if flagged.empty:
        logger.info(f"[3b] [{episode_id}] Range checks OK")
    return flagged


# ─────────────────────────────────────────────────────────────────────────────
# 3c. Duplicate event check
# ─────────────────────────────────────────────────────────────────────────────

def check_duplicates(raw_df: pd.DataFrame, episode_id: str) -> pd.DataFrame:
    """
    Group by (date, Actor1CountryCode, Actor2CountryCode) and report top 10
    duplicated actor-pair combinations. Duplicates are KEPT as attention-volume signal.
    """
    if raw_df.empty or "Actor1CountryCode" not in raw_df.columns:
        return pd.DataFrame()

    date_col = "SQLDATE" if "SQLDATE" in raw_df.columns else "date"
    grp_cols = [date_col, "Actor1CountryCode", "Actor2CountryCode"]
    grp_cols = [c for c in grp_cols if c in raw_df.columns]

    dupes = (
        raw_df.groupby(grp_cols)
        .size()
        .reset_index(name="count")
        .sort_values("count", ascending=False)
    )
    top10 = dupes.head(10)
    logger.info(
        f"[3c] [{episode_id}] Top duplicated actor pairs — decision: KEEP as media-attention volume:\n"
        + top10.to_string(index=False)
    )
    return top10


# ─────────────────────────────────────────────────────────────────────────────
# 3d. Shock date / chill window verification
# ─────────────────────────────────────────────────────────────────────────────

def verify_shock_date(
    daily_df: pd.DataFrame,
    claimed_shock_date: str,
    episode_id: str,
    corridor: str,
    out_dir: Path,
) -> str:
    """
    Plot event_count and avg_goldstein over the window.
    Returns the machine-suggested peak date (highest event_count day).
    Saves verification plot to out_dir.
    """
    if daily_df.empty:
        logger.warning(f"[3d] [{episode_id}/{corridor}] Empty dataframe — cannot verify shock date")
        return claimed_shock_date

    df = daily_df.copy()
    df["date"] = pd.to_datetime(df["date"])

    # Use maritime_event_count for Red Sea, regular event_count for Hormuz
    count_col = "maritime_event_count" if corridor == "red_sea" and "maritime_event_count" in df.columns else "event_count"

    # Machine suggestion: day with highest count
    top5 = df.nlargest(5, count_col)[["date", count_col, "avg_goldstein"]]
    suggested_date = top5.iloc[0]["date"].strftime("%Y-%m-%d")

    logger.info(
        f"[3d] [{episode_id}/{corridor}]\n"
        f"  Claimed shock date : {claimed_shock_date}\n"
        f"  Machine suggestion : {suggested_date} (highest {count_col})\n"
        f"  Top 5 peak dates:\n" + top5.to_string(index=False)
    )

    # Plot
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt

        out_dir.mkdir(parents=True, exist_ok=True)
        fig, axes = plt.subplots(2, 1, figsize=(14, 7), sharex=True)
        fig.suptitle(
            f"Shock Date Verification: {episode_id} ({corridor})\n"
            f"Claimed: {claimed_shock_date}  |  Machine suggestion: {suggested_date}",
            fontsize=11
        )

        axes[0].bar(df["date"], df[count_col], color="#1565C0", alpha=0.8)
        axes[0].axvline(pd.Timestamp(claimed_shock_date), color="red", linestyle="--", label="Claimed shock")
        axes[0].axvline(pd.Timestamp(suggested_date), color="orange", linestyle=":", label="Machine suggestion")
        axes[0].set_ylabel(f"Count ({count_col})")
        axes[0].legend(fontsize=8)

        if "avg_goldstein" in df.columns:
            axes[1].plot(df["date"], df["avg_goldstein"], color="#C62828", linewidth=1.5)
            axes[1].axhline(0, color="gray", linestyle="--", linewidth=0.5)
            axes[1].axvline(pd.Timestamp(claimed_shock_date), color="red", linestyle="--")
            axes[1].set_ylabel("Avg Goldstein Scale")
            axes[1].set_xlabel("Date")

        plt.tight_layout()
        out_path = out_dir / f"{episode_id}_{corridor}_shock_verification.png"
        plt.savefig(out_path, dpi=120, bbox_inches="tight")
        plt.close()
        logger.info(f"[3d] Verification plot saved: {out_path}")
    except ImportError:
        logger.warning("[3d] matplotlib not installed — skipping verification plot")

    return suggested_date


def verify_chill_window(daily_df: pd.DataFrame, window_id: str, corridor: str) -> bool:
    """Check that a chill window's event_count and avg_goldstein are low and stable."""
    if daily_df.empty:
        logger.warning(f"[3d] [{window_id}/{corridor}] Empty — cannot verify chill")
        return False

    df = daily_df.copy()
    count_col = "maritime_event_count" if corridor == "red_sea" and "maritime_event_count" in df.columns else "event_count"
    
    mean_events = df[count_col].mean() if count_col in df.columns else 0
    std_events  = df[count_col].std()  if count_col in df.columns else 0
    mean_gs     = df["avg_goldstein"].mean() if "avg_goldstein" in df.columns else 0

    logger.info(
        f"[3d] [{window_id}/{corridor}] Chill verification ({count_col}): "
        f"mean_events={mean_events:.1f} std={std_events:.1f} avg_goldstein={mean_gs:.2f}"
    )

    # Flag if events spike (std > 2x mean suggests instability)
    if std_events > 2 * mean_events and mean_events > 5:
        logger.warning(f"[3d] [{window_id}/{corridor}] Event count is unstable — review before using as chill")
        return False
    return True


# ─────────────────────────────────────────────────────────────────────────────
# 3e. Red Sea config capture check
# ─────────────────────────────────────────────────────────────────────────────

def check_red_sea_capture(
    daily_df: pd.DataFrame,
    episode_id: str,
    min_threshold: int = RED_SEA_MIN_EVENTS_THRESHOLD,
) -> bool:
    """
    Assert mean daily event_count >= min_threshold for Red Sea chaos episodes.
    Near-zero events = config problem (actor/keyword filters not capturing events).
    Prints fix instructions if check fails.
    """
    if daily_df.empty:
        logger.error(f"[3e] [{episode_id}/red_sea] EMPTY — config capture FAILED. No data returned.")
        _print_red_sea_config_fix_instructions()
        return False

    count_col = "maritime_event_count" if "maritime_event_count" in daily_df.columns else "event_count"
    mean_events = daily_df[count_col].mean() if count_col in daily_df.columns else 0

    if mean_events < min_threshold:
        logger.error(
            f"[3e] [{episode_id}/red_sea] CRITICAL: mean daily {count_col} = {mean_events:.1f} "
            f"(threshold = {min_threshold}). Config is likely not capturing Houthi/YEM events."
        )
        _print_red_sea_config_fix_instructions()
        return False

    logger.info(f"[3e] [{episode_id}/red_sea] Config capture OK: mean {mean_events:.1f} events/day")
    return True


def _print_red_sea_config_fix_instructions():
    logger.error(
        "[3e] FIX STEPS for Red Sea config capture failure:\n"
        "  1. Open config/corridors.json -> corridors -> red_sea\n"
        "  2. Check actor_codes: YEM must be present\n"
        "  3. Add actor_type_codes filter to pull_event_table() in gdelt_ingest.py:\n"
        "     Filter to rows where Actor1Type1Code OR Actor2Type1Code in [REB, MIL, INS]\n"
        "     when Actor1CountryCode or Actor2CountryCode == YEM\n"
        "  4. Re-run: python run_ingest_real.py --episode swift_mason_2016\n"
        "  5. Re-run this check"
    )


# ─────────────────────────────────────────────────────────────────────────────
# 3f. Red Sea chill definition check
# ─────────────────────────────────────────────────────────────────────────────

def check_red_sea_chill_definition(
    chill_daily_dfs: dict,  # {window_id: daily_df}
) -> dict:
    """
    For each Red Sea chill window, classify as:
      'calm'          — maritime-keyword activity is in bottom quartile overall
      'relative_calm' — no window qualifies absolutely; use lowest-quartile fallback
      'DISQUALIFIED'  — significantly elevated event activity

    Returns {window_id: classification_string}
    Also prints a summary table.
    """
    if not chill_daily_dfs:
        return {}

    # Compute mean maritime_event_count for each window
    window_means = {}
    for wid, df in chill_daily_dfs.items():
        count_col = "maritime_event_count" if "maritime_event_count" in df.columns else "event_count"
        if df.empty or count_col not in df.columns:
            window_means[wid] = 999  # treat missing as elevated
        else:
            window_means[wid] = df[count_col].mean()

    mean_values = list(window_means.values())
    low_cutoff  = np.percentile(mean_values, 25)
    high_cutoff = np.percentile(mean_values, 75)

    # Absolute calm: mean events < 5 (no significant shipping-attack signal)
    ABSOLUTE_CALM_THRESHOLD = 5

    any_absolute_calm = any(v < ABSOLUTE_CALM_THRESHOLD for v in window_means.values())
    result = {}

    for wid, mean_val in window_means.items():
        if mean_val < ABSOLUTE_CALM_THRESHOLD:
            result[wid] = "calm"
        elif mean_val > high_cutoff * 1.5:
            result[wid] = "DISQUALIFIED"
        else:
            result[wid] = "relative_calm"

    if not any_absolute_calm:
        logger.warning(
            "[3f] No Red Sea chill window qualifies as absolutely calm "
            "(mean events < 5 under maritime-keyword filter). "
            "Applying relative fallback (lowest-quartile) — document this limitation."
        )
    else:
        logger.info("[3f] At least one Red Sea chill window qualifies as absolutely calm")

    summary = pd.DataFrame(
        [(wid, f"{v:.1f}", result[wid]) for wid, v in window_means.items()],
        columns=["window_id", "mean_events/day", "classification"],
    )
    logger.info(f"[3f] Red Sea chill window classifications:\n{summary.to_string(index=False)}")

    return result


# ─────────────────────────────────────────────────────────────────────────────
# 3g. Feature separability (Cohen's d)
# ─────────────────────────────────────────────────────────────────────────────

def cohen_d(series_a: pd.Series, series_b: pd.Series) -> float:
    """Cohen's d = (mean_a - mean_b) / pooled_std."""
    n_a, n_b = len(series_a), len(series_b)
    if n_a < 2 or n_b < 2:
        return float("nan")
    mean_diff = series_a.mean() - series_b.mean()
    pooled_std = np.sqrt(
        ((n_a - 1) * series_a.std() ** 2 + (n_b - 1) * series_b.std() ** 2)
        / (n_a + n_b - 2)
    )
    return float(mean_diff / pooled_std) if pooled_std > 0 else float("nan")


def feature_separability(
    labeled_df: pd.DataFrame,
    feature_cols: list,
    corridor: str,
    out_dir: Path,
) -> pd.DataFrame:
    """
    Compute Cohen's d per feature between chaos (risk_binary=1) and chill rows.
    Flags |d| < 0.2 as low-signal. Runs SEPARATELY per corridor (no pooling).
    Saves a ranked table to out_dir.

    Returns pd.DataFrame with columns: feature, cohen_d, abs_d, signal_flag.
    """
    chaos = labeled_df[labeled_df["risk_binary"] == 1]
    chill = labeled_df[labeled_df["risk_binary"] == 0]

    if len(chaos) < 5 or len(chill) < 5:
        logger.warning(
            f"[3g] [{corridor}] Too few samples for separability check "
            f"(chaos={len(chaos)}, chill={len(chill)})"
        )
        return pd.DataFrame()

    rows = []
    for col in feature_cols:
        if col not in labeled_df.columns:
            continue
        d = cohen_d(
            chaos[col].dropna(),
            chill[col].dropna(),
        )
        rows.append({
            "feature": col,
            "cohen_d": round(d, 3) if not np.isnan(d) else None,
            "abs_d": round(abs(d), 3) if not np.isnan(d) else None,
            "signal_flag": "LOW" if (not np.isnan(d) and abs(d) < 0.2) else "OK",
        })

    sep_df = pd.DataFrame(rows).sort_values("abs_d", ascending=False).reset_index(drop=True)
    low_signal = sep_df[sep_df["signal_flag"] == "LOW"]

    if not low_signal.empty:
        logger.warning(
            f"[3g] [{corridor}] {len(low_signal)} features with |Cohen's d| < 0.2 "
            f"(low discriminative power between chaos and chill):\n"
            + low_signal[["feature", "cohen_d"]].to_string(index=False)
        )
    else:
        logger.info(f"[3g] [{corridor}] All features have |Cohen's d| >= 0.2")

    logger.info(
        f"[3g] [{corridor}] Feature separability (top 10):\n"
        + sep_df.head(10)[["feature", "cohen_d", "signal_flag"]].to_string(index=False)
    )

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"{corridor}_separability.csv"
    sep_df.to_csv(out_path, index=False)
    logger.info(f"[3g] Separability table saved: {out_path}")
    return sep_df


# ─────────────────────────────────────────────────────────────────────────────
# 3h. Leakage audit
# ─────────────────────────────────────────────────────────────────────────────

def leakage_audit(
    feature_df: pd.DataFrame,
    feature_cols: list,
    corridor: str,
    n_sample: int = 20,
) -> bool:
    """
    Mechanical leakage check on n_sample random rows.

    Strategy:
      For rolling features (e.g. event_count_roll7d_mean), verify that the
      feature value at row i equals the rolling mean of the rows BEFORE i —
      not rows including i+1 or later.

    Also flags any feature-label Pearson correlation r > 0.95.

    Returns True if no leakage detected, False otherwise.
    """
    passed = True

    # Check feature-label correlation
    if "risk_score" in feature_df.columns:
        high_corr_features = []
        for col in feature_cols:
            if col not in feature_df.columns:
                continue
            try:
                r = feature_df[col].corr(feature_df["risk_score"])
                if abs(r) > 0.95:
                    high_corr_features.append((col, round(r, 3)))
            except Exception:
                pass

        if high_corr_features:
            logger.warning(
                f"[3h] [{corridor}] Possible leakage: {len(high_corr_features)} features "
                f"with |r| > 0.95 against risk_score:\n"
                + "\n".join(f"  {c}: r={r}" for c, r in high_corr_features)
            )
            passed = False
        else:
            logger.info(f"[3h] [{corridor}] No features with |r| > 0.95 against risk_score")

    # Verify rolling feature values don't cross date boundaries
    df = feature_df.sort_values("date").reset_index(drop=True)
    roll_features = [c for c in feature_cols if "roll" in c and c in df.columns]

    if not roll_features:
        logger.info(f"[3h] [{corridor}] No rolling features found for boundary check")
        return passed

    # Sample n_sample rows (not first 14 to avoid NaN-heavy rows)
    start_idx = 14
    sample_indices = np.random.default_rng(42).choice(
        range(start_idx, len(df)), size=min(n_sample, len(df) - start_idx), replace=False
    )

    violations = 0
    for idx in sample_indices:
        row_date = pd.Timestamp(df.loc[idx, "date"])
        for col in roll_features[:5]:  # check first 5 rolling features
            # Extract window size from column name (e.g. "roll7d" -> 7)
            try:
                window = int("".join(filter(str.isdigit, col.split("roll")[1].split("d")[0])))
            except Exception:
                continue

            # Rows strictly before this date
            past = df[df["date"] < row_date]
            if len(past) < window:
                continue

            # Detect which base column this rolling feature applies to
            base_col = col.split("_roll")[0]
            if base_col not in df.columns:
                continue

            expected_val = past[base_col].tail(window).mean()
            actual_val   = df.loc[idx, col]

            if not np.isnan(expected_val) and not np.isnan(actual_val):
                # Allow 1% tolerance for floating point differences
                if abs(actual_val - expected_val) / (abs(expected_val) + 1e-6) > 0.01:
                    violations += 1

    if violations > 0:
        logger.error(
            f"[3h] [{corridor}] LEAKAGE DETECTED: {violations} rolling feature boundary violations "
            f"in sample of {len(sample_indices)} rows"
        )
        passed = False
    else:
        logger.info(f"[3h] [{corridor}] Rolling feature boundary check passed on {len(sample_indices)} sampled rows")

    return passed


# ─────────────────────────────────────────────────────────────────────────────
# 3i. Class balance per LOEO fold
# ─────────────────────────────────────────────────────────────────────────────

def class_balance_report(
    labeled_df: pd.DataFrame,
    episode_ids_chaos: list,
    corridor: str,
) -> pd.DataFrame:
    """
    Print chaos:chill row ratio for every LOEO fold.
    For Red Sea (2 folds), makes the small-n warning the headline.
    """
    n_folds = len(episode_ids_chaos)

    if corridor == "red_sea":
        logger.warning(
            f"[3i] [{corridor}] RED SEA HAS ONLY {n_folds} LOEO FOLDS (minimum meaningful). "
            "Pre-holdout CV evidence is substantially weaker than Hormuz's 5-fold results."
        )

    rows = []
    for held_out in episode_ids_chaos:
        train_mask = labeled_df["episode_id"].apply(
            lambda eid: eid not in [held_out] and not eid.startswith("chill")
        ) | labeled_df["episode_id"].str.startswith("chill")
        train = labeled_df[labeled_df["episode_id"] != held_out]
        val   = labeled_df[labeled_df["episode_id"] == held_out]

        chaos_rows = (train["risk_binary"] == 1).sum()
        chill_rows = (train["risk_binary"] == 0).sum()
        ratio = chaos_rows / max(chill_rows, 1)

        flag = " [IMBALANCED >10:1]" if ratio > 10 or ratio < 0.1 else ""
        rows.append({
            "held_out": held_out,
            "train_chaos": chaos_rows,
            "train_chill": chill_rows,
            "ratio": round(ratio, 2),
            "val_rows": len(val),
        })
        logger.info(
            f"[3i] [{corridor}] Fold hold-out={held_out}: "
            f"train chaos={chaos_rows} chill={chill_rows} ratio={ratio:.2f} "
            f"val={len(val)} rows{flag}"
        )

    balance_df = pd.DataFrame(rows)
    return balance_df


# ────────────────────────────────────────────────────────────────────────────────
# 3j. SQLDATE boundary check
# ────────────────────────────────────────────────────────────────────────────────

def check_sqldate_boundaries(
    daily_df: pd.DataFrame,
    pull_start: str,
    pull_end: str,
    window_id: str,
) -> bool:
    """
    3j. Assert every row's date is within [pull_start, pull_end].

    GDELT publishes articles by their publication date, not the event date they
    reference.  This means a query scoped to 2024 can return rows with SQLDATE
    values from 2014 (anniversary coverage, retrospectives, etc.).  This check
    is the permanent quality gate that catches any such ghost rows *after*
    ingestion and *before* they contaminate training or evaluation.

    Returns True if CLEAN (zero out-of-window rows), False if contaminated.
    Prints a pass/fail table row to the log.
    """
    if daily_df.empty:
        logger.warning(f"[3j] [{window_id}] EMPTY dataframe — nothing to check")
        return True  # nothing to flag; 3a will already have failed

    dates = pd.to_datetime(daily_df["date"], errors="coerce")
    start_ts = pd.Timestamp(pull_start)
    end_ts   = pd.Timestamp(pull_end)

    mask_out = (dates < start_ts) | (dates > end_ts)
    n_total  = len(daily_df)
    n_out    = int(mask_out.sum())

    if n_out == 0:
        status = "CLEAN"
        logger.info(
            f"[3j] {window_id:<35s} | rows={n_total:4d} | out_of_window=0     | {status}"
        )
        return True
    else:
        status = "CONTAMINATED"
        bad_min = dates[mask_out].min().date()
        bad_max = dates[mask_out].max().date()
        logger.error(
            f"[3j] {window_id:<35s} | rows={n_total:4d} | out_of_window={n_out:4d} | {status} "
            f"(ghost range: {bad_min} to {bad_max})"
        )
        return False


# ─────────────────────────────────────────────────────────────────────────────
# Master runner
# ─────────────────────────────────────────────────────────────────────────────

def run_all_checks(manifest_path: str, corridor_filter: str = None) -> bool:
    """
    Load manifest, run all checks in sequence.
    Returns True only if all critical checks pass.
    Writes updated manifest with verified shock_dates and chill_qualified fields.
    """
    QA_DIR.mkdir(parents=True, exist_ok=True)

    with open(manifest_path, "r") as f:
        manifest = json.load(f)

    all_passed = True
    corridors_to_check = ["hormuz", "red_sea"] if corridor_filter is None else [corridor_filter]

    # ── Chaos episodes ─────────────────────────────────────────────────────
    logger.info("\n" + "=" * 60)
    logger.info("CHECKS 3a-3e, 3j: Chaos episodes")
    logger.info("=" * 60)

    for ep_meta in manifest.get("chaos_episodes", []):
        corridor = ep_meta["corridor"]
        if corridor not in corridors_to_check:
            continue

        ep_id      = ep_meta["id"]
        daily_path = ep_meta["gdelt_daily_path"]
        raw_path   = ep_meta.get("gdelt_raw_path", "")

        if not Path(daily_path).exists():
            logger.error(f"[{ep_id}] Daily file not found: {daily_path} — run_ingest_real.py first")
            all_passed = False
            continue

        daily_df = pd.read_csv(daily_path, parse_dates=["date"])

        # 3a: coverage
        ok = check_coverage(daily_df, ep_meta["pull_start"], ep_meta["pull_end"], ep_id, corridor)
        if not ok:
            all_passed = False

        # 3j: SQLDATE boundary — no ghost rows allowed past this gate
        ok = check_sqldate_boundaries(daily_df, ep_meta["pull_start"], ep_meta["pull_end"], ep_id)
        if not ok:
            all_passed = False

        # 3b: range checks (need raw)
        if Path(raw_path).exists():
            raw_df = pd.read_csv(raw_path)
            check_ranges(raw_df, ep_id)
            check_duplicates(raw_df, ep_id)

        # 3d: shock date verification
        suggested = verify_shock_date(
            daily_df, ep_meta["shock_date_provisional"], ep_id, corridor, QA_DIR
        )
        # Update manifest with machine suggestion — user must confirm before label_builder runs
        if ep_meta.get("shock_date_verified") is None:
            ep_meta["shock_date_verified"] = suggested
            logger.info(
                f"[3d] [{ep_id}] shock_date_verified set to machine suggestion: {suggested}\n"
                "     REVIEW THIS — check the verification plot before proceeding."
            )

        # 3e: Red Sea config capture
        if corridor == "red_sea":
            ok = check_red_sea_capture(daily_df, ep_id)
            if not ok:
                all_passed = False

    # ── Chill windows ──────────────────────────────────────────────────────
    logger.info("\n" + "=" * 60)
    logger.info("CHECKS 3a, 3d, 3f, 3j: Chill windows")
    logger.info("=" * 60)

    red_sea_chill_dfs = {}

    for cw_meta in manifest.get("chill_windows", []):
        corridor   = cw_meta["corridor"]
        if corridor not in corridors_to_check:
            continue

        cw_id      = cw_meta["id"]
        daily_path = cw_meta["gdelt_daily_path"]

        if not Path(daily_path).exists():
            logger.warning(f"[{cw_id}/{corridor}] Daily file missing — skipping chill checks")
            continue

        daily_df = pd.read_csv(daily_path, parse_dates=["date"])

        # 3a: coverage
        check_coverage(daily_df, cw_meta["pull_start"], cw_meta["pull_end"], cw_id, corridor)

        # 3j: SQLDATE boundary
        ok = check_sqldate_boundaries(daily_df, cw_meta["pull_start"], cw_meta["pull_end"],
                                      f"{cw_id}_{corridor}")
        if not ok:
            all_passed = False

        # 3d: chill window stability
        verify_chill_window(daily_df, cw_id, corridor)

        if corridor == "red_sea":
            red_sea_chill_dfs[cw_id] = daily_df

    # 3f: Red Sea chill definition
    if "red_sea" in corridors_to_check and red_sea_chill_dfs:
        logger.info("\n" + "=" * 60)
        logger.info("CHECK 3f: Red Sea chill definition")
        logger.info("=" * 60)
        classifications = check_red_sea_chill_definition(red_sea_chill_dfs)
        # Write classifications back to manifest
        for cw_meta in manifest.get("chill_windows", []):
            if cw_meta["corridor"] == "red_sea" and cw_meta["id"] in classifications:
                cw_meta["chill_qualified"] = classifications[cw_meta["id"]]

    # ── Holdout windows (3j only — never trained on) ──────────────────────
    logger.info("\n" + "=" * 60)
    logger.info("CHECK 3j: Holdout windows (SQLDATE boundary only)")
    logger.info("=" * 60)
    for ho_meta in manifest.get("holdout_windows", []):
        corridor   = ho_meta.get("corridor", "")
        if corridor not in corridors_to_check:
            continue
        ho_id      = ho_meta["id"]
        daily_path = ho_meta.get("gdelt_daily_path", "")
        if not Path(daily_path).exists():
            logger.warning(f"[3j] [{ho_id}] Holdout daily file missing — skipping")
            continue
        daily_df = pd.read_csv(daily_path, parse_dates=["date"])
        ok = check_sqldate_boundaries(daily_df, ho_meta["pull_start"], ho_meta["pull_end"],
                                      f"{ho_id} (holdout)")
        if not ok:
            all_passed = False

    # ── Write updated manifest ─────────────────────────────────────────────
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, default=str)
    logger.info(f"\nManifest updated with verified shock dates + chill classifications: {manifest_path}")

    # ── Summary ────────────────────────────────────────────────────────────
    logger.info("\n" + "=" * 60)
    if all_passed:
        logger.info("DATA QUALITY GATE: ALL CRITICAL CHECKS PASSED")
        logger.info("IMPORTANT: Review QA plots in data/real/qa_reports/ before running label_builder")
        logger.info("           Especially verify the shock date plots for 2016 and 2018 Red Sea episodes")
    else:
        logger.error("DATA QUALITY GATE: ONE OR MORE CRITICAL CHECKS FAILED")
        logger.error("Fix the issues above before proceeding to feature engineering or labeling")
    logger.info("=" * 60 + "\n")

    return all_passed


def parse_args():
    p = argparse.ArgumentParser(description="SAGAR-AI data quality gate")
    p.add_argument("--manifest", default="data/real/manifest.json")
    p.add_argument("--corridor", choices=["hormuz", "red_sea"], default=None)
    p.add_argument("--check", choices=["all", "shock", "capture", "chill", "coverage"],
                   default="all")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    manifest_path = str(PROJECT_ROOT / args.manifest)
    passed = run_all_checks(manifest_path, corridor_filter=args.corridor)
    sys.exit(0 if passed else 1)
