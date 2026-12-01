"""Run the same financial service without starting Flask.

Example: python -m examples.run_analysis --mode demo --output reports/demo.json
"""

import argparse
from copy import deepcopy
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from defaults import DEFAULT_CONFIG, DEMO_CONFIG
from engine.cache import CachedProvider, SQLiteCache
from engine.providers.csv import CSVProvider
from engine.providers.demo import DemoProvider
from engine.providers.fred import FredProvider
from engine.providers.yahoo import YahooProvider
from engine.service import AnalysisService


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["demo", "live", "csv"])
    parser.add_argument("--config", type=Path, help="Configuration JSON or exported result JSON")
    parser.add_argument("--output", type=Path, help="Write the complete result bundle")
    parser.add_argument("--paths", type=int, help="Override the number of simulation paths")
    parser.add_argument("--end-month", help="Override history end month as YYYY-MM")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    try:
        # The CLI retains a reproducible offline default. The web app starts
        # with the larger live preset; --mode live selects it here explicitly.
        payload = deepcopy(DEFAULT_CONFIG if args.mode == "live" else DEMO_CONFIG)
        if args.config:
            payload = json.loads(args.config.read_text(encoding="utf-8"))
            if isinstance(payload, dict) and "config" in payload:
                payload = payload["config"]
        if not isinstance(payload, dict):
            raise ValueError("The configuration must be a JSON object.")
        if args.mode:
            payload["data_mode"] = args.mode
        if args.paths is not None:
            payload["paths"] = args.paths
        if args.end_month:
            payload["end_month"] = args.end_month
        cache = SQLiteCache(ROOT / "instance" / "portfolio_builder.sqlite3")

        def provider(mode):
            if mode == "demo":
                return DemoProvider()
            if mode == "csv":
                return CSVProvider(os.getenv("CSV_DIRECTORY", ROOT / "data" / "user"))
            if os.getenv("LIVE_DATA_ENABLED", "1") != "1":
                raise ValueError("Live data is disabled in .env.")
            return CachedProvider(YahooProvider(), cache, namespace="yahoo")

        result = AnalysisService(provider, risk_free_provider=FredProvider(cache=cache)).analyze(payload)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, indent=2, allow_nan=False), encoding="utf-8")
        print("Source:", "SYNTHETIC DEMO (not market history)" if result["synthetic"] else result["config"]["data_mode"])
        print("Anchor:", result["as_of"])
        print("Historical CAGR:", f"{result['history']['metrics']['cagr']:.2%}")
        print("Monthly-observed maximum drawdown:", f"{result['history']['metrics']['max_drawdown']:.2%}")
        ending = result["projection"]["ending"]
        print("Simulated ending P5 / median / P95:", " / ".join(f"${ending[p]:,.2f}" for p in ["p05", "p50", "p95"]))
        print("Total deposited capital:", f"${ending['contributed']:,.2f}")
        print("Input fingerprint:", result["input_snapshot"]["sha256"])
        if args.output:
            print("Saved:", args.output)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Error: {exc}\n")


if __name__ == "__main__":
    main()
