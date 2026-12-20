from app.models import SceneChecklist
from app.sms_codec import decode_sms_report, encode_sms_report


def test_sms_roundtrip_under_160_chars():
    cl = SceneChecklist(
        unconscious_or_breathing_issue=True,
        heavy_bleeding=True,
        trapped_in_vehicle=False,
        fire_or_fuel_leak=False,
        multiple_victims=True,
        victim_count=3,
    )
    sms = encode_sms_report(12.79160, 78.71670, cl, "NH48 Ambur KM149")
    assert len(sms) <= 160
    ok, data = decode_sms_report(sms)
    assert ok is True
    assert data["checklist"].unconscious_or_breathing_issue is True
    assert data["checklist"].heavy_bleeding is True
    assert data["checklist"].victim_count == 3


def test_sms_roundtrip_10_flags():
    cl = SceneChecklist(
        unconscious_or_breathing_issue=True,
        heavy_bleeding=True,
        head_or_spine_injury=True,
        suspected_fracture=True,
        chest_or_abdominal_trauma=True,
        high_speed_or_ejected=True,
        vulnerable_victim=True,
        multiple_victims=True,
        victim_count=2,
    )
    sms = encode_sms_report(10.90287, 76.90492, cl, "Ettimadai NH544")
    assert len(sms) <= 160
    ok, data = decode_sms_report(sms)
    assert ok is True
    assert data["checklist"].head_or_spine_injury is True
    assert data["checklist"].suspected_fracture is True
    assert data["checklist"].vulnerable_victim is True


def test_sms_rejects_tampered_checksum():
    cl = SceneChecklist(heavy_bleeding=True, victim_count=1)
    sms = encode_sms_report(12.91650, 79.13250, cl, "Vellore")
    tampered = sms[:-1] + ("0" if sms[-1] != "0" else "1")
    ok, err = decode_sms_report(tampered)
    assert ok is False
    assert "Checksum" in err["error"]
