# Adaptive Smart Irrigation Controller with Soil-Moisture Prediction

An offline-first, sensor-driven smart irrigation controller for **ESP32** (12V DC prototype scale) that samples soil moisture at 3 depths, forecasts moisture 1h/6h/24h ahead, and delivers water in pulse-and-soak cycles under deterministic safety interlocks.

## Project Structure
- [docs/architecture.md](docs/architecture.md) — System architecture, pinout, and assumptions (Stage 1)
- [docs/wiring_and_bom.md](docs/wiring_and_bom.md) — Wiring guide & BOM in INR
- [sim/soil_simulator.py](sim/soil_simulator.py) — Physics-based soil-water simulator (**SIMULATED DATA**)
- [ml/train_and_evaluate.py](ml/train_and_evaluate.py) — Baselines vs. ML models & C header export
- [control/controller.py](control/controller.py) — Pulse-and-soak controller, safety interlocks, drift tracker
- [firmware/src/main.cpp](firmware/src/main.cpp) — ESP32 PlatformIO firmware
- [dashboard/index.html](dashboard/index.html) — Offline HTML/JS dashboard
- [eval/run_benchmark.py](eval/run_benchmark.py) — 30-day closed-loop benchmark (**SIMULATED**)
- [tests/](tests/) — Unit tests (`pytest`)

## Quickstart
```bash
python -m pytest -v
python -m sim.soil_simulator
python -m ml.train_and_evaluate
python -m eval.run_benchmark
```
Open `dashboard/index.html` in any browser and load `sim/simulated_soil_data.csv`.

## Limitations & Honesty
- **Simulated Data Only**: No physical field data has been collected yet; all ML metrics and benchmark results are from `sim/soil_simulator.py` and are labeled **SIMULATED**.
- **Hardware Verification**: Physical ADC noise, capacitive sensor gravimetric calibration, solenoid current draw, and YF-S201 flow-pulse calibration cannot be verified without physical hardware.
