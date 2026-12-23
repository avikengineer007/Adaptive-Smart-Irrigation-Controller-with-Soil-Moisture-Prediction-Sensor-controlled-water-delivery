from control.controller import (
    DriftTracker,
    FaultCode,
    IrrigationController,
    ValveState,
    median_ema_filter,
    raw_to_vwc,
)


def test_median_ema_rejects_spike():
    samples = [0.22, 0.22, 0.23, 0.99, 0.21, 0.22, 0.22, 0.23, 0.22]
    val = median_ema_filter(samples, prev_ema=0.22, alpha=0.25)
    assert 0.21 <= val <= 0.23


def test_raw_to_vwc_bounds():
    assert raw_to_vwc(2.6) == 0.0
    assert abs(raw_to_vwc(1.2) - 0.45) < 1e-6


def test_safety_tank_empty_overrides_ml():
    ctrl = IrrigationController()
    open_valve = ctrl.step(
        dt_s=10.0, vwc_now=0.15, vwc_pred_6h=0.12, rain_detected=False, tank_ok=False, flow_lpm=0.0
    )
    assert open_valve is False
    assert ctrl.fault == FaultCode.TANK_EMPTY
    assert ctrl.state == ValveState.FAULT_LOCKOUT


def test_safety_no_flow_while_open():
    ctrl = IrrigationController()
    assert ctrl.step(1.0, 0.15, 0.14, False, True, 0.0) is True
    # After grace period (5s), 0 flow triggers fault
    assert ctrl.step(6.0, 0.15, 0.14, False, True, 0.0) is False
    assert ctrl.fault == FaultCode.NO_FLOW_WHILE_OPEN


def test_safety_flow_while_closed():
    ctrl = IrrigationController()
    assert ctrl.step(1.0, 0.25, 0.25, False, True, 1.5) is False
    assert ctrl.fault == FaultCode.FLOW_WHILE_CLOSED


def test_pulse_and_soak_transitions():
    ctrl = IrrigationController()
    assert ctrl.step(10.0, 0.18, 0.17, False, True, 0.0) is True
    # Exceed max_single_run_s (120s) -> SOAKING
    assert ctrl.step(125.0, 0.19, 0.18, False, True, 2.0) is False
    assert ctrl.state == ValveState.SOAKING


def test_drift_tracker_flags_high_error():
    dt = DriftTracker(window=10, mae_threshold=0.02)
    for _ in range(6):
        flagged = dt.update(0.25, 0.20)
    assert flagged is True
