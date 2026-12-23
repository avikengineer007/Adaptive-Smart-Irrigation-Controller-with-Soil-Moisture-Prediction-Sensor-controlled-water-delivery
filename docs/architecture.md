# Adaptive Smart Irrigation Controller — Architecture & Assumptions (Stage 1)

## 1. System Overview
An offline-first, sensor-driven irrigation controller running on an **ESP32**. It samples field conditions, filters noise, converts raw moisture readings to Volumetric Water Content (VWC), forecasts soil moisture 1, 6, and 24 hours ahead, and delivers water in short pulse-and-soak cycles while enforcing deterministic safety interlocks.

```
[Soil Moisture x3 (ADC1)] ──┐
[BME280 Temp/Hum (I2C)]  ───┼──► [Median + EMA Filter] ──► [Gravimetric VWC Calibration]
[Rain Sensor (GPIO/ADC)] ───┤                                        │
[Tank Level (GPIO/ADC)]  ───┤                                        ▼
[Flow Sensor (Pulse/IRQ)]───┘                           [ML / Water-Balance Forecaster (1h, 6h, 24h)]
                                                                     │
[Manual Override Button] ───┐                                        ▼
                            ├──► [Deterministic Safety Interlocks] ◄─┴── [Pulse-and-Soak Controller]
[Hardware Watchdog (WDT)]───┘                 │
                                              ▼
                                 [MOSFET / Relay + Flyback] ──► [12V Solenoid Valve / Pump]
```

## 2. Hardware & Pinout Plan (Low-Voltage 12V DC Only)
- **MCU**: ESP32 DevKit v1 (3.3V logic, Wi-Fi/BLE optional for local dashboard).
- **Soil Moisture Sensors (x3)**: Capacitive v1.2 sensors at 3 depths/positions (e.g., 5 cm, 15 cm, 30 cm). Connected to **ADC1** pins (`GPIO32`, `GPIO33`, `GPIO34`) — ADC1 is used because ADC2 conflicts with Wi-Fi.
- **Temp/Humidity/Pressure**: BME280 on I2C (`GPIO21` SDA, `GPIO22` SCL).
- **Rain Sensor**: Digital/Analog raindrop module (`GPIO35` analog / `GPIO25` digital).
- **Tank Level Sensor**: Float switch (digital low-level cutoff on `GPIO26`, active-low with pull-up) or ultrasonic/analog level.
- **Flow Sensor**: YF-S201 Hall-effect flow sensor (`GPIO27` with hardware interrupt, 10k pull-up, voltage divider if 5V).
- **Actuator**: 12V DC Solenoid Valve or small 12V DC Pump driven by a logic-level N-channel MOSFET (e.g., IRLZ44N) on `GPIO14` with a 10kΩ pull-down resistor (ensures **OFF** on boot/reset) and a flyback diode (e.g., 1N5819 / 1N4007) across the inductive load.
- **Manual Override**: Momentary push button (`GPIO13`, internal pull-up) for manual toggle/emergency stop.
- **Power**: 12V DC supply for valve/pump, stepped down via buck converter (LM2596 / MP1584) to 5V/3.3V for ESP32 and sensors. **No mains wiring.**

## 3. Signal Processing & Calibration
1. **Sampling**: Configurable interval (default: 60 s for control, 15 min for logging/forecasting).
2. **Noise Filtering**:
   - Burst-sample `N=9` readings, take the **median** to reject spikes.
   - Apply **Exponential Moving Average (EMA)**: `y[t] = alpha * median + (1 - alpha) * y[t-1]` (`alpha = 0.25` default).
3. **Gravimetric Calibration**:
   - Each sensor is calibrated in air/oven-dry soil (`V_dry`) and saturated soil (`V_wet`).
   - Known soil samples are weighed wet, oven-dried, and re-weighed to compute true gravimetric/volumetric water content ($\theta_{vwc}$), fitting a per-sensor linear/piecewise curve: `VWC = a * V_filtered + b`, clamped to `[0.0, 0.55] m³/m³`.

## 4. Prediction & Adaptation Architecture
- **Horizons**: +1 h, +6 h, +24 h ahead.
- **Baselines**:
  1. **Persistence**: $\hat{\theta}(t+h) = \theta(t)$.
  2. **Hargreaves Water-Balance**: Estimates reference evapotranspiration ($ET_0$) from $T_{min}, T_{max}, T_{mean}$ and extraterrestrial radiation $R_a$, subtracting drainage and adding rain/irrigation.
- **ML Candidates**:
  1. Linear Regression (Ridge)
  2. Gradient-Boosted Trees (LightGBM / XGBoost / HistGradientBoosting)
  3. Small Neural Network (TinyMLP)
- **Validation**: Strict time-ordered train / validation / test splits (no random shuffling).
- **Deployment**: Smallest model that clearly beats both baselines on MAE/RMSE, exported to C/C++ (e.g., static weights/tree-if-else) for zero-dependency offline ESP32 inference.
- **Adaptation**: Rolling MAE tracker compares 1h/6h predictions against actuals; if error exceeds threshold, triggers a drift flag for recalibration/retraining.

## 5. Deterministic Control & Safety Architecture
Safety rules are **deterministic** and **always override** ML predictions:
- **Boot/Reset/Crash**: `GPIO14` has external 10kΩ pull-down; firmware initializes valve `OFF` before anything else.
- **Max Single-Run Duration**: Hard cap (e.g., 120 s per pulse, 600 s max continuous).
- **Daily Water Limit**: Hard cap in liters/day (e.g., 20 L/day for prototype bed).
- **Tank Empty**: Immediate valve `OFF` if tank-low switch triggers.
- **Flow Faults**:
  - *No flow while valve open* (after 5 s grace period) → close valve, latch fault.
  - *Flow detected while valve closed* → latch leak/stuck-valve fault, alert user.
- **Sensor Faults**: Disconnected (`< 0.1 V` or `> 3.2 V`), stuck (zero variance over `K` samples), or out-of-range → fall back to a conservative fixed schedule.
- **Watchdog Timer (WDT)**: ESP32 Task WDT (e.g., 10 s timeout) resets MCU if loop hangs; hardware pull-down keeps valve `OFF`.
- **Manual Override**: Physical button forces `OFF` (emergency stop) or manual pulse.

## 6. Shared Data Schema (Simulator & Firmware)
All logged records (CSV) use the same columns:
`timestamp_iso, soil_vwc_1, soil_vwc_2, soil_vwc_3, temp_c, humidity_pct, rain_detected, tank_ok, flow_lpm, valve_open, irrigation_liters, et0_mm_hr, fault_code`

## 7. Key Assumptions & Limitations
- **No real field data yet**: Stages 2–3 and 7 use a physics-based soil-water simulator; all simulated results will be explicitly labeled **SIMULATED**.
- **Prototype scale**: Designed for a small garden bed / pot array (12V DC valve/pump).
- **Hardware verification**: Physical ADC noise, flow-sensor calibration, and solenoid current draw cannot be verified without physical hardware.
