"""
SAGAR-AI :: Step 3 Runner — Feature Engineering + Risk Model Training + Backtest

End-to-end script that executes all of Step 3 in sequence:

  Normal mode (default):
    1. Feature engineering on real GDELT + price data (from data/real/)
    2. Train XGBoost + LightGBM + Logistic Regression per corridor via LOEO CV
    3. Run synthetic PRD Section 10 demo backtest (for demo compatibility)
    4. Print LOEO summary + SHAP info

  Final-eval mode (--final-eval):
    ONLY evaluate each corridor's trained model against its held-out real window.
    Does NOT retrain. Does NOT touch training data.
    This flag is the only way to trigger holdout evaluation.

USAGE
-----
    python run_step3.py                     # LOEO training on real data
    python run_step3.py --no-backtest       # skip synthetic demo backtest
    python run_step3.py --no-plots          # skip matplotlib (headless)
    python run_step3.py --corridor hormuz   # one corridor only
    python run_step3.py --final-eval        # holdout evaluation only (run AFTER training)

All outputs land in:
    data/real/                - real ingested data + manifest
    models/                   - trained model .pkl files
    models/reports/           - LOEO reports, SHAP plots, calibration plots,
                                backtest charts, final_eval_summary.csv
"""
import argparse
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))

from src.utils.logging_setup import get_logger
from src.models.risk_model import run as train_models, CORRIDORS
from src.models.backtest import run as run_demo_backtest, run_final_eval

logger = get_logger("run_step3")

PROJECT_ROOT = Path(__file__).resolve().parent


def main():
    p = argparse.ArgumentParser(description="SAGAR-AI Step 3: Risk Model Training + Evaluation")
    p.add_argument("--final-eval", action="store_true",
                   help="Run holdout evaluation only (does NOT retrain). "
                        "Requires models/*.pkl to already exist from a training run.")
    p.add_argument("--no-backtest", action="store_true",
                   help="Skip the synthetic PRD demo backtest")
    p.add_argument("--no-plots",    action="store_true",
                   help="Skip matplotlib/SHAP plots (headless environments)")
    p.add_argument("--corridor",    choices=CORRIDORS + ["all"], default="all")
    args = p.parse_args()

    corridors  = CORRIDORS if args.corridor == "all" else [args.corridor]
    make_plots = not args.no_plots

    logger.info("=" * 60)
    logger.info("SAGAR-AI :: Step 3")
    logger.info("=" * 60)

    # ── Final-eval mode: evaluate holdout, no retraining ─────────────────────
    if args.final_eval:
        logger.info("\n[FINAL-EVAL MODE]")
        logger.info("Evaluating trained models against held-out real data windows.")
        logger.info("This does NOT retrain anything.")
        logger.info("Holdout events are evaluated exactly once — right here, right now.\n")
        try:
            summary = run_final_eval(make_plots=make_plots)
        except Exception as e:
            logger.error(f"Final evaluation failed: {e}")
            raise
        logger.info("\n" + "=" * 60)
        logger.info("Final evaluation complete.")
        logger.info("  Results : models/reports/final_eval_summary.csv")
        logger.info("  Plots   : models/reports/{corridor}_{episode}_calibration.png")
        logger.info("            models/reports/backtest_{episode}.png")
        logger.info("=" * 60)
        return

    # ── Normal training mode ──────────────────────────────────────────────────
    logger.info("\n[TRAINING MODE] Loading real labeled data and running LOEO training...")

    # Build labeled data from real manifest
    labeled_data = {}
    manifest_path = PROJECT_ROOT / "data" / "real" / "manifest.json"

    if manifest_path.exists():
        try:
            from src.features.label_builder import build_all_labels
            logger.info("[1/3] Building labels from real data manifest...")
            labeled_data = build_all_labels(str(manifest_path))

            if not labeled_data:
                logger.error(
                    "No labeled data returned. Check:\n"
                    "  1. run_ingest_real.py completed successfully\n"
                    "  2. src/features/data_quality.py passed\n"
                    "  3. manifest.json has shock_date_verified set for all chaos episodes"
                )
                raise RuntimeError("No labeled data available for training")

        except Exception as e:
            logger.error(f"Label building failed: {e}")
            raise
    else:
        logger.error(
            f"Real manifest not found at {manifest_path}.\n"
            "Run these steps first:\n"
            "  1. python run_ingest_real.py\n"
            "  2. python src/features/data_quality.py  (review output)\n"
            "  3. python run_step3.py"
        )
        raise FileNotFoundError(f"Manifest not found: {manifest_path}")

    # ── Feature engineering (runs on top of labeled data) ────────────────────
    logger.info("\n[2/3] Feature engineering + LOEO model training...")
    # Load all prices — chaos episodes + chill windows.
    # NOTE: key is "chaos_episodes" NOT "episodes". "episodes" silently returns []
    # and causes every price feature to be NaN → zero variance → dropped.
    import json
    with open("data/real/manifest.json") as f:
        manifest = json.load(f)
    price_dfs = []
    for ep in manifest.get("chaos_episodes", []) + manifest.get("chill_windows", []):
        price_path = ep.get("price_path", "")
        if not price_path:
            continue
        try:
            pdf = pd.read_csv(price_path, parse_dates=["date"])
            price_dfs.append(pdf)
        except Exception as e:
            logger.warning(f"Could not load price file {price_path}: {e}")
    if price_dfs:
        all_prices_long = pd.concat(price_dfs).drop_duplicates(subset=["date", "series"]).sort_values("date")
        brent_rows = all_prices_long[all_prices_long["series"] == "brent_crude_usd_bbl"]
        logger.info(f"Loaded {len(all_prices_long)} total price rows (long) across {len(price_dfs)} episode files")
        logger.info(f"  Brent rows: {len(brent_rows)}, date range: {brent_rows['date'].min().date()} to {brent_rows['date'].max().date()}")

        # Pivot long → wide: compute_price_features() expects brent_close + basket_price columns.
        # The episode CSVs are long-format (series, price_usd_bbl). Without this pivot,
        # compute_price_features silently produces NaN for every price feature.
        brent  = (all_prices_long[all_prices_long["series"] == "brent_crude_usd_bbl"]
                  [["date", "price_usd_bbl"]].rename(columns={"price_usd_bbl": "brent_close"}))
        basket = (all_prices_long[all_prices_long["series"] == "indian_crude_basket_usd_bbl"]
                  [["date", "price_usd_bbl"]].rename(columns={"price_usd_bbl": "basket_price"}))
        all_prices_df = (brent.merge(basket, on="date", how="outer")
                         .sort_values("date").reset_index(drop=True))
        all_prices_df["date"] = pd.to_datetime(all_prices_df["date"])
        logger.info(f"  Pivoted to wide format: {len(all_prices_df)} rows, "
                    f"brent_close nulls={all_prices_df['brent_close'].isna().sum()}, "
                    f"basket_price nulls={all_prices_df['basket_price'].isna().sum()}")
    else:
        all_prices_df = None
        logger.error("PRICE DATA EMPTY — check manifest 'chaos_episodes' key and price_path fields")


    try:
        from src.features.feature_engineering import run as build_features
        feat_labeled = {}
        for corridor, labeled_df in labeled_data.items():
            if corridor not in corridors:
                continue
            try:
                feat_df = build_features([corridor], labeled_df=labeled_df, price_df=all_prices_df)
                if isinstance(feat_df, dict) and corridor in feat_df:
                    feat_labeled[corridor] = feat_df[corridor]
                elif isinstance(feat_df, pd.DataFrame):
                    feat_labeled[corridor] = feat_df
                else:
                    feat_labeled[corridor] = labeled_df
                    logger.warning(f"[{corridor}] Using labeled_df directly (feature_engineering integration pending)")
            except Exception as fe_err:
                logger.warning(f"[{corridor}] feature_engineering.run() error: {fe_err}. Using labeled_df directly.")
                feat_labeled[corridor] = labeled_df
    except ImportError:
        feat_labeled = labeled_data
        logger.warning("feature_engineering.run() not importable — using label data directly")

    results = train_models(corridors, labeled_data=feat_labeled, make_plots=make_plots)

    # ── Print LOEO summary ────────────────────────────────────────────────────
    logger.info("\n[3/3] LOEO Training Summary")
    logger.info("=" * 60)
    for corridor, r in results.items():
        loeo = r.get("loeo_df")
        primary = r.get("primary_model", "?")
        if loeo is not None and not loeo.empty:
            print(f"\n{'-'*60}")
            print(f"  Corridor: {corridor.upper()} | Primary model: {primary}")
            print(f"  LOEO folds: {len(loeo)}")
            if corridor == "red_sea":
                print("  ** RED SEA: 2-fold LOEO only. CV evidence is near-minimal. **")
            print(f"  Mean XGB  RMSE  : {loeo['xgb_rmse'].mean():.3f} +/- {loeo['xgb_rmse'].std():.3f}")
            print(f"  Mean LGBM RMSE  : {loeo['lgbm_rmse'].mean():.3f} +/- {loeo['lgbm_rmse'].std():.3f}")
            print(f"  Mean XGB  PR-AUC: {loeo['xgb_pr_auc'].mean():.3f}")
            print(f"  Mean XGB  F1    : {loeo['xgb_f1'].mean():.3f}")
            print(f"  Mean LR   F1    : {loeo['lr_f1'].mean():.3f}")

        fi = r.get("fi_df")
        if fi is not None and not fi.empty:
            print(f"\n  Top 10 XGBoost features:")
            for _, row in fi.head(10).iterrows():
                print(f"    {row['feature']:<45s} {row['importance_pct']:5.2f}%")

        coef = r.get("coef_df")
        if coef is not None and not coef.empty:
            print(f"\n  Top 10 LogReg coefficients:")
            for _, row in coef.head(10).iterrows():
                direction = "risk UP  " if row["coefficient"] > 0 else "risk DOWN"
                print(f"    {row['feature']:<45s} {row['coefficient']:+.4f} ({direction})")

    # ── Synthetic demo backtest ───────────────────────────────────────────────
    if not args.no_backtest:
        logger.info("\nRunning synthetic PRD Section 10 demo backtest...")
        try:
            from src.features.backtest_data_gen import generate_all as gen_backtest_data
            gen_backtest_data()
            run_demo_backtest()
        except Exception as e:
            logger.warning(f"Demo backtest failed (non-critical): {e}")
    else:
        logger.info("Synthetic demo backtest skipped (--no-backtest)")

    logger.info("\n" + "=" * 60)
    logger.info("Step 3 (Training) complete. Output locations:")
    logger.info("  Labeled data  : data/real/")
    logger.info("  Trained models: models/*.pkl + models/*_model_meta.json")
    logger.info("  LOEO reports  : models/reports/{corridor}_report.txt")
    logger.info("  LOEO CSV      : models/reports/{corridor}_loeo_summary.csv")
    logger.info("  SHAP plots    : models/reports/{corridor}_shap_summary.png")
    logger.info("")
    logger.info("Next step (holdout evaluation):")
    logger.info("  python run_step3.py --final-eval")
    logger.info("=" * 60)


if __name__ == "__main__":
    import pandas as pd
    main()
