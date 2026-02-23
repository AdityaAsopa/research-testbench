#!/usr/bin/env python3
"""
Run per-channel quality assessment for Anthriq EMG 2.2 (pre-recorded data).

The Anthriq EMG 2.2 is an RK-based wireless EEG/EMG headset. Uses
QualityAssessmentEngine: calibration (180s) → monitoring (20s chunks
with Mann-Whitney U per channel, two verdict tracks).

Prerequisites:
  1. Pre-recorded data files in data/
  2. pip install -e ".[quality]" from pyexg-hardware-tools

Usage:
    python run.py --data data/kiosk_data       # Process all kiosk sessions
    python run.py --csv data/continuous.csv     # Single CSV file
    python run.py --batch data/recordings/     # Batch: one CSV per device unit
    python run.py --dry-run                     # Mock test (no data needed)
    python run.py --output results/my_run
"""

import argparse
import copy
import json
import re
import sys
from collections import OrderedDict
from datetime import datetime
from pathlib import Path

import yaml

# Add testbench root to path for quality_engine import
# run.py → Anthriq_EMG_2.2/ → devices/ → testbench/
sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from quality_engine import QualityAssessmentEngine


def load_config(config_path):
    """Load device config from YAML."""
    with open(config_path) as f:
        return yaml.safe_load(f)


def build_engine(config):
    """Create QualityAssessmentEngine from config."""
    from characterization.signal_quality import build_checker

    eng = config["engine"]
    checker = build_checker(
        config.get("checks", []),
        config.get("check_config"),
    )
    return QualityAssessmentEngine(
        checker=checker,
        sampling_rate=eng["sampling_rate"],
        n_channels=eng["n_channels"],
        window_sec=eng.get("window_size_sec", 2.0),
        calibration_sec=eng.get("calibration_duration_sec", 180.0),
        assessment_sec=eng.get("assessment_chunk_sec", 20.0),
        rolling_history=eng.get("rolling_history", 10),
        p_excellent=eng.get("p_excellent", 0.10),
        p_good=eng.get("p_good", 0.01),
    )


def run_csv(config, csv_path, output_dir):
    """Run quality assessment on a CSV file."""
    import numpy as np
    import pandas as pd
    from characterization.signal_quality import load_labeled_csv

    eng_cfg = config["engine"]
    csv_cfg = config.get("csv", {})
    label_column = csv_cfg.get("label_column")
    sampling_rate = eng_cfg["sampling_rate"]

    engine = build_engine(config)

    if label_column:
        # Labeled CSV: push baseline period first (calibration), then rest
        periods = load_labeled_csv(
            str(csv_path),
            label_column=label_column,
            channel_columns=csv_cfg.get("channel_columns"),
            time_column=csv_cfg.get("time_column"),
        )

        baseline_key = "baseline"
        if baseline_key not in periods:
            baseline_key = next(iter(periods))
            print(f"  No 'baseline' period found, using '{baseline_key}' for calibration")

        # Push baseline data
        print(f"  Calibrating on '{baseline_key}' period...")
        baseline_data = periods[baseline_key][0]
        cal_events = engine.push_data(baseline_data)
        _print_events(cal_events)

        # Push remaining periods
        period_results = OrderedDict()
        period_results[baseline_key] = {
            "role": "calibration",
            "duration_sec": round(len(baseline_data) / sampling_rate, 1),
        }

        for name, (data, ts) in periods.items():
            if name == baseline_key:
                continue
            print(f"  Assessing period '{name}'...")
            events = engine.push_data(data)
            _print_events(events)
            assessments = _collect_assessments(events)
            period_results[name] = {
                "duration_sec": round(len(data) / sampling_rate, 1),
                "n_assessments": len(assessments),
                "assessments": assessments,
            }

        return {
            "summary": _build_summary(engine, period_results, mode="csv"),
            "periods": dict(period_results),
        }

    else:
        # Unlabeled CSV: push all data, engine auto-calibrates
        df = pd.read_csv(str(csv_path))
        ch_cols = csv_cfg.get("channel_columns")
        if ch_cols is None:
            ch_cols = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
        data = df[ch_cols].values.astype(np.float64)

        return _run_continuous(engine, data, sampling_rate, mode="csv")


def run_dry(config, output_dir):
    """Run quality assessment with mock data."""
    import numpy as np

    eng_cfg = config["engine"]
    sampling_rate = eng_cfg["sampling_rate"]
    n_channels = eng_cfg["n_channels"]
    duration_sec = eng_cfg.get("duration_sec", 60)

    # Total data: calibration + at least one assessment
    total_sec = eng_cfg.get("calibration_duration_sec", 180.0) + duration_sec
    n_samples = int(total_sec * sampling_rate)

    # Generate mock signal: ~1 µV noise
    data = np.random.randn(n_samples, n_channels) * 1e-6

    engine = build_engine(config)
    return _run_continuous(engine, data, sampling_rate, mode="dry_run")


def _run_continuous(engine, data, sampling_rate, mode="live"):
    """Push continuous data through the engine in chunks."""
    import numpy as np

    chunk_samples = int(10.0 * sampling_rate)
    all_events = []

    for start in range(0, data.shape[0], chunk_samples):
        chunk = data[start:start + chunk_samples]
        events = engine.push_data(chunk)
        _print_events(events)
        all_events.extend(events)

    assessments = _collect_assessments(all_events)

    return {
        "summary": _build_summary(engine, assessments=assessments, mode=mode),
        "assessments": assessments,
    }


def _collect_assessments(events):
    """Extract assessment report dicts from events."""
    return [
        e.payload["report"].to_dict()
        for e in events
        if e.type == "assessment"
    ]


def _build_summary(engine, period_results=None, assessments=None, mode="csv"):
    """Build top-level summary."""
    all_assessments = assessments or []
    if period_results:
        for pr in period_results.values():
            all_assessments.extend(pr.get("assessments", []))

    n_poor = sum(1 for a in all_assessments if a.get("overall_verdict") == "poor")
    n_good = sum(1 for a in all_assessments if a.get("overall_verdict") == "good")

    if n_poor > 0:
        overall = "FAIL"
    elif n_good > 0:
        overall = "WARN"
    else:
        overall = "PASS"

    return {
        "mode": mode,
        "overall_status": overall,
        "n_assessments": len(all_assessments),
        "is_calibrated": engine.is_calibrated,
        "n_channels": engine.n_channels,
    }


def _print_events(events):
    """Print engine events to stdout."""
    for e in events:
        if e.type == "calibration_complete":
            print(f"  [CALIBRATION] {e.payload['msg']}")
        elif e.type == "assessment":
            r = e.payload["report"]
            print(f"  [ASSESSMENT #{r.assessment_number}] verdict={r.overall_verdict}")
            for ch, ca in r.channels.items():
                if ca.stage1_failed:
                    print(f"    ch{ch}: POOR (Stage 1: {', '.join(ca.stage1_reasons)})")
                else:
                    print(
                        f"    ch{ch}: "
                        f"vs_cal={ca.verdict_vs_calibration.value} "
                        f"vs_rec={ca.verdict_vs_recent.value}"
                    )
        elif e.type == "error":
            print(f"  [ERROR] {e.payload['msg']}", file=sys.stderr)


def find_sessions(data_path):
    """Find all continuous.csv files in kiosk_data directory structure."""
    sessions = []
    if not data_path.exists():
        return sessions
    for user_dir in sorted(data_path.iterdir()):
        if not user_dir.is_dir():
            continue
        for session_dir in sorted(user_dir.iterdir()):
            if not session_dir.is_dir():
                continue
            emg_file = session_dir / "emg" / "continuous.csv"
            if emg_file.exists():
                sessions.append((user_dir.name, session_dir.name, emg_file))
    return sessions


def find_batch_csvs(batch_dir):
    """Find CSV files in a batch directory and extract device IDs.

    Expects filenames like recorded_data_<family>_<device_id>.csv.
    Extracts device ID from the last underscore-separated segment.
    Falls back to the full filename stem if no pattern matches.
    """
    batch_path = Path(batch_dir)
    if not batch_path.exists():
        return []

    csvs = sorted(batch_path.glob("*.csv"))
    devices = []
    for csv_path in csvs:
        match = re.search(r'_([^_]+)\.csv$', csv_path.name)
        device_id = match.group(1) if match else csv_path.stem
        devices.append((device_id, csv_path))
    return devices


def _build_batch_summary(all_results):
    """Build cross-device batch summary."""
    device_statuses = {}
    for device_id, results in all_results.items():
        s = results.get("summary", {})
        device_statuses[device_id] = s.get("overall_status", "?")

    n_pass = sum(1 for s in device_statuses.values() if s == "PASS")
    n_warn = sum(1 for s in device_statuses.values() if s == "WARN")
    n_fail = sum(1 for s in device_statuses.values() if s == "FAIL")

    return {
        "n_devices": len(device_statuses),
        "n_pass": n_pass,
        "n_warn": n_warn,
        "n_fail": n_fail,
        "devices": device_statuses,
    }


def _save_json(results, path):
    """Save results dict as JSON with numpy conversion."""
    import numpy as np

    def _convert(obj):
        if isinstance(obj, (np.integer,)):
            return int(obj)
        if isinstance(obj, (np.floating,)):
            return float(obj)
        if isinstance(obj, np.ndarray):
            return obj.tolist()
        return obj

    with open(path, "w") as f:
        json.dump(results, f, indent=2, default=_convert)


def main():
    parser = argparse.ArgumentParser(
        description="Per-channel quality assessment for Anthriq EMG 2.2 (EMG/EEG)")
    parser.add_argument(
        "--config", "-c",
        default=str(Path(__file__).parent / "config.yaml"),
        help="Path to YAML config (default: config.yaml in this directory)",
    )
    parser.add_argument("--csv", default=None, help="Single CSV file to analyze")
    parser.add_argument("--batch", default=None, help="Directory of per-device CSVs")
    parser.add_argument("--data", default=None, help="Kiosk data directory")
    parser.add_argument("--output", "-o", default=None, help="Output directory")
    parser.add_argument(
        "--dry-run", action="store_true",
        help="Use mock data (no CSV or hardware needed)",
    )
    args = parser.parse_args()

    # Output directory
    if args.output:
        output_dir = Path(args.output)
    else:
        timestamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        output_dir = Path(__file__).parent / "results" / timestamp
    output_dir.mkdir(parents=True, exist_ok=True)

    config = load_config(args.config)

    # Mode 1: Dry run
    if args.dry_run:
        print("[DRY RUN] Using mock data\n")
        print(f"Config:  {args.config}")
        print(f"Output:  {output_dir.resolve()}\n")
        results = run_dry(config, output_dir)
        _save_json(results, output_dir / "results.json")
        _print_summary(results)
        print(f"\nResults saved to: {output_dir.resolve()}")
        return

    # Mode 2: Batch — one CSV per device unit
    if args.batch:
        batch_path = Path(args.batch)
        devices = find_batch_csvs(batch_path)
        if not devices:
            print(f"Error: No CSV files found in {batch_path}", file=sys.stderr)
            sys.exit(1)

        print(f"Found {len(devices)} device(s) in {batch_path}")
        for device_id, csv_path in devices:
            print(f"  {device_id}: {csv_path.name}")
        print(f"Output: {output_dir.resolve()}\n")

        # Batch CSVs are unlabeled continuous recordings — clear label_column
        batch_config = copy.deepcopy(config)
        batch_config.setdefault("csv", {}).pop("label_column", None)

        all_results = {}
        for device_id, csv_path in devices:
            print(f"\n{'='*60}")
            print(f"Device: {device_id}")
            print(f"{'='*60}")
            device_dir = output_dir / device_id
            device_dir.mkdir(parents=True, exist_ok=True)
            results = run_csv(batch_config, csv_path, device_dir)
            all_results[device_id] = results
            _save_json(results, device_dir / "results.json")

        batch_summary = _build_batch_summary(all_results)
        _save_json(all_results, output_dir / "batch_results.json")
        _save_json(batch_summary, output_dir / "batch_summary.json")
        _print_batch_summary(batch_summary)
        print(f"\nResults saved to: {output_dir.resolve()}")
        return

    # Mode 3: Single CSV
    if args.csv:
        csv_path = Path(args.csv)
        if not csv_path.exists():
            print(f"Error: CSV not found: {csv_path}", file=sys.stderr)
            sys.exit(1)
        print(f"Analyzing: {csv_path}")
        print(f"Output:    {output_dir.resolve()}\n")

        config.setdefault("csv", {})["path"] = str(csv_path)
        results = run_csv(config, csv_path, output_dir)
        _save_json(results, output_dir / "results.json")
        _print_summary(results)
        print(f"\nResults saved to: {output_dir.resolve()}")
        return

    # Mode 4: Kiosk data directory
    if args.data:
        data_path = Path(args.data)
        sessions = find_sessions(data_path)
        if not sessions:
            print(f"Error: No sessions found in {data_path}", file=sys.stderr)
            print("Expected layout: <user>/<session>/emg/continuous.csv")
            sys.exit(1)

        print(f"Found {len(sessions)} session(s) in {data_path}")
        for user, session, csv in sessions:
            print(f"  {user}/{session}")
        print(f"Output: {output_dir.resolve()}\n")

        all_results = {}
        for user, session, csv_path in sessions:
            key = f"{user}/{session}"
            print(f"\n{'='*60}")
            print(f"Session: {key}")
            print(f"{'='*60}")
            session_dir = output_dir / user / session
            session_dir.mkdir(parents=True, exist_ok=True)
            results = run_csv(config, csv_path, session_dir)
            all_results[key] = results
            _save_json(results, session_dir / "results.json")

        _save_json(all_results, output_dir / "all_results.json")
        print(f"\n{'='*60}")
        print(f"All results saved to: {output_dir.resolve()}")
        print(f"  {len(sessions)} session(s) analyzed")
        return

    # Mode 5: Default CSV from config
    csv_cfg = config.get("csv", {})
    csv_path = csv_cfg.get("path")
    if csv_path:
        csv_path = Path(__file__).parent / csv_path
        if csv_path.exists():
            print(f"Analyzing: {csv_path}")
            print(f"Output:    {output_dir.resolve()}\n")
            results = run_csv(config, csv_path, output_dir)
            _save_json(results, output_dir / "results.json")
            _print_summary(results)
            print(f"\nResults saved to: {output_dir.resolve()}")
            return

    print("Error: Specify --csv, --batch, --data, or --dry-run", file=sys.stderr)
    parser.print_help()
    sys.exit(1)


def _print_summary(results):
    """Print human-readable summary."""
    s = results.get("summary", {})
    print(f"\n{'='*60}")
    print(f"QUALITY ASSESSMENT SUMMARY")
    print(f"{'='*60}")
    print(f"  Mode:         {s.get('mode', '?')}")
    print(f"  Status:       {s.get('overall_status', '?')}")
    print(f"  Calibrated:   {s.get('is_calibrated', False)}")
    print(f"  Channels:     {s.get('n_channels', '?')}")
    print(f"  Assessments:  {s.get('n_assessments', 0)}")


def _print_batch_summary(batch_summary):
    """Print cross-device batch summary."""
    print(f"\n{'='*60}")
    print("BATCH SUMMARY")
    print(f"{'='*60}")
    print(f"  Devices:  {batch_summary['n_devices']}")
    print(f"  PASS:     {batch_summary['n_pass']}")
    print(f"  WARN:     {batch_summary['n_warn']}")
    print(f"  FAIL:     {batch_summary['n_fail']}")
    print(f"  {'-'*40}")
    for device_id, status in batch_summary["devices"].items():
        print(f"  {device_id:<20s} {status}")


if __name__ == "__main__":
    main()
