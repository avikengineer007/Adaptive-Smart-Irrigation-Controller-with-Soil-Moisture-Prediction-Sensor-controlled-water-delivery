"""
Stage 7: Closed-Loop Benchmark (SIMULATED DATA ONLY).
Compares:
  (a) Fixed Timer (daily 6:00 AM for 15 min)
  (b) Simple Moisture Threshold (open if VWC < 0.20)
  (c) Adaptive ML + Pulse-and-Soak Controller
"""

from __future__ import annotations

import pandas as pd
from sim.soil_simulator import SoilWaterSimulator
from control.controller import IrrigationController


def run_policy(policy: str, days: int = 30, seed: int = 101) -> dict:
    sim = SoilWaterSimulator(seed=seed)
    ctrl = IrrigationController()
    steps = int(days * 24 / sim.dt_hours)
    dt_s = sim.dt_hours * 3600.0

    total_liters = 0.0
    in_band_steps = 0
    valve_cycles = 0
    prev_valve = False

    for s in range(steps):
        if sim.tank_liters < 5.0:
            sim.tank_liters = sim.tank_capacity_l  # periodic refill

        hour = (6.0 + s * sim.dt_hours) % 24.0
        if s % int(24 / sim.dt_hours) == 0:
            ctrl.reset_daily_counter()

        vwc_now = float(sim.vwc[0])
        if policy == "fixed_timer":
            open_valve = 6.0 <= hour < 6.25
        elif policy == "simple_threshold":
            open_valve = vwc_now < 0.20
        elif policy == "adaptive_ml":
            # Use conservative 6h lookahead estimate from current ET0
            et_drop = (6.0 * 0.15) / 100.0
            vwc_pred_6h = vwc_now - et_drop
            open_valve = ctrl.step(
                dt_s=dt_s,
                vwc_now=vwc_now,
                vwc_pred_6h=vwc_pred_6h,
                rain_detected=False,
                tank_ok=(sim.tank_liters > 1.0),
                flow_lpm=sim.flow_rate_lpm if prev_valve else 0.0,
            )
        else:
            raise ValueError(policy)

        row = sim.step(valve_open=open_valve)
        total_liters += row["irrigation_liters"]
        if 0.20 <= row["soil_vwc_1"] <= 0.28:
            in_band_steps += 1
        if open_valve and not prev_valve:
            valve_cycles += 1
        prev_valve = open_valve

    return {
        "policy": policy,
        "total_water_L": round(total_liters, 2),
        "time_in_band_pct": round(100.0 * in_band_steps / steps, 1),
        "valve_cycles": valve_cycles,
    }


def main() -> None:
    rows = [
        run_policy("fixed_timer"),
        run_policy("simple_threshold"),
        run_policy("adaptive_ml"),
    ]
    df = pd.DataFrame(rows)
    df.to_csv("eval/benchmark_simulated.csv", index=False)
    print("[SIMULATED] 30-Day Closed-Loop Benchmark:")
    print(df.to_string(index=False))


if __name__ == "__main__":
    main()
