import numpy as np
from sim.soil_simulator import SoilWaterSimulator, hargreaves_et0_mm_hr


def test_hargreaves_et0_non_negative():
    assert hargreaves_et0_mm_hr(25.0, 18.0, 32.0) > 0.0
    assert hargreaves_et0_mm_hr(20.0, 20.0, 20.0) == 0.0


def test_simulator_outputs_schema_and_bounds():
    sim = SoilWaterSimulator(seed=7)
    df = sim.generate_dataset(days=3)
    assert df.attrs.get("simulated") is True
    expected_cols = {
        "timestamp_iso",
        "soil_vwc_1",
        "soil_vwc_2",
        "soil_vwc_3",
        "temp_c",
        "humidity_pct",
        "rain_detected",
        "tank_ok",
        "flow_lpm",
        "valve_open",
        "irrigation_liters",
        "et0_mm_hr",
        "fault_code",
    }
    assert expected_cols.issubset(set(df.columns))
    assert (df["soil_vwc_1"] >= 0.0).all() and (df["soil_vwc_1"] <= 0.55).all()
    assert len(df) == 3 * 24 * 4
