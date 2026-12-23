"""
Stage 4: Deterministic Control, Pulse-and-Soak State Machine, and Safety Interlocks.
Safety rules ALWAYS override ML predictions.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Deque, List, Optional


class ValveState(Enum):
    IDLE = auto()
    WATERING_PULSE = auto()
    SOAKING = auto()
    FAULT_LOCKOUT = auto()


class FaultCode(Enum):
    NONE = 0
    TANK_EMPTY = 1
    NO_FLOW_WHILE_OPEN = 2
    FLOW_WHILE_CLOSED = 3
    DAILY_LIMIT_REACHED = 4
    SENSOR_FAULT = 5
    MANUAL_STOP = 6


@dataclass
class SafetyConfig:
    max_single_run_s: float = 120.0
    soak_duration_s: float = 300.0
    max_daily_liters: float = 20.0
    flow_grace_s: float = 5.0
    min_flow_lpm: float = 0.1
    leak_flow_lpm: float = 0.2
    vwc_min_valid: float = 0.02
    vwc_max_valid: float = 0.55


@dataclass
class CropTarget:
    vwc_low: float = 0.20
    vwc_high: float = 0.28


def median_ema_filter(samples: List[float], prev_ema: Optional[float], alpha: float = 0.25) -> float:
    """Reject spikes with median, then smooth with EMA."""
    s = sorted(samples)
    med = s[len(s) // 2]
    if prev_ema is None:
        return med
    return alpha * med + (1.0 - alpha) * prev_ema


def raw_to_vwc(v_filtered: float, v_dry: float = 2.6, v_wet: float = 1.2) -> float:
    """Convert calibrated capacitive sensor voltage to VWC (m3/m3)."""
    if v_dry == v_wet:
        return 0.0
    vwc = 0.45 * (v_dry - v_filtered) / (v_dry - v_wet)
    return max(0.0, min(0.55, vwc))


@dataclass
class DriftTracker:
    """Tracks rolling prediction MAE and flags drift for recalibration."""

    window: int = 24
    mae_threshold: float = 0.025
    errors: Deque[float] = field(default_factory=lambda: deque(maxlen=24))

    def update(self, predicted: float, actual: float) -> bool:
        self.errors.append(abs(predicted - actual))
        if len(self.errors) < self.window // 2:
            return False
        return (sum(self.errors) / len(self.errors)) > self.mae_threshold


@dataclass
class IrrigationController:
    target: CropTarget = field(default_factory=CropTarget)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    state: ValveState = ValveState.IDLE
    fault: FaultCode = FaultCode.NONE
    pulse_elapsed_s: float = 0.0
    soak_elapsed_s: float = 0.0
    daily_liters: float = 0.0

    def reset_daily_counter(self) -> None:
        self.daily_liters = 0.0
        if self.fault == FaultCode.DAILY_LIMIT_REACHED:
            self.fault = FaultCode.NONE
            self.state = ValveState.IDLE

    def step(
        self,
        dt_s: float,
        vwc_now: float,
        vwc_pred_6h: float,
        rain_detected: bool,
        tank_ok: bool,
        flow_lpm: float,
        manual_stop: bool = False,
    ) -> bool:
        """
        Execute one control step. Returns True if valve should be OPEN, False if CLOSED.
        Deterministic safety interlocks run first and override everything.
        """
        # 1. Manual override
        if manual_stop:
            self.fault = FaultCode.MANUAL_STOP
            self.state = ValveState.FAULT_LOCKOUT
            self.pulse_elapsed_s = 0.0
            return False

        # 2. Tank empty
        if not tank_ok:
            self.fault = FaultCode.TANK_EMPTY
            self.state = ValveState.FAULT_LOCKOUT
            self.pulse_elapsed_s = 0.0
            return False

        # 3. Sensor out-of-range
        if not (self.safety.vwc_min_valid <= vwc_now <= self.safety.vwc_max_valid):
            self.fault = FaultCode.SENSOR_FAULT
            self.state = ValveState.FAULT_LOCKOUT
            self.pulse_elapsed_s = 0.0
            return False

        # 4. Daily water limit
        if self.daily_liters >= self.safety.max_daily_liters:
            self.fault = FaultCode.DAILY_LIMIT_REACHED
            self.state = ValveState.FAULT_LOCKOUT
            self.pulse_elapsed_s = 0.0
            return False

        # 5. Flow faults
        if self.state == ValveState.WATERING_PULSE:
            self.pulse_elapsed_s += dt_s
            self.daily_liters += flow_lpm * (dt_s / 60.0)
            if self.pulse_elapsed_s > self.safety.flow_grace_s and flow_lpm < self.safety.min_flow_lpm:
                self.fault = FaultCode.NO_FLOW_WHILE_OPEN
                self.state = ValveState.FAULT_LOCKOUT
                self.pulse_elapsed_s = 0.0
                return False
            if self.pulse_elapsed_s >= self.safety.max_single_run_s:
                self.state = ValveState.SOAKING
                self.pulse_elapsed_s = 0.0
                self.soak_elapsed_s = 0.0
                return False
            # Stop early if moisture already reached upper band
            if vwc_now >= self.target.vwc_high:
                self.state = ValveState.IDLE
                self.pulse_elapsed_s = 0.0
                return False
            return True

        # Flow while closed -> leak fault
        if self.state != ValveState.WATERING_PULSE and flow_lpm > self.safety.leak_flow_lpm:
            self.fault = FaultCode.FLOW_WHILE_CLOSED
            self.state = ValveState.FAULT_LOCKOUT
            return False

        if self.state == ValveState.FAULT_LOCKOUT:
            return False

        if self.state == ValveState.SOAKING:
            self.soak_elapsed_s += dt_s
            if self.soak_elapsed_s >= self.safety.soak_duration_s:
                self.state = ValveState.IDLE
                self.soak_elapsed_s = 0.0
            return False

        # 6. IDLE -> Decide whether to start a watering pulse
        # Skip if rain detected or predicted moisture stays above lower band
        if rain_detected:
            return False
        if vwc_now < self.target.vwc_low or vwc_pred_6h < (self.target.vwc_low - 0.01):
            self.state = ValveState.WATERING_PULSE
            self.pulse_elapsed_s = 0.0
            return True

        return False
