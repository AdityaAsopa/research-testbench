# Hardware Characterization Testbench — User Guide

## 1. Hardware Overview

### 1.1 Anthriq xSys EEG Board (Device Under Test)

The Anthriq xSys is a 5-channel EEG amplifier board:

- **Electrode configuration**: 5 EEG channels + 1 Reference + 1 Analog GND + 1 DRL
- **Amplifier gain**: 2000x (~66 dB)
- **Analog output range**: +/-5 V (after amplification)
- **Sampling rate**: 960 Hz
- **Output channels**: 5 analog outputs to the DAQ

### 1.2 DAQ Devices

Three NI DAQ systems are used to acquire the amplified EEG signals:

| Parameter | NI USB-6008 | NI MIO (USB-6451) | NI cDAQ-9189 |
|-----------|------------|-------------------|--------------|
| Resolution | 12-bit | 20-bit | 24-bit |
| Interface | USB | USB | Ethernet |
| Max sample rate | 10 kS/s | 20 kS/s | 50 kS/s (NI 9239) |
| AI channels | 8 SE / 4 diff | 16 (8 sim. ADCs) | 4 per module |
| DIO | 12 lines | 16 lines | 8 lines (NI 9401) |
| Input range | +/-10 V | +/-10 V | +/-10 V (9239) / +/-5 V (9234) |

#### NI cDAQ-9189 Module Details

The cDAQ-9189 is an 8-slot Ethernet chassis. This testbench uses three modules:

| Slot | Module | Type | Channels | Range | Notes |
|------|--------|------|----------|-------|-------|
| Mod1 | NI 9234 | AI | 4 | +/-5 V | 24-bit, 51.2 kS/s, **AC-coupled** (IEPE) |
| Mod2 | NI 9239 | AI | 4 | +/-10 V | 24-bit, 50 kS/s, **DC-coupled** |
| Mod3 | NI 9401 | DIO | 8 | 5 V TTL | Bidirectional, configurable in 4-bit groups |

> **Important**: Verify your physical module slot assignments match the config
> files. Update `Mod1`, `Mod2`, `Mod3` in the config if your slots differ.

> **cDAQ timing constraint**: The cDAQ-9189 has a single timing engine. Only
> analog input (AI) can be hardware-timed. Digital input (DI) must be
> software-polled and resampled to match the AI sample clock.

### 1.3 Signal Generator

**QuantAsylum QA403** audio analyzer, controlled via REST API.

- Install and launch the QA403 desktop application
- The REST API runs on `http://localhost:9402` by default
- Verify connectivity: open `http://localhost:9402/status` in a browser

## 2. Channel Wiring (4-Role Model)

Every test configuration uses a 4-channel measurement model:

| Role | AI Index | Connection | Purpose |
|------|----------|------------|---------|
| `ground` | ai0 | Shorted to GND via jumper wire | ADC internal noise baseline |
| `floating` | ai1 | Left physically open | Environmental + ADC noise |
| `signal` | ai2 | QA403 -> xSys board input -> board analog out | Known-stimulus measurement |
| `board_idle` | ai3 | Connected to xSys output, no external input | Board-powered noise |
| *(spare)* | ai4 | Available for secondary measurement | (USB-6008 and MIO only) |

### Wiring Diagram (text)

```
                          +------------------+
  QA403 Output ---------> | Anthriq xSys EEG | ---[ai2]--> DAQ (signal)
                          | (2000x gain)     | ---[ai3]--> DAQ (board_idle)
                          +------------------+
                                                  [ai0]--> DAQ (ground, shorted to GND)
                                                  [ai1]--> DAQ (floating, open)
                                                  [ai4]--> DAQ (spare, if available)
```

For the cDAQ, channel paths include the module prefix (e.g., `cDAQ1Mod2/ai0`).

### Amplitude Safety Limits

The xSys board amplifies signals by 2000x (66 dB). The DAQ clips at its input
range. To avoid clipping:

```
max_safe_QA403_input [dBV] = DAQ_clip [dBV] - board_gain [dB]
```

| DAQ | Clip voltage | Clip (dBV) | Max safe QA403 input |
|-----|-------------|------------|---------------------|
| NI USB-6008 (at +/-5V range) | +/-5 V | +14 dBV | +14 - 66 = **-52 dBV** |
| NI MIO (at +/-5V range) | +/-5 V | +14 dBV | +14 - 66 = **-52 dBV** |
| NI 9239 (+/-10V) | +/-10 V | +20 dBV | +20 - 66 = **-46 dBV** |
| NI 9234 (+/-5V) | +/-5 V | +14 dBV | +14 - 66 = **-52 dBV** |

The default sweep range (-110 to -55 dBV) stays safely below all limits.

## 3. NI MAX Configuration

Before running tests, verify each DAQ device in NI MAX:

1. Open **NI MAX** (Measurement & Automation Explorer)
2. Expand **Devices and Interfaces**
3. Verify your device appears with the expected name:
   - NI USB-6008: typically `Dev1` (update `config.yaml` if different)
   - NI MIO (USB-6451): typically `Dev2` (update `config.yaml` if different)
   - NI cDAQ-9189: typically `cDAQ1` or `cDAQ9189-<serial>` (update config if different)
4. Right-click the device and run **Self-Test** to confirm connectivity
5. For cDAQ: verify module slots match the config (Mod1, Mod2, Mod3 assignments)

## 4. Running Tests

### 4.1 NI USB-6008

```bash
cd devices/Anthriq-xSys_NI-USB6008

# Dry run (no hardware)
python run.py --dry-run

# Real hardware
python run.py

# Custom output directory
python run.py --output results/2026-02-23_test1
```

### 4.2 NI MIO (USB-6451)

```bash
cd devices/Anthriq-xSys_NI-MIO

python run.py --dry-run       # Dry run
python run.py                  # Real hardware
```

### 4.3 NI cDAQ-9189

The cDAQ directory has separate config files for each AI module:

```bash
cd devices/Anthriq-xSys_NI-cDAQ

# Test NI 9239 (DC-coupled, recommended for EEG)
python run.py -c config_9239.yaml
python run.py -c config_9239.yaml --dry-run

# Test NI 9234 (AC-coupled/IEPE)
python run.py -c config_9234.yaml
python run.py -c config_9234.yaml --dry-run

# Default config (same as config_9239.yaml)
python run.py --dry-run
```

> **Tip**: Run both module configs and compare results. The NI 9239 (DC-coupled)
> provides a more accurate baseline for EEG signals. The NI 9234 (AC-coupled)
> will show high-pass filtering effects at very low frequencies.

### 4.4 Command-Line Options

| Flag | Description |
|------|-------------|
| `--config`, `-c` | Path to YAML config file (default: `config.yaml`) |
| `--output`, `-o` | Output directory (default: `results/<timestamp>`) |
| `--dry-run` | Use mock adapter — no hardware needed |

## 5. Interpreting Results

### 5.1 Noise Floor

- `internal_noise_rms_uV`: ADC-internal noise (ground channel). < 1 uV is excellent for 12-bit.
- `environmental_noise_rms_uV`: Environmental pickup (floating channel minus ground).
- `total_noise_rms_uV`: Combined noise baseline.

### 5.2 SNR (Signal-to-Noise Ratio)

- Amplitude sweep: SNR should increase with signal amplitude until clipping.
- Frequency sweep: SNR should be relatively flat across the EEG band (1-200 Hz).
- Higher SNR is better. Expect improvements with higher-resolution DAQs.

### 5.3 CMRR (Common-Mode Rejection Ratio)

- Measures how well the system rejects common-mode interference.
- \> 80 dB is good; > 100 dB is excellent.
- Should be measured at mains frequencies (50/60 Hz) and harmonics.

### 5.4 Timing

| Grade | Jitter | Spike Rate |
|-------|--------|------------|
| EXCELLENT | < 2 ms | < 5% |
| GOOD | < 3 ms | < 10% |
| MODERATE | < 5 ms | < 20% |
| POOR | >= 5 ms | >= 20% |

### 5.5 Noise Separation

Decomposes total noise into sources using the 4-channel method:

- **ADC internal**: measured from the grounded (shorted) channel
- **Environmental**: sqrt(floating_rms^2 - ground_rms^2)
- **Board idle**: sqrt(board_idle_rms^2 - ground_rms^2)
- **Line frequency (50/60 Hz)**: mains pickup component
- **Dominant source**: whichever component contributes the most

## 6. Troubleshooting

| Problem | Solution |
|---------|----------|
| "Device not found" | Check USB cable, verify device name in NI MAX, update `device_name` in config.yaml |
| QA403 connection refused | Ensure QA403 desktop app is running, check `http://localhost:9402/status` |
| cDAQ not visible | Check Ethernet cable, verify same subnet, check firewall rules |
| Signal clipping / saturation | Reduce QA403 amplitude; check gain headroom calculation above |
| cDAQ DI timestamps misaligned | Expected — cDAQ uses software-polled DI; the library resamples to match AI |
| "No module named nidaqmx" | Install DAQ support: `pip install -e ".[nidaq]"` |
| "No module named requests" | Install QA403 support: `pip install -e ".[qa403]"` |
| Mock dry-run fails | Check `pyexg-hardware-tools` is installed: `pip install -e ".[all]"` |

---

## 7. Creating New Device Tests with pyexg-hardware-tools

This section explains how to set up amplitude-frequency sweep tests for a new
device from scratch using the `pyexg-hardware-tools` library.

### 7.1 Overview

The `pyexg-hardware-tools` package provides a config-driven framework for
hardware characterization. The core workflow is:

1. Write a YAML config describing your device, channels, signal generator,
   acquisition hardware, and tests
2. Create a `run.py` script that loads the config and runs all tests
3. Analyze the results (reports + JSON)

The main entry point is `HardwareTestRunner`:

```python
from characterization.test_runner import HardwareTestRunner, load_config

with HardwareTestRunner.from_config("config.yaml") as runner:
    results = runner.run_all()
    report = runner.generate_report(results, "output/")
    print(report)
```

### 7.2 Config YAML Schema

Here is a fully annotated config template:

```yaml
# --- Device under test ---
device:
  name: "My Device v1.0"           # Human-readable name
  adc_resolution_bits: 24          # ADC resolution in bits
  gain_db: 40                      # Amplifier gain in dB (0 if no amp)
  sampling_rate: 3125              # Device sampling rate in Hz

# --- Channel wiring (4-role model) ---
channels:
  ground: 0                        # Channel shorted to GND (ADC noise baseline)
  floating: 1                      # Channel left open (environmental noise)
  signal: 2                        # Channel receiving stimulus from signal gen
  board_idle: 3                    # Channel connected to board, no external input (optional)

# --- Signal generator ---
signal_generator:
  type: qa403                      # "qa403" for automated, "manual" for prompts
  base_url: "http://localhost:9402"

# --- Data acquisition ---
acquisition:
  type: nidaq                      # "mock", "nidaq", or "esp32_udp"
  duration_sec: 10                 # Default acquisition duration
  params:                          # Adapter-specific parameters (see below)
    device_name: "Dev1"
    ai_channels: ["ai0", "ai1", "ai2", "ai3"]
    di_channels: []
    voltage_range: [-10.0, 10.0]
    sampling_rate: 3125
    chunk_size_sec: 5.0

# --- Tests to run ---
tests:
  - name: noise_floor
    duration_sec: 30

  - name: snr_amplitude_sweep
    amplitude_range_dbv: [-100, -20]   # [start, end] in dBV
    amplitude_step_db: 5               # Step size in dB
    frequency_hz: 50                   # Fixed test frequency

  - name: snr_frequency_sweep
    frequencies_hz: [1, 2, 5, 10, 20, 50, 100, 200]
    amplitude_dbv: -40                 # Fixed amplitude in dBV

  - name: cmrr
    frequencies_hz: [10, 20, 50, 60, 100]
    amplitude_dbv: -20

  - name: noise_separation
    duration_sec: 30
    line_freq: 50                      # Mains frequency (50 or 60 Hz)

  - name: timing
    duration_sec: 5
```

### 7.3 Acquisition Adapters

Choose the adapter that matches your hardware:

#### Mock (no hardware)

For development and testing without physical devices.

```yaml
acquisition:
  type: mock
  duration_sec: 10
  params:
    n_channels: 4
    # Optional: noise_uv, signal_amplitude_v, signal_frequency_hz
```

#### NI DAQ (nidaqmx)

For NI USB-6008, USB-6451 (MIO), cDAQ chassis, and other NI DAQ devices.

```yaml
acquisition:
  type: nidaq
  duration_sec: 10
  params:
    device_name: "Dev1"                          # Device name in NI MAX
    ai_channels: ["ai0", "ai1", "ai2", "ai3"]   # Analog input channels
    di_channels: ["port0/line0"]                 # Digital input channels (optional)
    voltage_range: [-10.0, 10.0]                 # Min/max volts
    sampling_rate: 1000                          # Hz
    chunk_size_sec: 5.0                          # Chunk size for long acquisitions
```

For cDAQ systems, use module-prefixed channel names:

```yaml
    device_name: "cDAQ1"
    ai_channels: ["cDAQ1Mod2/ai0", "cDAQ1Mod2/ai1", "cDAQ1Mod2/ai2", "cDAQ1Mod2/ai3"]
    di_channels: ["cDAQ1Mod3/port0/line0"]
```

#### ESP32 UDP

For ESP32-based wireless streaming ADC boards.

```yaml
acquisition:
  type: esp32_udp
  duration_sec: 10
  params:
    host: "0.0.0.0"
    port: 12345
    n_channels: 8
    sampling_rate: 3125
    adc_resolution_bits: 24
    vref: 2.5
    bits_per_channel: 64
    samples_per_bundle: 16
    signed: true
```

#### Custom Adapter

Subclass `BaseAcquisitionAdapter` and return `AcquisitionResult`:

```python
from acquisition.base import BaseAcquisitionAdapter, AcquisitionResult
import numpy as np

class MyAdapter(BaseAcquisitionAdapter):
    def connect(self) -> None:
        # Open connection to your hardware
        pass

    def acquire(self, duration_sec: float, channels=None) -> AcquisitionResult:
        # Read data from hardware
        n_samples = int(self.sampling_rate * duration_sec)
        data = np.zeros((n_samples, self.n_channels))  # Your acquisition here
        timestamps = np.arange(n_samples) / self.sampling_rate

        return AcquisitionResult(
            data=data,                              # Shape: (n_samples, n_channels)
            timestamps=timestamps,                  # Per-sample timestamps (seconds)
            sampling_rate=self.sampling_rate,        # Effective rate in Hz
            channel_labels=[f"ch{i}" for i in range(self.n_channels)],
            metadata={},                            # Any adapter-specific info
        )

    def disconnect(self) -> None:
        # Release hardware resources
        pass
```

Then pass it to the runner:

```python
adapter = MyAdapter(sampling_rate=1000, n_channels=4)
runner = HardwareTestRunner(config=cfg, acquisition_adapter=adapter)
```

### 7.4 Signal Generators

#### QA403 (automated)

```yaml
signal_generator:
  type: qa403
  base_url: "http://localhost:9402"
```

The runner automatically calls `set_frequency()`, `set_amplitude()`, and
`enable()`/`disable()` during sweep tests.

#### Manual

```yaml
signal_generator:
  type: manual
```

The runner will print prompts asking you to adjust your signal generator
manually at each sweep point.

#### Custom Signal Generator

```python
from instruments.base import BaseSignalGenerator

class MyGenerator(BaseSignalGenerator):
    def connect(self) -> bool:
        return True  # Return True on success

    def set_frequency(self, freq_hz: float, generator: int = 1) -> None:
        pass  # Set your generator's frequency

    def set_amplitude(self, amplitude_dbv: float, generator: int = 1) -> None:
        pass  # Set your generator's amplitude

    def enable(self, generator: int = 1) -> None:
        pass  # Turn on output

    def disable(self, generator: int = 1) -> None:
        pass  # Turn off output

    def disable_all(self) -> None:
        pass  # Turn off all outputs
```

### 7.5 Test Parameter Reference

#### noise_floor

Baseline noise measurement with signal generator OFF.

| Parameter | Type | Description |
|-----------|------|-------------|
| `duration_sec` | float | Acquisition duration in seconds |

#### snr_amplitude_sweep

Sweeps signal amplitude at a fixed frequency, measuring SNR at each point.

| Parameter | Type | Description |
|-----------|------|-------------|
| `amplitude_range_dbv` | [float, float] | Start and end amplitude in dBV |
| `amplitude_step_db` | float | Step size in dB |
| `frequency_hz` | float | Fixed test frequency in Hz |

**Calculating the amplitude range**: The sweep must stay below the clipping
threshold:

```
max_input_dBV = 20 * log10(DAQ_clip_voltage) - gain_dB
```

Example: DAQ clips at 5 V (+14 dBV), gain is 66 dB:
`max_input = 14 - 66 = -52 dBV`. Use -55 dBV as upper limit for safety margin.

#### snr_frequency_sweep

Sweeps frequency at a fixed amplitude, measuring SNR across the bandwidth.

| Parameter | Type | Description |
|-----------|------|-------------|
| `frequencies_hz` | list[float] | Test frequencies in Hz |
| `amplitude_dbv` | float | Fixed signal amplitude in dBV |

**Tip**: Keep the maximum frequency below the Nyquist limit
(`sampling_rate / 2`). For 960 Hz sampling, Nyquist is 480 Hz.

#### cmrr

Common-mode rejection ratio at specified frequencies.

| Parameter | Type | Description |
|-----------|------|-------------|
| `frequencies_hz` | list[float] | Test frequencies (include 50/60 Hz mains) |
| `amplitude_dbv` | float | Common-mode signal amplitude in dBV |

#### noise_separation

Multi-channel noise decomposition using the 4-role channel method.

| Parameter | Type | Description |
|-----------|------|-------------|
| `duration_sec` | float | Acquisition duration |
| `line_freq` | float | Mains frequency (50 or 60 Hz) |

#### timing

Sample-clock jitter and drift analysis.

| Parameter | Type | Description |
|-----------|------|-------------|
| `duration_sec` | float | Acquisition duration |

### 7.6 Standalone Analysis Functions

You can also use the analysis functions directly on numpy arrays:

```python
from characterization.snr import (
    calculate_snr_db,
    calculate_peak_power_dbv,
    calculate_noise_floor_dbv,
)

# SNR at a target frequency
snr_db, signal_power, noise_power = calculate_snr_db(
    data,                       # 1D numpy array (single channel)
    fs=3125,                    # Sampling rate in Hz
    target_freq=50.0,           # Frequency to measure
    noise_band=(0.5, 100.0),    # Noise integration band
    signal_window_hz=2.0,       # Window around target frequency
)

# Peak signal power (Welch PSD)
peak_dbv, freqs, Pxx = calculate_peak_power_dbv(
    data, fs=3125, target_freq=50.0, search_window_hz=5.0
)

# Noise floor with exclusion windows
noise_floor_dbv, total_noise, freqs, Pxx, mask = calculate_noise_floor_dbv(
    data, fs=3125,
    noise_band=(0.5, 100.0),
    exclude_freqs=[50.0, 60.0],
    exclude_window_hz=2.0,
)
```

### 7.7 Example: Setting Up a New 16-bit Device

Suppose you have a new 16-bit ADC evaluation board with:
- 4 analog channels, +/-2.5 V range
- 8 kS/s sampling rate
- No amplifier (gain = 0 dB)
- Connected via NI USB-6008

**Step 1**: Create a directory:

```bash
mkdir -p devices/MyBoard-16bit_NI-USB6008
```

**Step 2**: Write `config.yaml`:

```yaml
device:
  name: "MyBoard 16-bit (8 kHz)"
  adc_resolution_bits: 16
  gain_db: 0
  sampling_rate: 8000

channels:
  ground: 0
  floating: 1
  signal: 2
  board_idle: 3

signal_generator:
  type: qa403
  base_url: "http://localhost:9402"

acquisition:
  type: nidaq
  duration_sec: 10
  params:
    device_name: "Dev1"
    ai_channels: ["ai0", "ai1", "ai2", "ai3"]
    di_channels: []
    voltage_range: [-2.5, 2.5]
    sampling_rate: 8000
    chunk_size_sec: 5.0

# With 0 dB gain and +/-2.5V range:
# Clip at +8 dBV (20*log10(2.5))
# Max safe input: +8 - 0 = +8 dBV (no amplifier, so full range is usable)
tests:
  - name: noise_floor
    duration_sec: 30

  - name: snr_amplitude_sweep
    amplitude_range_dbv: [-80, 0]
    amplitude_step_db: 5
    frequency_hz: 100

  - name: snr_frequency_sweep
    frequencies_hz: [10, 50, 100, 500, 1000, 2000, 3000]
    amplitude_dbv: -20

  - name: cmrr
    frequencies_hz: [50, 60, 100, 1000]
    amplitude_dbv: -10

  - name: noise_separation
    duration_sec: 30
    line_freq: 50

  - name: timing
    duration_sec: 5
```

**Step 3**: Copy and adapt `run.py` from an existing device directory. Update
the docstring and argparse description.

**Step 4**: Test with a dry run:

```bash
cd devices/MyBoard-16bit_NI-USB6008
python run.py --dry-run
```

**Step 5**: Connect hardware and run for real:

```bash
python run.py
```

Results appear in `results/<timestamp>/`.

### 7.8 Key Design Decisions for New Devices

1. **Sampling rate**: Use the device's native rate. Do not set the DAQ rate
   higher than the device can produce samples.

2. **Voltage range**: Set to match the device's output range, not the DAQ's
   maximum. Using a tighter range gives better effective resolution.

3. **Amplitude sweep range**: Always calculate the safe maximum:
   `max_dBV = 20*log10(V_clip) - gain_dB`. Add 3-5 dB safety margin.

4. **Frequency sweep**: Stay below Nyquist (`fs/2`). For EEG, typical range
   is 1-200 Hz. For audio, up to 20 kHz.

5. **CMRR frequencies**: Always include your local mains frequency (50 or
   60 Hz) and its harmonics.

6. **Duration**: Longer acquisitions give better spectral resolution but take
   more time. 30 s is typical for noise; 10 s per sweep point for SNR.

---

## 8. Signal Quality Profiling (CSV-Based Devices)

For devices that are complete EEG/EMG+DAQ systems (black boxes with no internal
probing), use the `signal_quality_profile` test type with pre-recorded CSV data.

### 8.1 Overview

Instead of the 4-role channel model and signal generator used by xSys tests,
this workflow takes a pre-recorded CSV file containing labeled testing periods
(e.g. baseline, rest_1, rest_2) and assesses signal quality per period using
pyexg's `WindowedQualityTracker` with dual-baseline comparison.

**Architecture** (per PyEXG's three-layer model):

- **Layer 1 (Machinery)**: `signal_quality.py` in `pyexg-hardware-tools`
- **Layer 2 (Artifacts)**: CSV data files, result JSON files
- **Layer 3 (Workflow)**: Device-specific config + run script in `testbench`

### 8.2 CSV Format

The CSV must have:

- A **label column** identifying the testing period for each row
- One or more **numeric columns** containing channel data
- Optionally a **timestamp column**

Example:

```csv
period,ch1,ch2,ch3,ch4,ch5
baseline,0.012,-0.003,0.008,0.001,-0.005
baseline,0.011,-0.004,0.009,0.002,-0.006
...
rest_1,0.015,-0.002,0.010,0.003,-0.004
rest_1,0.014,-0.003,0.011,0.002,-0.005
...
```

The first period labeled `"baseline"` (configurable) is used to build the
frozen calibration baseline. Subsequent periods are compared against it.

### 8.3 Config YAML

```yaml
device:
  name: "My Device"
  adc_resolution_bits: 24
  sampling_rate: 250

acquisition:
  type: mock          # Only needed for dry-run
  duration_sec: 10
  params:
    n_channels: 5

tests:
  - name: signal_quality_profile
    csv_path: "data/session.csv"
    label_column: "period"
    sampling_rate: 250
    settling_sec: 5.0
    window_size_sec: 2.0
    hop_size_sec: 1.0
    calibration_windows: 90
    rolling_history: 10
    checks:
      - dead_channel
      - baseline_drift
      - amplitude_saturation
      - powerline_noise
      - signal_quality
      - rms
      - variance
    check_config:
      powerline_noise:
        powerline_hz: 50.0
```

### 8.4 Signal Quality Check Reference

| Check name | Description |
| ---------- | ----------- |
| `dead_channel` | Detects channels with near-zero variance (disconnected/stuck) |
| `baseline_drift` | Compares start vs end of window for DC drift |
| `signal_quality` | SNR estimation within each window |
| `intermittent_issues` | Detects variance instability across sub-segments |
| `amplitude_saturation` | Detects clipping / railing at ADC limits |
| `powerline_noise` | Measures 50/60 Hz power relative to total |
| `channel_correlation` | Detects bridged (shorted) or disconnected channels |
| `rms` | RMS amplitude within acceptable bounds |
| `variance` | Variance within acceptable bounds |
| `zero_crossing_rate` | Zero-crossing rate within physiological range |
| `autocorrelation` | Lag-1 autocorrelation (detects stuck/over-filtered signals) |

### 8.5 Running Tests

```bash
cd devices/Anthriq_EMG_2.1.1

# Analyze a pre-recorded CSV
python run.py --csv data/session.csv

# Override output directory
python run.py --csv data/session.csv --output results/test1

# Dry run (mock data, no CSV needed)
python run.py --dry-run
```

### 8.6 Interpreting Results

The output JSON contains:

- **summary**: Overall status (PASS/WARN/FAIL), score (0-100), number of periods
- **periods**: Per-period results with:
  - `status` / `score`: aggregate quality for that period
  - `per_check`: individual check pass/warn/fail counts and mean scores
  - `dual_baseline`: comparison against frozen calibration + rolling recent baseline
- **trends**: Linear trend analysis per quality metric (slope, direction, r-squared)

**Dual baseline interpretation:**

| vs_calibration | vs_recent | Meaning |
| -------------- | --------- | ------- |
| PASS | PASS | Signal quality consistent with baseline |
| FAIL | PASS | Slow expected drift; session still viable |
| PASS | FAIL | Acute event just occurred; investigate |
| FAIL | FAIL | Genuine degradation; consider recalibrating |

### 8.7 Kiosk Data Directory Mode (Anthriq EMG 2.2)

For devices that export data in a kiosk-style directory structure
(`user/session/emg/continuous.csv`), the `Anthriq_EMG_2.2` run script can
process all sessions at once:

```bash
cd devices/Anthriq_EMG_2.2

# Process all user sessions in a kiosk_data directory
python run.py --data data/kiosk_data

# Results are organized per session:
#   results/<timestamp>/<user>/<session>/results.json
```

The kiosk_data directory layout:

```text
data/kiosk_data/
  user_a/
    session_001/
      emg/
        continuous.csv          # columns: ch_0, ch_1, ch_2, ch_3
      manifest.json             # session metadata (optional)
    session_002/
      emg/continuous.csv
  user_b/
    session_001/
      emg/continuous.csv
```

Unlabeled CSVs (no period column) use the first N windows as the
calibration baseline automatically — no label column needed.

The EMG 2.2 config includes EMG-specific quality checks:

| Check name | Description |
| ---------- | ----------- |
| `emg_physiological` | Validates amplitude, frequency, RMS within EMG physiological range |
| `emg_contamination` | Detects ECG, motion artifact, cable swing contamination |
| `emg_activation_snr` | Signal-to-noise ratio during muscle activation |
| `emg_cross_talk` | Cross-channel contamination detection |
| `emg_fatigue_index` | Median frequency shift indicating fatigue |

See also: `pyexg-demos/emg_gesture_recognition/quality_pipeline.py` for a
full example of multi-user session quality assessment with personal profiles.

### 8.8 Adding a New CSV-Based Device

1. Create a directory: `devices/MyDevice/`
2. Copy `config.yaml` from `Anthriq_EMG_2.1.1` (labeled CSV) or
   `Anthriq_EMG_2.2` (unlabeled/kiosk data) and update device specs
3. Copy `run.py` and update the docstring and argparse description
4. Create `data/` and `results/` subdirectories
5. Place your data and run:
   - Labeled CSV: `python run.py --csv data/session.csv`
   - Unlabeled CSV: `python run.py --csv data/continuous.csv`
   - Kiosk directory: `python run.py --data data/kiosk_data`
