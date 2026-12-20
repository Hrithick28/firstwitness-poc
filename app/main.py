"""FastAPI application entry point for FirstWitness PoC."""

import os
from typing import List, Optional
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import BASE_DIR, DB_PATH, STAGE_LABELS, SYSTEM_RESET_PASSWORD, UPLOAD_DIR
from app.coverage import CorridorNetwork
from app.db import init_db
from app.engine import IncidentEngine, RateLimitError
from app.evaluator import run_evaluation_suite
from app.models import (
    BystanderReportIn,
    DispatcherOverrideRequest,
    EntryChannel,
    HospitalActionRequest,
    SceneChecklist,
    SmsDecodeIngestRequest,
    SmsEncodeRequest,
    StateAdvanceRequest,
    SystemResetRequest,
)
from app.pdf_export import generate_patients_status_pdf
from app.privacy import process_uploaded_photo
from app.sms_codec import decode_sms_report, encode_sms_report


app = FastAPI(
    title="FirstWitness — ERSS-112 Compatible Post-Crash Intelligence PoC",
    version="1.0.0",
    description=(
        "Road Safety Innovation Challenge & Hackathon 2027 (Theme 3). "
        "Note: ERSS-112 dispatch handoff, SMS gateway, and ambulance movement are simulated in this PoC."
    ),
)

_is_fresh_db = not DB_PATH.exists()
init_db()
network = CorridorNetwork()
engine = IncidentEngine(network=network)
if _is_fresh_db and os.getenv("FW_AUTO_SEED", "1") == "1":
    from scripts.seed_demo import seed
    seed()

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
app.mount("/uploads", StaticFiles(directory=str(UPLOAD_DIR)), name="uploads")


@app.middleware("http")
async def no_cache_ui(request: Request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={"stage_labels": STAGE_LABELS, "corridor_name": network.raw["corridor_name"]},
    )


@app.get("/api/v1/health")
def health():
    return {"status": "ok", "stage_labels": STAGE_LABELS}


@app.get("/api/v1/corridor")
def get_corridor():
    return {
        "corridor_name": network.raw["corridor_name"],
        "assumptions": network.assumptions,
        "nodes": list(network.nodes.values()),
        "hospitals": network.hospitals,
        "baseline_ambulances": network.baseline_ambulances,
    }


@app.post("/api/v1/reports")
def submit_report(report: BystanderReportIn):
    try:
        return engine.ingest_report(report)
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/reports/with-photo")
async def submit_report_with_photo(
    channel: EntryChannel = Form(EntryChannel.WEB_APP),
    consent_accepted: bool = Form(True),
    anonymous_helper: bool = Form(True),
    reporter_token: str = Form("anon-browser"),
    lat: float = Form(...),
    lon: float = Form(...),
    landmark_text: str = Form(""),
    unconscious_or_breathing_issue: bool = Form(False),
    heavy_bleeding: bool = Form(False),
    trapped_in_vehicle: bool = Form(False),
    fire_or_fuel_leak: bool = Form(False),
    multiple_victims: bool = Form(False),
    head_or_spine_injury: bool = Form(False),
    suspected_fracture: bool = Form(False),
    chest_or_abdominal_trauma: bool = Form(False),
    high_speed_or_ejected: bool = Form(False),
    vulnerable_victim: bool = Form(False),
    victim_count: int = Form(1),
    voice_or_text_note: str = Form(""),
    language: str = Form("en"),
    skip_rate_limit: bool = Form(False),
    photo: Optional[UploadFile] = File(None),
):
    photo_meta = None
    if photo is not None and photo.filename:
        raw_bytes = await photo.read()
        if raw_bytes:
            photo_meta = process_uploaded_photo(raw_bytes, photo.filename)

    report = BystanderReportIn(
        channel=channel,
        consent_accepted=consent_accepted,
        anonymous_helper=anonymous_helper,
        reporter_token=reporter_token,
        lat=lat,
        lon=lon,
        landmark_text=landmark_text,
        checklist=SceneChecklist(
            unconscious_or_breathing_issue=unconscious_or_breathing_issue,
            heavy_bleeding=heavy_bleeding,
            trapped_in_vehicle=trapped_in_vehicle,
            fire_or_fuel_leak=fire_or_fuel_leak,
            multiple_victims=multiple_victims,
            head_or_spine_injury=head_or_spine_injury,
            suspected_fracture=suspected_fracture,
            chest_or_abdominal_trauma=chest_or_abdominal_trauma,
            high_speed_or_ejected=high_speed_or_ejected,
            vulnerable_victim=vulnerable_victim,
            victim_count=victim_count,
        ),
        voice_or_text_note=voice_or_text_note,
        language=language,
        photo_filename=photo_meta["stored_filename"] if photo_meta else None,
        skip_rate_limit=skip_rate_limit,
    )
    try:
        res = engine.ingest_report(report, photo_meta=photo_meta)
        res["photo_privacy"] = photo_meta
        return res
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/v1/sms/encode")
def sms_encode(req: SmsEncodeRequest):
    sms = encode_sms_report(req.lat, req.lon, req.checklist, req.landmark_short)
    return {"sms_text": sms, "length": len(sms), "max_length": 160}


@app.post("/api/v1/sms/decode-ingest")
def sms_decode_ingest(req: SmsDecodeIngestRequest):
    ok, decoded = decode_sms_report(req.sms_text)
    if not ok:
        raise HTTPException(status_code=400, detail=decoded["error"])
    report = BystanderReportIn(
        channel=EntryChannel.SMS_OFFLINE,
        consent_accepted=True,
        anonymous_helper=True,
        reporter_token=req.reporter_token,
        lat=decoded["lat"],
        lon=decoded["lon"],
        landmark_text=decoded["landmark_text"],
        checklist=decoded["checklist"],
        voice_or_text_note="Decoded from compact SMS fallback gateway (simulated)",
    )
    try:
        res = engine.ingest_report(report, raw_sms_code=decoded["raw_sms_code"])
        inc = res["incident"]
        top_hosp = inc["ranked_hospitals"][0]["name"] if inc.get("ranked_hospitals") else "Pending"
        res["decoded_sms"] = {"raw": decoded["raw_sms_code"], "length": len(decoded["raw_sms_code"])}
        res["delivery_receipt"] = {
            "report_id": res["report_id"],
            "incident_id": res["incident_id"],
            "received_at_utc": inc["updated_at"],
            "checksum_verified": True,
            "destination": "FirstWitness Incident Engine -> Dispatcher Queue (Simulated ERSS-112)",
            "matched_hospital": top_hosp,
            "duplicate_correlated": res["duplicate_correlated"],
        }
        return res
    except RateLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc))


@app.get("/api/v1/sms/receipts")
def list_sms_receipts():
    """Return all received SMS fallback reports with timestamp, target incident, and status."""
    incidents = engine.list_incidents()
    receipts = []
    for inc in incidents:
        top_hosp = inc["ranked_hospitals"][0]["name"] if inc.get("ranked_hospitals") else "Pending"
        for r in inc["witness_reports"]:
            if r["channel"] == EntryChannel.SMS_OFFLINE.value or r.get("raw_sms_code"):
                receipts.append({
                    "report_id": r["report_id"],
                    "incident_id": inc["incident_id"],
                    "received_at_utc": r["received_at"],
                    "raw_sms_code": r.get("raw_sms_code"),
                    "landmark": r.get("landmark_text") or inc["landmark_text"],
                    "incident_state": inc["state"],
                    "matched_hospital": top_hosp,
                    "destination": "Dispatcher Queue (Simulated ERSS-112)",
                })
    receipts.sort(key=lambda x: x["received_at_utc"], reverse=True)
    return {"receipts": receipts}


@app.get("/api/v1/incidents")
def list_incidents():
    return {"incidents": engine.list_incidents()}


@app.get("/api/v1/incidents/{incident_id}")
def get_incident(incident_id: str):
    inc = engine.get_incident(incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    return inc


@app.get("/api/v1/erss/payload/{incident_id}")
def get_erss_payload(incident_id: str):
    inc = engine.get_incident(incident_id)
    if not inc:
        raise HTTPException(status_code=404, detail="Incident not found")
    return JSONResponse(content=inc["erss_payload"])


@app.post("/api/v1/incidents/{incident_id}/hospital-action")
def hospital_action(incident_id: str, req: HospitalActionRequest):
    try:
        return engine.hospital_action(incident_id, req)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/v1/incidents/{incident_id}/override")
def dispatcher_override(incident_id: str, req: DispatcherOverrideRequest):
    try:
        return engine.dispatcher_override(incident_id, req)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.post("/api/v1/incidents/{incident_id}/advance")
def advance_state(incident_id: str, req: StateAdvanceRequest):
    try:
        return engine.advance_state(incident_id, req)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/v1/dashboard/metrics")
def dashboard_metrics():
    return engine.get_dashboard_metrics()


@app.get("/api/v1/coverage")
def coverage_map(
    extra_nodes: Optional[str] = Query(default="", description="Comma-separated node IDs, e.g. N08,N14"),
    recommend_k: int = Query(default=2, ge=1, le=4),
):
    extra = [x.strip() for x in extra_nodes.split(",") if x.strip()] if extra_nodes else []
    valid_extra = [x for x in extra if x in network.nodes]
    return network.analyze_golden_hour_coverage(extra_ambulance_nodes=valid_extra, recommend_k=recommend_k)


@app.post("/api/v1/evaluate")
def run_evaluation():
    return run_evaluation_suite()


@app.get("/api/v1/ambulances")
def get_ambulances():
    return {
        "ambulances": engine.get_ambulance_statuses(),
        "incidents": engine.list_incidents(),
    }


@app.get("/api/v1/reports/export-pdf")
def export_patients_pdf():
    incidents = engine.list_incidents()
    pdf_bytes = generate_patients_status_pdf(incidents)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="FirstWitness_Patients_Status_Report.pdf"'},
    )


@app.post("/api/v1/system/reset")
def reset_system(req: SystemResetRequest):
    if req.password != SYSTEM_RESET_PASSWORD:
        raise HTTPException(status_code=403, detail="Invalid system reset password.")
    return engine.reset_system(reseed_demo=req.reseed_demo)
