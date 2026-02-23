# Hardware Characterization Testbench

Automated characterization and signal quality testing for biosignal acquisition
devices. Currently supports:

- **Anthriq xSys EEG** — SNR, CMRR, noise floor, timing via three NI DAQ systems
- **Anthriq EMG 2.1.1** — Signal quality profiling from pre-recorded labeled CSV
- **Anthriq EMG 2.2** — EMG/EEG quality profiling from kiosk session data (RK-based)

## Hardware

### Device Under Test

| Parameter | Value |
|-----------|-------|
| Device | Anthriq xSys EEG |
| Electrodes | 5 EEG + 1 Ref + 1 AGND + 1 DRL |
| Analog output channels | 5 |
| Amplifier gain | 2000x (~66 dB) |
| Output range | +/-5 V (post-amplification) |
| Sampling rate | 960 Hz |

### DAQ Options

| Setup | DAQ Device | Resolution | Interface | Max Sample Rate | AI Channels | DIO |
|-------|-----------|------------|-----------|-----------------|-------------|-----|
| NI-USB6008 | NI USB-6008 | 12-bit | USB | 10 kS/s | 8 SE / 4 diff | 12 lines |
| NI-MIO | NI USB-6451 (MIO) | 20-bit | USB | 20 kS/s | 16 (8 sim. ADCs) | 16 lines |
| NI-cDAQ | NI cDAQ-9189 chassis | 24-bit | Ethernet | 50 kS/s | NI 9234 (4ch) + NI 9239 (4ch) | NI 9401 (8ch) |

### Signal Generator

QuantAsylum QA403 audio analyzer, controlled via REST API at `http://localhost:9402`.

## Directory Structure

```
testbench/
  README.md                          # This file
  pyproject.toml                     # Python project config
  docs/
    user_guide.md                    # Detailed setup and usage guide
  devices/
    Anthriq-xSys_NI-USB6008/        # xSys EEG — 12-bit USB DAQ
      config.yaml
      run.py
      results/
    Anthriq-xSys_NI-MIO/            # xSys EEG — 20-bit MIO DAQ
      config.yaml
      run.py
      results/
    Anthriq-xSys_NI-cDAQ/           # xSys EEG — 24-bit cDAQ chassis
      config.yaml                   # Default config (NI 9239, DC-coupled)
      config_9239.yaml              # NI 9239 module (DC-coupled, +/-10V)
      config_9234.yaml              # NI 9234 module (AC-coupled, +/-5V)
      run.py
      results/
    Anthriq_EMG_2.1.1/                # EMG 2.1.1 — signal quality from labeled CSV
      config.yaml
      run.py
      data/                         # Pre-recorded CSV files (gitignored)
      results/
    Anthriq_EMG_2.2/                # EMG 2.2 — EMG/EEG quality from kiosk sessions
      config.yaml
      run.py
      data/                         # Kiosk data or CSV files (gitignored)
      results/
```

Each `results/` directory contains timestamped output folders with:
- `hardware_test_report.txt` — human-readable summary
- `results.json` — full numerical results
- `_dry_run_config.yaml` — (dry-run only) the mock-overridden config

## Installation

Requires Python >= 3.10.

```bash
pip install -e ".[all]"
```

Or install only what you need:

```bash
pip install -e ".[nidaq]"       # NI DAQ support (nidaqmx)
pip install -e ".[qa403]"       # QA403 signal generator (requests)
pip install -e ".[plotting]"    # Plotting (matplotlib)
pip install -e ".[quality]"     # Signal quality profiling (pyexg)
```

## Quick Start

### xSys EEG (hardware characterization)

```bash
# Dry run — no hardware required (uses mock adapter)
cd devices/Anthriq-xSys_NI-USB6008
python run.py --dry-run

# Real hardware run
python run.py

# cDAQ — select which AI module to test
cd devices/Anthriq-xSys_NI-cDAQ
python run.py -c config_9239.yaml          # NI 9239 (DC-coupled)
python run.py -c config_9234.yaml          # NI 9234 (AC-coupled)
```

### Anthriq EMG 2.1.1 (signal quality from labeled CSV)

```bash
cd devices/Anthriq_EMG_2.1.1

# Analyze a pre-recorded CSV with period labels
python run.py --csv data/session.csv

# Dry run (mock data, no CSV needed)
python run.py --dry-run
```

### Anthriq EMG 2.2 (EMG/EEG quality from kiosk sessions)

```bash
cd devices/Anthriq_EMG_2.2

# Process all sessions in a kiosk_data directory
python run.py --data data/kiosk_data

# Analyze a single continuous CSV
python run.py --csv data/continuous.csv

# Dry run (mock data, no files needed)
python run.py --dry-run
```

## Tests

| Test | Description |
|------|-------------|
| `noise_floor` | 30 s baseline acquisition with signal generator OFF. Measures internal ADC noise, environmental pickup, and mains harmonics. |
| `snr_amplitude_sweep` | Sweeps QA403 amplitude from -110 to -55 dBV at 50 Hz. Measures SNR at each level. |
| `snr_frequency_sweep` | Sweeps frequency (1-200 Hz) at fixed -70 dBV. Measures SNR across the EEG bandwidth. |
| `cmrr` | Common-mode rejection ratio at 10, 20, 50, 60, 100 Hz. |
| `noise_separation` | Decomposes noise into ADC-internal, environmental, board-idle, and mains components using the 4-channel method. |
| `timing` | 5 s acquisition measuring sample-clock jitter, drift, and timing grade (EXCELLENT / GOOD / MODERATE / POOR). |
| `signal_quality_profile` | Per-period signal quality assessment using pyexg's WindowedQualityTracker with dual-baseline comparison. Supports pre-recorded CSV files or live acquisition. |

## Further Reading

See [docs/user_guide.md](docs/user_guide.md) for detailed hardware setup, wiring instructions,
result interpretation, and a guide to creating new device tests with `pyexg-hardware-tools`.
