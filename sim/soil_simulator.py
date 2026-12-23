"""
Physics-based Soil-Water Simulator (SIMULATED DATA ONLY).

Models a 3-layer soil profile (5 cm, 15 cm, 30 cm) with diurnal weather,
Hargreaves evapotranspiration (ET0), stochastic rainfall, irrigation infiltration,
gravity drainage, and realistic sensor noise.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import List, Optional

import numpy as np
import pandas as pd


@dataclass
class SoilParams:
    """Hydraulic parameters for a soil type (default: Loam)."""

    name: str = "loam"
    wilting_point: float = 0.12  # m3/m3
    field_capacity: float = 0.28  # m3/m3
    saturation: float = 0.45  # m3/m3
    drainage_rate: float = 0.08  # fraction/hr above field capacity
    layer_depths_mm: tuple[float, float, float] = (100.0, 150.0, 200.0)
    bed_area_m2: float = 1.0  # 1 m2 prototype bed


def hargreaves_et0_mm_hr(
    temp_c: float, temp_min_c: float, temp_max_c: float, ra_mj_m2_day: float = 25.0
) -> float:
    """
    Compute hourly reference evapotranspiration (mm/hr) using Hargreaves equation.
    ET0_day = 0.0023 * (T_mean + 17.8) * sqrt(T_max - T_min) * 0.408 * Ra
    """
    td = max(0.0, temp_max_c - temp_min_c)
    et0_day = 0.0023 * (temp_c + 17.8) * math.sqrt(td) * 0.408 * ra_mj_m2_day
    return max(0.0, et0_day / 24.0)


@dataclass
class SoilWaterSimulator:
    """Step-by-step soil-water balance simulator."""

    soil: SoilParams = field(default_factory=SoilParams)
    seed: int = 42
    dt_hours: float = 0.25  # 15-minute steps
    tank_capacity_l: float = 50.0
    flow_rate_lpm: float = 2.0

    def __post_init__(self) -> None:
        self.rng = np.random.default_rng(self.seed)
        self.vwc = np.array([0.24, 0.25, 0.26], dtype=float)
        self.tank_liters = self.tank_capacity_l
        self.step_idx = 0
        self.start_time = datetime(2026, 1, 1, 6, 0, 0)

    def _weather_at(self, step_idx: int) -> tuple[float, float, float, float, float]:
        """Return (temp_c, temp_min, temp_max, humidity_pct, rain_mm_hr)."""
        hours = step_idx * self.dt_hours
        hour_of_day = (6.0 + hours) % 24.0
        day = int(hours // 24.0)

        # Seasonal/daily baseline with slow drift
        t_mean = 26.0 + 3.0 * math.sin(2 * math.pi * day / 30.0)
        t_amp = 6.0 + 1.5 * math.sin(2 * math.pi * day / 7.0)
        temp_c = t_mean + t_amp * math.sin(2 * math.pi * (hour_of_day - 9.0) / 24.0)
        temp_min = t_mean - t_amp
        temp_max = t_mean + t_amp

        humidity_pct = np.clip(
            65.0 - 2.2 * (temp_c - t_mean) + self.rng.normal(0.0, 2.0), 20.0, 98.0
        )

        # Stochastic rain (~4% chance of a rain step, stronger when humid)
        rain_mm_hr = 0.0
        if self.rng.random() < (0.04 if humidity_pct > 60.0 else 0.01):
            rain_mm_hr = float(self.rng.uniform(2.0, 12.0))

        return float(temp_c), float(temp_min), float(temp_max), float(humidity_pct), rain_mm_hr

    def step(self, valve_open: bool = False, irrigation_liters: Optional[float] = None) -> dict:
        """Advance simulation by dt_hours and return a sensor-log dictionary."""
        ts = self.start_time + timedelta(hours=self.step_idx * self.dt_hours)
        temp_c, t_min, t_max, humidity_pct, rain_mm_hr = self._weather_at(self.step_idx)
        et0_mm_hr = hargreaves_et0_mm_hr(temp_c, t_min, t_max)

        # Irrigation volume
        if irrigation_liters is None:
            irrigation_liters = (
                self.flow_rate_lpm * 60.0 * self.dt_hours if valve_open else 0.0
            )
        irrigation_liters = min(irrigation_liters, self.tank_liters) if valve_open else 0.0
        self.tank_liters = max(0.0, self.tank_liters - irrigation_liters)
        tank_ok = self.tank_liters > 1.0

        # Convert water inputs to mm over bed_area_m2 (1 L / 1 m2 = 1 mm)
        irrig_mm = irrigation_liters / self.soil.bed_area_m2
        rain_mm = rain_mm_hr * self.dt_hours
        et_mm = et0_mm_hr * self.dt_hours

        # Top layer receives rain + irrigation, loses ET
        d0 = self.soil.layer_depths_mm[0]
        self.vwc[0] += (rain_mm + irrig_mm - 0.7 * et_mm) / d0
        self.vwc[1] -= (0.25 * et_mm) / self.soil.layer_depths_mm[1]
        self.vwc[2] -= (0.05 * et_mm) / self.soil.layer_depths_mm[2]

        # Gravity drainage from layer i to i+1 when above field capacity
        for i in range(3):
            if self.vwc[i] > self.soil.field_capacity:
                excess_vwc = self.vwc[i] - self.soil.field_capacity
                drained_vwc = excess_vwc * self.soil.drainage_rate * self.dt_hours
                self.vwc[i] -= drained_vwc
                if i < 2:
                    drained_mm = drained_vwc * self.soil.layer_depths_mm[i]
                    self.vwc[i + 1] += drained_mm / self.soil.layer_depths_mm[i + 1]

        self.vwc = np.clip(self.vwc, 0.04, self.soil.saturation)

        # Add realistic sensor noise (Gaussian + rare spike)
        noise = self.rng.normal(0.0, 0.003, size=3)
        if self.rng.random() < 0.01:
            noise[self.rng.integers(0, 3)] += float(self.rng.normal(0.0, 0.02))
        s_vwc = np.clip(self.vwc + noise, 0.0, 0.55)

        flow_lpm = self.flow_rate_lpm if (valve_open and tank_ok) else 0.0
        self.step_idx += 1

        return {
            "timestamp_iso": ts.isoformat(),
            "soil_vwc_1": round(float(s_vwc[0]), 4),
            "soil_vwc_2": round(float(s_vwc[1]), 4),
            "soil_vwc_3": round(float(s_vwc[2]), 4),
            "temp_c": round(temp_c, 2),
            "humidity_pct": round(humidity_pct, 2),
            "rain_detected": int(rain_mm_hr > 0.5),
            "tank_ok": int(tank_ok),
            "flow_lpm": round(flow_lpm, 2),
            "valve_open": int(valve_open and tank_ok),
            "irrigation_liters": round(float(irrigation_liters), 3),
            "et0_mm_hr": round(et0_mm_hr, 4),
            "fault_code": 0,
        }

    def generate_dataset(self, days: int = 30) -> pd.DataFrame:
        """Generate a SIMULATED dataset with occasional scheduled watering."""
        steps = int(days * 24 / self.dt_hours)
        rows: List[dict] = []
        for s in range(steps):
            # Simple periodic watering in the dataset so ML sees wet/dry cycles
            hour = (6.0 + s * self.dt_hours) % 24.0
            water_now = (6.0 <= hour < 6.25) and (self.vwc[0] < 0.22)
            if self.tank_liters < 5.0:
                self.tank_liters = self.tank_capacity_l  # simulate tank refill
            rows.append(self.step(valve_open=water_now))
        df = pd.DataFrame(rows)
        df.attrs["simulated"] = True
        return df


if __name__ == "__main__":
    sim = SoilWaterSimulator(seed=42)
    df = sim.generate_dataset(days=30)
    df.to_csv("sim/simulated_soil_data.csv", index=False)
    print(f"[SIMULATED] Generated {len(df)} rows -> sim/simulated_soil_data.csv")
