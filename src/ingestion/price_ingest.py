"""
SAGAR-AI :: Module 1 - Signal Ingestion Engine (Price side)

Pulls:
  1. Brent crude historical + current daily prices -> free, no API key, via `yfinance`
     (ticker "BZ=F", ICE Brent futures continuous contract).
  2. Indian crude basket price -> HONEST CAVEAT (read this):
     There is no free, machine-readable API for the Indian crude basket. It's
     published by PPAC (Petroleum Planning & Analysis Cell, Ministry of
     Petroleum & Natural Gas) as a daily figure on their website
     (https://www.ppac.gov.in/) and in periodic PDF reports - not a clean feed.

     This script ships two options for that series, both implemented:
       (a) `fetch_indian_crude_basket_scrape()` - attempts to scrape the
           current-value widget on the PPAC site. PPAC's page structure
           changes periodically, so treat this as best-effort and inspect
           the output before trusting it.
       (b) `load_indian_crude_basket_manual()` - reads a manually-updated CSV
           at data/raw/prices/indian_crude_basket_manual.csv (date, price_usd_bbl).
           This is the RECOMMENDED path for the hackathon: PPAC publishes the
           daily number on their homepage, it takes 10 seconds to copy into the
           CSV, and it's more reliable than scraping a page that isn't built
           for it. A starter CSV with a few illustrative rows is included -
           replace the values with real PPAC figures before you rely on them.

USAGE
-----
    python src/ingestion/price_ingest.py --start 2026-01-01 --end 2026-07-06

REQUIREMENTS
------------
    pip install -r requirements.txt

NOTE ON NETWORK ACCESS
-----------------------
Brent pull needs outbound access to Yahoo Finance's endpoints (via yfinance).
If you're behind a locked-down network, run this from your laptop instead.
"""
import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.append(str(Path(__file__).resolve().parents[2]))
from src.utils.logging_setup import get_logger

logger = get_logger("price_ingest")

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = PROJECT_ROOT / "data" / "raw" / "prices"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
MANUAL_BASKET_CSV = RAW_DIR / "indian_crude_basket_manual.csv"

BRENT_TICKER = "BZ=F"
PPAC_URL = "https://www.ppac.gov.in/"


def fetch_brent(start: str, end: str) -> pd.DataFrame:
    """Pull Brent crude daily OHLC via yfinance. Free, no API key."""
    try:
        import yfinance as yf
    except ImportError:
        logger.error("The `yfinance` package isn't installed. Run: pip install yfinance")
        raise

    logger.info(f"Pulling Brent crude ({BRENT_TICKER}) {start} -> {end}")
    df = yf.download(BRENT_TICKER, start=start, end=end, progress=False)

    if df.empty:
        logger.warning("yfinance returned no Brent data - check dates/ticker/connectivity")
        return pd.DataFrame()

    df = df.reset_index()
    # yfinance sometimes returns MultiIndex columns when multiple tickers are involved
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = [c[0] if isinstance(c, tuple) else c for c in df.columns]

    df = df.rename(columns={
        "Date": "date", "Open": "open", "High": "high",
        "Low": "low", "Close": "close", "Volume": "volume",
    })
    df["series"] = "brent_crude_usd_bbl"
    logger.info(f"Pulled {len(df)} Brent daily rows")
    return df[["date", "open", "high", "low", "close", "volume", "series"]]


def fetch_indian_crude_basket_scrape() -> pd.DataFrame:
    """
    Best-effort scrape of PPAC's current Indian crude basket price widget.
    PPAC does not offer a stable API; this targets the homepage's published
    figure and may need updating if their site layout changes.
    """
    try:
        import requests
        from bs4 import BeautifulSoup
    except ImportError:
        logger.error("Requires `requests` and `beautifulsoup4`. Run: pip install requests beautifulsoup4")
        raise

    logger.info(f"Attempting to scrape Indian crude basket price from {PPAC_URL}")
    try:
        resp = requests.get(PPAC_URL, timeout=20)
        resp.raise_for_status()
    except Exception as e:
        logger.warning(f"Could not reach PPAC site: {e}. Falling back to manual CSV.")
        return pd.DataFrame()

    soup = BeautifulSoup(resp.text, "html.parser")
    # PPAC's homepage layout changes periodically - this is a best-effort
    # extraction looking for "Indian Basket" text near a numeric value.
    # Inspect resp.text yourself and adjust the selector if this returns empty.
    candidates = soup.find_all(string=lambda s: s and "Indian Basket" in s)
    if not candidates:
        logger.warning("Couldn't locate 'Indian Basket' text on PPAC homepage - site layout may have changed.")
        return pd.DataFrame()

    logger.info(f"Found {len(candidates)} candidate text nodes mentioning 'Indian Basket' - "
                f"manual verification recommended before trusting this value.")
    # Left intentionally conservative: return the raw candidate text for manual
    # inspection rather than guessing at a numeric parse that could be wrong.
    return pd.DataFrame({"raw_candidate_text": [str(c).strip() for c in candidates]})


def load_indian_crude_basket_manual() -> pd.DataFrame:
    """Reads the manually-maintained Indian crude basket CSV (recommended path)."""
    if not MANUAL_BASKET_CSV.exists():
        logger.warning(f"Manual basket CSV not found at {MANUAL_BASKET_CSV}")
        return pd.DataFrame()

    df = pd.read_csv(MANUAL_BASKET_CSV, parse_dates=["date"])
    df["series"] = "indian_crude_basket_usd_bbl"
    logger.info(f"Loaded {len(df)} manual Indian crude basket rows from {MANUAL_BASKET_CSV}")
    return df


def run(start: str, end: str):
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    brent_df = fetch_brent(start, end)
    if not brent_df.empty:
        out_path = RAW_DIR / f"brent_crude_{start}_{end}.csv"
        brent_df.to_csv(out_path, index=False)
        logger.info(f"Brent data written to {out_path}")

    basket_df = load_indian_crude_basket_manual()
    if basket_df.empty:
        logger.info("Trying PPAC scrape fallback for Indian crude basket...")
        basket_df = fetch_indian_crude_basket_scrape()

    if not basket_df.empty:
        out_path = RAW_DIR / f"indian_crude_basket_{start}_{end}.csv"
        basket_df.to_csv(out_path, index=False)
        logger.info(f"Indian crude basket data written to {out_path}")
    else:
        logger.warning(
            "No Indian crude basket data available. Update "
            f"{MANUAL_BASKET_CSV} manually with PPAC's published daily figure."
        )

    # combined processed file for downstream feature engineering (Module 2)
    if not brent_df.empty:
        combined = brent_df[["date", "close", "series"]].rename(columns={"close": "price_usd_bbl"})
        if not basket_df.empty and "price_usd_bbl" in basket_df.columns:
            basket_slim = basket_df[["date", "price_usd_bbl", "series"]]
            combined = pd.concat([combined, basket_slim], ignore_index=True)
        combined_path = PROCESSED_DIR / f"prices_combined_{start}_{end}.csv"
        combined.to_csv(combined_path, index=False)
        logger.info(f"Combined price series written to {combined_path}")


def parse_args():
    p = argparse.ArgumentParser(description="SAGAR-AI price ingestion")
    p.add_argument("--start", required=True, help="YYYY-MM-DD")
    p.add_argument("--end", required=True, help="YYYY-MM-DD")
    return p.parse_args()


if __name__ == "__main__":
    args = parse_args()
    run(args.start, args.end)
