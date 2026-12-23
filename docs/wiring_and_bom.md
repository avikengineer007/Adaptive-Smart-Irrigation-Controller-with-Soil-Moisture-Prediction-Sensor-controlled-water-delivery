# Wiring Diagram & Bill of Materials (Prototype Scale, 12V DC Only)

## Wiring Summary (ESP32 DevKit v1)
- **Soil Moisture 1–3 (Capacitive v1.2)**: `VCC → 3.3V`, `GND → GND`, `AOUT → GPIO32, GPIO33, GPIO34` (ADC1).
- **BME280 (I2C)**: `VCC → 3.3V`, `GND → GND`, `SDA → GPIO21`, `SCL → GPIO22`.
- **Rain Sensor**: `VCC → 3.3V`, `GND → GND`, `DO → GPIO25`.
- **Tank Float Switch**: One lead → `GND`, other lead → `GPIO26` (`INPUT_PULLUP`).
- **YF-S201 Flow Sensor**: `VCC → 5V`, `GND → GND`, `SIGNAL → GPIO27` (via 10k/20k voltage divider to 3.3V).
- **12V Solenoid Valve / Pump**:
  - `12V+ → Valve(+)`, `Valve(-) → IRLZ44N Drain`.
  - `1N5819 / 1N4007` flyback diode across `Valve(+)` and `Valve(-)` (cathode to `12V+`).
  - `IRLZ44N Gate → GPIO14` (with `10kΩ` pull-down resistor to `GND` so valve is **OFF** on boot/reset).
  - `IRLZ44N Source → GND`.
- **Manual Override Button**: `GPIO13 → Button → GND` (`INPUT_PULLUP`).
- **Power**: `12V 2A DC Adapter` → Valve + `LM2596 Buck Converter (5V)` → ESP32 `VIN`. **No mains wiring.**

## Bill of Materials (Approximate INR Prices)
| Item | Qty | Approx. Price (INR) |
|---|---:|---:|
| ESP32 DevKit v1 | 1 | ₹450 |
| Capacitive Soil Moisture Sensor v1.2 | 3 | ₹360 |
| BME280 Temp/Humidity/Pressure Module | 1 | ₹250 |
| Raindrop Sensor Module | 1 | ₹80 |
| Tank Float Switch | 1 | ₹120 |
| YF-S201 Hall-Effect Flow Sensor | 1 | ₹280 |
| 12V DC Solenoid Valve (1/2") or DC Pump | 1 | ₹450 |
| IRLZ44N MOSFET + 1N4007 Diode + Resistors | 1 set | ₹80 |
| LM2596 Buck Converter (12V → 5V) | 1 | ₹90 |
| 12V 2A DC Power Adapter | 1 | ₹350 |
| Breadboard, Jumper Wires, Enclosure | 1 set | ₹300 |
| **Total** | | **~₹2,810** |
