"""Seed realistic demo incidents into the local SQLite database."""

from app.db import init_db
from app.engine import IncidentEngine
from app.models import (
    BystanderReportIn,
    EntryChannel,
    HospitalActionRequest,
    IncidentState,
    SceneChecklist,
    StateAdvanceRequest,
)
from app.sms_codec import decode_sms_report, encode_sms_report


def seed():
    init_db()
    eng = IncidentEngine()

    # Incident 1: Multi-witness severe crash at Ambur (NH-48 KM 149) with hospital reroute
    r1 = eng.ingest_report(
        BystanderReportIn(
            channel=EntryChannel.QR_HIGHWAY,
            reporter_token="seed-witness-1",
            lat=12.79160,
            lon=78.71670,
            landmark_text="NH-48 Ambur Bypass KM 149",
            checklist=SceneChecklist(heavy_bleeding=True, multiple_victims=True, victim_count=2),
            voice_or_text_note="Car hit median divider, two injured, heavy leg bleeding.",
            skip_rate_limit=True,
        )
    )
    eng.ingest_report(
        BystanderReportIn(
            channel=EntryChannel.TELEGRAM_SIM,
            reporter_token="seed-witness-2",
            lat=12.79230,
            lon=78.71720,
            landmark_text="Near Ambur toll approach",
            checklist=SceneChecklist(unconscious_or_breathing_issue=True, heavy_bleeding=True, victim_count=2),
            voice_or_text_note="Driver unresponsive inside cab.",
            skip_rate_limit=True,
        )
    )
    inc1_id = r1["incident_id"]
    first_hosp = r1["incident"]["assigned_hospital_id"]
    eng.hospital_action(
        inc1_id,
        HospitalActionRequest(hospital_id=first_hosp, accepted=False, reason="Simulated: Trauma Bay 1 occupied"),
    )
    inc1_after = eng.get_incident(inc1_id)
    eng.hospital_action(
        inc1_id,
        HospitalActionRequest(hospital_id=inc1_after["assigned_hospital_id"], accepted=True, reason="Simulated: Trauma Bay ready"),
    )
    eng.advance_state(inc1_id, StateAdvanceRequest(target_state=IncidentState.AMBULANCE_ASSIGNED))
    eng.advance_state(inc1_id, StateAdvanceRequest(target_state=IncidentState.EN_ROUTE))

    # Incident 2: Rural Chengam Spur SMS offline fallback report
    sms_str = encode_sms_report(
        12.30940,
        78.79500,
        SceneChecklist(heavy_bleeding=True, trapped_in_vehicle=True, victim_count=1),
        "Chengam SH9 KM42",
    )
    _, dec = decode_sms_report(sms_str)
    eng.ingest_report(
        BystanderReportIn(
            channel=EntryChannel.SMS_OFFLINE,
            reporter_token="seed-sms-1",
            lat=dec["lat"],
            lon=dec["lon"],
            landmark_text=dec["landmark_text"],
            checklist=dec["checklist"],
            voice_or_text_note="Decoded from compact SMS fallback gateway (simulated)",
            skip_rate_limit=True,
        ),
        raw_sms_code=sms_str,
    )

    # Incident 3: Ambiguous report triggering 112 fallback & human review
    eng.ingest_report(
        BystanderReportIn(
            channel=EntryChannel.WEB_APP,
            reporter_token="seed-ambig-1",
            lat=12.90560,
            lon=79.46140,
            landmark_text="Kaveripakkam service road",
            checklist=SceneChecklist(victim_count=1),
            voice_or_text_note="",
            skip_rate_limit=True,
        )
    )
    print("Seeded 3 demo incidents (including correlated multi-witness & SMS fallback).")


if __name__ == "__main__":
    seed()
