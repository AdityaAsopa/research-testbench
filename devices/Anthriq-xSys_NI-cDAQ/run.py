#!/usr/bin/env python3
"""
Run full characterization for Anthriq xSys via NI cDAQ-9189 (960 Hz).

Prerequisites:
  1. NI cDAQ-9189 chassis connected via Ethernet and visible in NI MAX (e.g. "cDAQ1")
  2. Modules installed: NI 9234 (Slot 1), NI 9239 (Slot 2), NI 9401 (Slot 3)
     — verify slot assignments in NI MAX and update config if different
  3. QA403 desktop application running (REST API on localhost:9402)
  4. Channels wired per config.yaml (see comments there)

Usage:
    python run.py                             # Default config (NI 9239, DC-coupled)
    python run.py -c config_9239.yaml         # Explicit NI 9239 config
    python run.py -c config_9234.yaml         # NI 9234 config (AC-coupled)
    python run.py --output results/2026-02-23
    python run.py --dry-run                   # Uses mock adapter (no hardware)
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from characterization.test_runner import HardwareTestRunner, load_config


def main():
    parser = argparse.ArgumentParser(
        description="Characterize Anthriq xSys via NI cDAQ-9189 (960 Hz)")
    parser.add_argument(
        "--config", "-c",
        default=str(Path(__file__).parent / "config.yaml"),
        help="Path to YAML config (default: config.yaml in this directory)",
    )
    parser.add_argument(
        "--output", "-o",
        default=None,
        help="Output directory (default: results/<timestamp>)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Use mock adapter instead of real hardware",
    )
    args = parser.parse_args()

    # Resolve output directory
    if args.output:
        output_dir = Path(args.output)
    else:
        timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        output_dir = Path(__file__).parent / "results" / timestamp

    output_dir.mkdir(parents=True, exist_ok=True)

    # Optionally override acquisition type for dry-run
    config_path = args.config
    if args.dry_run:
        import yaml
        with open(config_path) as f:
            raw = yaml.safe_load(f)
        raw["acquisition"]["type"] = "mock"
        raw["acquisition"]["params"] = {"n_channels": 4}
        # Write temporary config
        tmp_config = output_dir / "_dry_run_config.yaml"
        with open(tmp_config, "w") as f:
            yaml.dump(raw, f)
        config_path = str(tmp_config)
        print("[DRY RUN] Using mock adapter — no hardware required\n")

    print(f"Config:  {config_path}")
    print(f"Output:  {output_dir.resolve()}\n")

    with HardwareTestRunner.from_config(config_path) as runner:
        print("Running characterization tests...\n")
        results = runner.run_all()

        # Save report
        report = runner.generate_report(results, str(output_dir))
        print(report)

        # Save raw results as JSON
        json_path = output_dir / "results.json"

        def _convert(obj):
            import numpy as np
            if isinstance(obj, (np.integer,)):
                return int(obj)
            if isinstance(obj, (np.floating,)):
                return float(obj)
            if isinstance(obj, np.ndarray):
                return obj.tolist()
            return obj

        with open(json_path, "w") as f:
            json.dump(results, f, indent=2, default=_convert)

        print(f"\nResults saved to: {output_dir.resolve()}")
        print(f"  report:  hardware_test_report.txt")
        print(f"  data:    results.json")


if __name__ == "__main__":
    main()
