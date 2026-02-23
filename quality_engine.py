"""
Per-Channel Quality Assessment Engine

Push-based streaming quality engine implementing the calibration → monitoring
protocol for EMG device testing. This is a Layer 3 workflow module that
composes pyexg building blocks into a specific testing methodology.

Protocol:
    1. Push raw data chunks of any size into the engine.
    2. Calibration phase: accumulate data until calibration_sec is reached,
       then split into non-overlapping windows, compute per-channel metrics,
       store distributions as frozen baseline.
    3. Monitoring phase: accumulate assessment_sec of data, then:
       - Stage 1: check for dead/saturated channels → immediate POOR verdict
       - Stage 2: Mann-Whitney U test per surviving channel vs frozen baseline
         and rolling recent baseline
       - Combine per-metric verdicts into per-channel verdict
       - Update rolling baseline (healthy channels only)
    4. Return per-channel two-track verdicts (vs_calibration, vs_recent).

Building blocks used (Layer 1, unchanged):
    - pyexg: QualityChecker, QualityReferenceModel, check classes
    - pyexg-hardware-tools: build_checker(), load_labeled_csv()
"""

import time
from collections import deque
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

import numpy as np

from pyexg.core.signals.quality.base import QCReport, QCStatus, QualityChecker
from pyexg.core.signals.quality.reference import QualityReferenceModel


# ── Per-channel metric extraction map ──────────────────────────────────

# Maps (check_name, detail_key) → flattened prefix.
# Each produces keys like "{prefix}_ch0", "{prefix}_ch1", ... for Stage 2.
METRIC_EXTRACTION_MAP = {
    ("RMS", "per_channel_rms"):                     "RMS_rms",
    ("Variance", "per_channel_variance"):            "Var_var",
    ("ZeroCrossingRate", "per_channel_zcr_hz"):      "ZCR_zcr",
    ("Autocorrelation", "per_channel_acf1"):         "ACF_acf1",
    ("SignalQuality", "per_channel_snr"):             "SNR_snr",
    ("PowerlineNoise", "per_channel_ratio"):          "PLN_ratio",
    ("BaselineDrift", "per_channel_drift"):           "Drift_drift",
    ("EMGPhysiological", "rms_per_channel"):          "EMGPhys_rms",
    ("EMGPhysiological", "zcr_per_channel"):          "EMGPhys_zcr",
    ("EMGPhysiological", "peak_freq_per_channel"):    "EMGPhys_freq",
}

# Detail keys whose values are lists of channel indices → Stage 1 gate.
STAGE1_GATE_KEYS = {
    ("DeadChannels", "dead_channels"):              "dead",
    ("AmplitudeSaturation", "saturated_channels"):  "saturated",
}


# ── Enums and dataclasses ──────────────────────────────────────────────

class EnginePhase(Enum):
    CALIBRATING = "calibrating"
    MONITORING = "monitoring"


class ChannelVerdict(Enum):
    EXCELLENT = "excellent"
    GOOD = "good"
    POOR = "poor"


@dataclass
class ChannelAssessment:
    """Per-channel assessment result with two verdict tracks."""
    channel: int
    verdict_vs_calibration: ChannelVerdict
    verdict_vs_recent: ChannelVerdict
    stage1_failed: bool
    stage1_reasons: List[str] = field(default_factory=list)
    metric_verdicts_vs_calibration: Dict[str, str] = field(default_factory=dict)
    metric_verdicts_vs_recent: Dict[str, str] = field(default_factory=dict)
    p_values_vs_calibration: Dict[str, float] = field(default_factory=dict)
    p_values_vs_recent: Dict[str, float] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "channel": self.channel,
            "verdict_vs_calibration": self.verdict_vs_calibration.value,
            "verdict_vs_recent": self.verdict_vs_recent.value,
            "stage1_failed": self.stage1_failed,
        }
        if self.stage1_failed:
            d["stage1_reasons"] = self.stage1_reasons
        else:
            d["metric_verdicts_vs_calibration"] = self.metric_verdicts_vs_calibration
            d["metric_verdicts_vs_recent"] = self.metric_verdicts_vs_recent
            d["p_values_vs_calibration"] = self.p_values_vs_calibration
            d["p_values_vs_recent"] = self.p_values_vs_recent
        return d


@dataclass
class AssessmentReport:
    """Complete assessment report for one monitoring chunk."""
    assessment_number: int
    n_channels: int
    channels: Dict[int, ChannelAssessment]
    overall_verdict: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "assessment_number": self.assessment_number,
            "n_channels": self.n_channels,
            "overall_verdict": self.overall_verdict,
            "channels": {
                ch: ca.to_dict() for ch, ca in self.channels.items()
            },
        }


@dataclass
class EngineEvent:
    """Event emitted by push_data()."""
    type: str
    payload: Dict[str, Any]
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "type": self.type,
            "payload": self.payload,
            "timestamp": self.timestamp,
        }


# ── Main engine ────────────────────────────────────────────────────────

class QualityAssessmentEngine:
    """
    Per-channel quality assessment engine with calibration → monitoring lifecycle.

    Parameters
    ----------
    checker : QualityChecker
        Pre-configured quality checker (built via ``build_checker()``).
    sampling_rate : float
        Device sampling rate in Hz.
    n_channels : int
        Number of data channels.
    window_sec : float
        Non-overlapping analysis window size in seconds (default 2.0).
    calibration_sec : float
        Seconds of data before auto-triggering baseline creation (default 180.0).
    assessment_sec : float
        Seconds of data per monitoring assessment (default 20.0).
    rolling_history : int
        Max number of assessments kept in rolling recent baseline FIFO (default 10).
    p_excellent : float
        MW-U p-value above which distributions are considered indistinguishable.
    p_good : float
        MW-U p-value at or below which distribution shift is significant.
    """

    def __init__(
        self,
        checker: QualityChecker,
        sampling_rate: float,
        n_channels: int,
        *,
        window_sec: float = 2.0,
        calibration_sec: float = 180.0,
        assessment_sec: float = 20.0,
        rolling_history: int = 10,
        p_excellent: float = 0.10,
        p_good: float = 0.01,
    ):
        self.checker = checker
        self.sampling_rate = sampling_rate
        self.n_channels = n_channels
        self.window_sec = window_sec
        self.window_samples = int(window_sec * sampling_rate)
        self.calibration_sec = calibration_sec
        self.calibration_samples = int(calibration_sec * sampling_rate)
        self.assessment_sec = assessment_sec
        self.assessment_samples = int(assessment_sec * sampling_rate)
        self.rolling_history = rolling_history
        self.p_excellent = p_excellent
        self.p_good = p_good

        # Phase state
        self.phase = EnginePhase.CALIBRATING
        self.session_start_time = time.time()
        self.assessment_count = 0

        # Data buffer
        self._buffer_chunks: List[np.ndarray] = []
        self._buffer_total_samples: int = 0

        # Calibration baseline (frozen)
        self._calibration_baseline: Optional[QualityReferenceModel] = None
        self.is_calibrated = False

        # Recent baseline (rolling)
        self._recent_history: Dict[str, deque] = {}
        self._recent_baseline: Optional[QualityReferenceModel] = None
        self._recent_assessment_count = 0

    # ── Public API ─────────────────────────────────────────────────────

    def push_data(self, chunk: np.ndarray) -> List[EngineEvent]:
        """
        Push a chunk of raw data into the engine.

        Parameters
        ----------
        chunk : np.ndarray
            Shape ``(n_samples, n_channels)``. Raw signal data.

        Returns
        -------
        list of EngineEvent
            Events emitted (may be empty if buffer not yet full).
        """
        events: List[EngineEvent] = []

        if chunk.ndim == 1:
            chunk = chunk[:, np.newaxis]
        if chunk.ndim != 2:
            events.append(EngineEvent(
                type="error",
                payload={"msg": f"Expected 2D array, got shape {chunk.shape}"},
            ))
            return events

        if chunk.shape[1] != self.n_channels:
            events.append(EngineEvent(
                type="error",
                payload={"msg": (
                    f"Channel count mismatch: expected {self.n_channels}, "
                    f"got {chunk.shape[1]}"
                )},
            ))
            return events

        self._buffer_chunks.append(chunk)
        self._buffer_total_samples += chunk.shape[0]

        if self.phase == EnginePhase.CALIBRATING:
            events.extend(self._handle_calibration())
        else:
            events.extend(self._handle_monitoring())

        return events

    def reset(self) -> None:
        """Reset engine to pre-calibration state."""
        self.phase = EnginePhase.CALIBRATING
        self.session_start_time = time.time()
        self.assessment_count = 0
        self._buffer_chunks.clear()
        self._buffer_total_samples = 0
        self._calibration_baseline = None
        self.is_calibrated = False
        self._recent_history.clear()
        self._recent_baseline = None
        self._recent_assessment_count = 0

    # ── Calibration phase ──────────────────────────────────────────────

    def _handle_calibration(self) -> List[EngineEvent]:
        events: List[EngineEvent] = []

        progress = min(1.0, self._buffer_total_samples / self.calibration_samples)
        events.append(EngineEvent(
            type="calibration_progress",
            payload={"progress": round(progress, 3)},
        ))

        if self._buffer_total_samples >= self.calibration_samples:
            data = self._flush_buffer()
            metrics, _ = self._compute_per_channel_metrics(data)

            # Build frozen baseline
            self._calibration_baseline = QualityReferenceModel(
                p_excellent=self.p_excellent,
                p_good=self.p_good,
                retain_raw=True,
            )
            self._calibration_baseline.fit(metrics)
            self.is_calibrated = True
            self.phase = EnginePhase.MONITORING

            n_windows = max(
                (len(v) for v in metrics.values()), default=0
            )
            events.append(EngineEvent(
                type="calibration_complete",
                payload={
                    "n_windows": n_windows,
                    "n_metrics": len(metrics),
                    "msg": (
                        f"Calibration complete: {n_windows} windows from "
                        f"{self.calibration_sec:.0f}s of data, "
                        f"{len(metrics)} per-channel metrics"
                    ),
                },
            ))

        return events

    # ── Monitoring phase ───────────────────────────────────────────────

    def _handle_monitoring(self) -> List[EngineEvent]:
        events: List[EngineEvent] = []

        if self._buffer_total_samples < self.assessment_samples:
            return events

        data = self._flush_buffer()
        metrics, window_reports = self._compute_per_channel_metrics(data)
        report = self._run_assessment(metrics, window_reports)

        events.append(EngineEvent(
            type="assessment",
            payload={"report": report},
        ))

        return events

    # ── Metric extraction ──────────────────────────────────────────────

    def _compute_per_channel_metrics(
        self, data: np.ndarray
    ) -> Tuple[Dict[str, np.ndarray], List[Dict[str, Any]]]:
        """
        Split data into non-overlapping windows, run checker on each,
        extract per-channel flattened metrics.

        Returns
        -------
        metrics : Dict[str, np.ndarray]
            Flattened per-channel metric arrays. Keys like "RMS_rms_ch0".
        window_reports : list of dict
            Per-window Stage 1 info (dead/saturated channel sets).
        """
        metric_series: Dict[str, List[float]] = {}
        window_reports: List[Dict[str, Any]] = []
        n_samples = data.shape[0]

        for start in range(
            0, n_samples - self.window_samples + 1, self.window_samples
        ):
            window = data[start:start + self.window_samples]
            report = self.checker.run(window, sampling_rate=self.sampling_rate)

            per_ch, dead, saturated = self._extract_per_channel_from_report(
                report, self.n_channels
            )

            for key, val in per_ch.items():
                metric_series.setdefault(key, []).append(val)

            window_reports.append({
                "dead_channels": dead,
                "saturated_channels": saturated,
            })

        return (
            {k: np.array(v) for k, v in metric_series.items()},
            window_reports,
        )

    @staticmethod
    def _extract_per_channel_from_report(
        report: QCReport, n_channels: int
    ) -> Tuple[Dict[str, float], Set[int], Set[int]]:
        """
        Extract per-channel scalar metrics and Stage 1 flags from a QCReport.

        Returns
        -------
        metrics : dict
            Flattened per-channel metrics, e.g. {"RMS_rms_ch0": 12.3, ...}
        dead_channels : set of int
        saturated_channels : set of int
        """
        metrics: Dict[str, float] = {}
        dead_channels: Set[int] = set()
        saturated_channels: Set[int] = set()

        for check_result in report.checks:
            name = check_result.check_name
            details = check_result.details

            # Stage 1 gate extraction
            for (gate_name, gate_key), gate_label in STAGE1_GATE_KEYS.items():
                if name == gate_name and gate_key in details:
                    ch_list = details[gate_key]
                    if gate_label == "dead":
                        dead_channels.update(ch_list)
                    elif gate_label == "saturated":
                        saturated_channels.update(ch_list)

            # Per-channel metric extraction
            for (map_name, map_key), prefix in METRIC_EXTRACTION_MAP.items():
                if name == map_name and map_key in details:
                    values = details[map_key]
                    if isinstance(values, (list, np.ndarray)):
                        for ch_idx, val in enumerate(values):
                            if (
                                ch_idx < n_channels
                                and isinstance(val, (int, float))
                                and np.isfinite(val)
                            ):
                                metrics[f"{prefix}_ch{ch_idx}"] = float(val)

        return metrics, dead_channels, saturated_channels

    # ── Two-stage assessment ───────────────────────────────────────────

    def _run_assessment(
        self,
        current_metrics: Dict[str, np.ndarray],
        window_reports: List[Dict[str, Any]],
    ) -> AssessmentReport:
        """
        Two-stage assessment:
          Stage 1: dead/saturated → POOR immediately
          Stage 2: MW-U comparison vs calibration and rolling baselines
        """
        self.assessment_count += 1
        n_windows = len(window_reports)

        # ── Stage 1: hardware failure gate ──
        stage1_failed: Dict[int, List[str]] = {}

        for ch in range(self.n_channels):
            reasons = []
            dead_count = sum(
                1 for wr in window_reports if ch in wr["dead_channels"]
            )
            sat_count = sum(
                1 for wr in window_reports if ch in wr["saturated_channels"]
            )
            if dead_count > n_windows / 2:
                reasons.append("dead")
            if sat_count > n_windows / 2:
                reasons.append("saturated")
            if reasons:
                stage1_failed[ch] = reasons

        healthy_channels = set(range(self.n_channels)) - set(stage1_failed)

        # ── Stage 2: statistical comparison ──
        # Filter metrics to healthy channel keys only
        healthy_metrics = {
            k: v for k, v in current_metrics.items()
            if any(k.endswith(f"_ch{ch}") for ch in healthy_channels)
        }

        vs_calibration = self._compare_baseline(
            self._calibration_baseline, healthy_metrics
        )
        vs_recent = self._compare_baseline(
            self._recent_baseline, healthy_metrics
        ) if self._recent_assessment_count >= 2 else {}

        # ── Build per-channel assessments ──
        channel_assessments: Dict[int, ChannelAssessment] = {}

        for ch in range(self.n_channels):
            if ch in stage1_failed:
                channel_assessments[ch] = ChannelAssessment(
                    channel=ch,
                    verdict_vs_calibration=ChannelVerdict.POOR,
                    verdict_vs_recent=ChannelVerdict.POOR,
                    stage1_failed=True,
                    stage1_reasons=stage1_failed[ch],
                )
            else:
                ch_suffix = f"_ch{ch}"
                ch_keys = [k for k in healthy_metrics if k.endswith(ch_suffix)]

                # vs calibration
                mv_cal, pv_cal = self._extract_channel_verdicts(
                    ch_keys, vs_calibration
                )
                # vs recent
                mv_rec, pv_rec = self._extract_channel_verdicts(
                    ch_keys, vs_recent
                )

                channel_assessments[ch] = ChannelAssessment(
                    channel=ch,
                    verdict_vs_calibration=self._combine_metric_verdicts(mv_cal),
                    verdict_vs_recent=self._combine_metric_verdicts(mv_rec),
                    stage1_failed=False,
                    metric_verdicts_vs_calibration={
                        k: v.value for k, v in mv_cal.items()
                    },
                    metric_verdicts_vs_recent={
                        k: v.value for k, v in mv_rec.items()
                    },
                    p_values_vs_calibration=pv_cal,
                    p_values_vs_recent=pv_rec,
                )

        # ── Update rolling recent baseline (healthy channels only) ──
        self._update_recent_baseline(current_metrics, healthy_channels)

        # ── Overall verdict ──
        cal_verdicts = [
            ca.verdict_vs_calibration for ca in channel_assessments.values()
        ]
        if any(v == ChannelVerdict.POOR for v in cal_verdicts):
            overall = "poor"
        elif any(v == ChannelVerdict.GOOD for v in cal_verdicts):
            overall = "good"
        else:
            overall = "excellent"

        return AssessmentReport(
            assessment_number=self.assessment_count,
            n_channels=self.n_channels,
            channels=channel_assessments,
            overall_verdict=overall,
        )

    # ── Baseline comparison helpers ────────────────────────────────────

    def _compare_baseline(
        self,
        baseline: Optional[QualityReferenceModel],
        metrics: Dict[str, np.ndarray],
    ) -> Dict[str, Any]:
        """Compare metrics against a baseline using MW-U."""
        if baseline is None or not metrics:
            return {}
        return baseline.compare_nonparametric(metrics)

    def _extract_channel_verdicts(
        self,
        ch_keys: List[str],
        comparisons: Dict[str, Any],
    ) -> Tuple[Dict[str, ChannelVerdict], Dict[str, float]]:
        """Extract per-metric verdicts and p-values for one channel."""
        metric_verdicts: Dict[str, ChannelVerdict] = {}
        p_values: Dict[str, float] = {}

        for mk in ch_keys:
            if mk in comparisons:
                comp = comparisons[mk]
                p = min(
                    comp.mwu_pvalue if comp.mwu_pvalue is not None else 1.0,
                    comp.ks_pvalue if comp.ks_pvalue is not None else 1.0,
                )
                p_values[mk] = round(p, 6)
                metric_verdicts[mk] = self._p_to_verdict(p)

        return metric_verdicts, p_values

    def _p_to_verdict(self, p_value: float) -> ChannelVerdict:
        """Convert conservative p-value to verdict."""
        if p_value > self.p_excellent:
            return ChannelVerdict.EXCELLENT
        elif p_value > self.p_good:
            return ChannelVerdict.GOOD
        else:
            return ChannelVerdict.POOR

    def _combine_metric_verdicts(
        self, verdicts: Dict[str, ChannelVerdict]
    ) -> ChannelVerdict:
        """
        Combine per-metric verdicts into one channel verdict.
        Any metric POOR → channel POOR. Else any GOOD → GOOD. Else EXCELLENT.
        """
        if not verdicts:
            return ChannelVerdict.EXCELLENT
        vals = list(verdicts.values())
        if any(v == ChannelVerdict.POOR for v in vals):
            return ChannelVerdict.POOR
        if any(v == ChannelVerdict.GOOD for v in vals):
            return ChannelVerdict.GOOD
        return ChannelVerdict.EXCELLENT

    # ── Rolling recent baseline ────────────────────────────────────────

    def _update_recent_baseline(
        self,
        current_metrics: Dict[str, np.ndarray],
        healthy_channels: Set[int],
    ) -> None:
        """
        Append current assessment's per-window metric values to rolling FIFO.
        Only include metrics for channels that passed Stage 1.
        Rebuild recent QualityReferenceModel from accumulated history.
        """
        for key, values in current_metrics.items():
            # Include only healthy channel keys
            is_channel_key = any(f"_ch" in key for _ in [1])
            if is_channel_key:
                if not any(key.endswith(f"_ch{ch}") for ch in healthy_channels):
                    continue

            if key not in self._recent_history:
                self._recent_history[key] = deque(maxlen=self.rolling_history)
            self._recent_history[key].append(values.copy())

        self._recent_assessment_count += 1

        # Rebuild reference model from concatenated FIFO
        if self._recent_assessment_count >= 2:
            metric_arrays = {}
            for key, hist in self._recent_history.items():
                if len(hist) >= 2:
                    metric_arrays[key] = np.concatenate(list(hist))

            if metric_arrays:
                self._recent_baseline = QualityReferenceModel(
                    p_excellent=self.p_excellent,
                    p_good=self.p_good,
                    retain_raw=True,
                )
                self._recent_baseline.fit(metric_arrays)

    # ── Buffer management ──────────────────────────────────────────────

    def _flush_buffer(self) -> np.ndarray:
        """Concatenate and clear the internal buffer."""
        if not self._buffer_chunks:
            return np.empty((0, self.n_channels))
        data = np.vstack(self._buffer_chunks)
        self._buffer_chunks.clear()
        self._buffer_total_samples = 0
        return data
