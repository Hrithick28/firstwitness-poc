from pathlib import Path
import tempfile
from app.db import init_db
from app.engine import IncidentEngine, RateLimitError
from app.models import (
    BystanderReportIn,
    DispatcherOverrideRequest,
    EntryChannel,
    HospitalActionRequest,
    IncidentState,
    SceneChecklist,
    SeverityLevel,
)


def _new_engine(tmpdir: str) -> IncidentEngine:
    db_file = Path(tmpdir) / "test.db"
    init_db(db_file)
    return IncidentEngine(db_path=db_file)


def test_duplicate_correlation_and_hospital_reroute():
    with tempfile.TemporaryDirectory() as tmpdir:
        eng = _new_engine(tmpdir)
        r1 = eng.ingest_report(
            BystanderReportIn(
                channel=EntryChannel.QR_HIGHWAY,
                reporter_token="w1",
                lat=12.7916,
                lon=78.7167,
                landmark_text="Ambur KM 149",
                checklist=SceneChecklist(heavy_bleeding=True, victim_count=1),
            )
        )
        r2 = eng.ingest_report(
            BystanderReportIn(
                channel=EntryChannel.TELEGRAM_SIM,
                reporter_token="w2",
                lat=12.7924,
                lon=78.7172,
                landmark_text="Ambur bypass",
                checklist=SceneChecklist(unconscious_or_breathing_issue=True, victim_count=2),
            )
        )
        assert r1["incident_id"] == r2["incident_id"]
        assert r2["duplicate_correlated"] is True
        assert r2["witness_report_count"] == 2
        assert r2["incident"]["severity"] == SeverityLevel.CRITICAL.value

        # Capability picker must skip HOSP-05 (Level III basic) and select Level I
        first_hosp = r2["incident"]["assigned_hospital_id"]
        assert first_hosp in ("HOSP-04", "HOSP-06")

        rerouted = eng.hospital_action(
            r1["incident_id"],
            HospitalActionRequest(hospital_id=first_hosp, accepted=False, reason="ICU full"),
        )
        assert rerouted["assigned_hospital_id"] != first_hosp
        assert rerouted["state"] == IncidentState.DISPATCH_PENDING.value


def test_dispatcher_override_and_rate_limit():
    with tempfile.TemporaryDirectory() as tmpdir:
        eng = _new_engine(tmpdir)
        res = eng.ingest_report(
            BystanderReportIn(
                reporter_token="disp-test",
                lat=12.9165,
                lon=79.1325,
                checklist=SceneChecklist(victim_count=1),
            )
        )
        assert res["incident"]["state"] == IncidentState.NEEDS_HUMAN_REVIEW.value
        ov = eng.dispatcher_override(
            res["incident_id"],
            DispatcherOverrideRequest(
                actor="Dispatcher-02",
                new_severity=SeverityLevel.SEVERE,
                reason="Confirmed fracture via 112 callback",
            ),
        )
        assert ov["severity"] == SeverityLevel.SEVERE.value
        assert ov["state"] == IncidentState.DISPATCH_ACKNOWLEDGED.value

        blocked = False
        for i in range(6):
            try:
                eng.ingest_report(
                    BystanderReportIn(
                        reporter_token="spam-user",
                        lat=12.51 + i * 0.05,
                        lon=78.21,
                        checklist=SceneChecklist(heavy_bleeding=True),
                    )
                )
            except RateLimitError:
                blocked = True
                break
        assert blocked is True


def test_out_of_corridor_ettimadai_routes_to_coimbatore_trauma():
    with tempfile.TemporaryDirectory() as tmpdir:
        eng = _new_engine(tmpdir)
        res = eng.ingest_report(
            BystanderReportIn(
                channel=EntryChannel.WEB_APP,
                reporter_token="ettimadai-user",
                lat=10.90287,
                lon=76.90492,
                landmark_text="Ettimadai, Coimbatore South, Coimbatore",
                checklist=SceneChecklist(
                    unconscious_or_breathing_issue=True,
                    heavy_bleeding=True,
                    head_or_spine_injury=True,
                    multiple_victims=True,
                    victim_count=2,
                ),
            )
        )
        inc = res["incident"]
        assert inc["nearest_node_id"] == "REGIONAL"
        top = inc["ranked_hospitals"][0]
        assert top["hospital_id"].startswith("REG-CBE-")
        assert "Coimbatore" in top["city"]
        assert 10.0 <= top["distance_km"] <= 35.0
        assert top["travel_minutes_estimated"] > 10.0
        assert inc["assigned_ambulance_id"] == "108-REGIONAL-ALS (Sim)"


def test_reset_password_pdf_export_and_ambulance_locator():
    from fastapi.testclient import TestClient
    from app.main import app

    c = TestClient(app)
    bad = c.post("/api/v1/system/reset", json={"password": "9999", "reseed_demo": False})
    assert bad.status_code == 403

    amb_resp = c.get("/api/v1/ambulances")
    assert amb_resp.status_code == 200
    ambs = amb_resp.json()["ambulances"]
    assert len(ambs) >= 3
    assert "google.com/maps" in ambs[0]["google_maps_route_url"]

    pdf_resp = c.get("/api/v1/reports/export-pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert pdf_resp.content[:4] == b"%PDF"

    # Verify correct password resets cleanly and re-seeds demo incidents
    ok_resp = c.post("/api/v1/system/reset", json={"password": "1028", "reseed_demo": True})
    assert ok_resp.status_code == 200
    assert ok_resp.json()["remaining_incidents"] == 3
