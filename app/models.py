"""Pydantic schemas and Open Incident Specification models for FirstWitness PoC."""

from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


class IncidentState(str, Enum):
    REPORTED = "REPORTED"
    VALIDATING = "VALIDATING"
    TRIAGING = "TRIAGING"
    DISPATCH_PENDING = "DISPATCH_PENDING"
    DISPATCH_ACKNOWLEDGED = "DISPATCH_ACKNOWLEDGED"
    AMBULANCE_ASSIGNED = "AMBULANCE_ASSIGNED"
    EN_ROUTE = "EN_ROUTE"
    AT_SCENE = "AT_SCENE"
    TRANSPORTING = "TRANSPORTING"
    CLOSED = "CLOSED"
    # Controlled exception states (Section 3.3)
    NEEDS_HUMAN_REVIEW = "NEEDS_HUMAN_REVIEW"
    DISPATCH_FAILED = "DISPATCH_FAILED"
    HOSPITAL_DECLINED = "HOSPITAL_DECLINED"


class SeverityLevel(str, Enum):
    CRITICAL = "CRITICAL"
    SEVERE = "SEVERE"
    MODERATE = "MODERATE"
    LOW = "LOW"


class EntryChannel(str, Enum):
    QR_HIGHWAY = "qr_highway"
    WEB_APP = "web_app"
    TELEGRAM_SIM = "telegram_sim"
    SMS_OFFLINE = "sms_offline"


class SceneChecklist(BaseModel):
    unconscious_or_breathing_issue: bool = False
    heavy_bleeding: bool = False
    trapped_in_vehicle: bool = False
    fire_or_fuel_leak: bool = False
    multiple_victims: bool = False
    head_or_spine_injury: bool = False
    suspected_fracture: bool = False
    chest_or_abdominal_trauma: bool = False
    high_speed_or_ejected: bool = False
    vulnerable_victim: bool = False
    victim_count: int = Field(default=1, ge=1, le=50)


class BystanderReportIn(BaseModel):
    channel: EntryChannel = EntryChannel.WEB_APP
    consent_accepted: bool = True
    anonymous_helper: bool = True
    reporter_token: str = Field(default="anon-browser", min_length=2, max_length=64)
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    landmark_text: str = Field(default="", max_length=240)
    checklist: SceneChecklist = Field(default_factory=SceneChecklist)
    voice_or_text_note: str = Field(default="", max_length=1000)
    language: str = Field(default="en", pattern="^(en|ta|hi)$")
    photo_filename: Optional[str] = None
    client_timestamp: Optional[str] = None
    skip_rate_limit: bool = False


class SmsEncodeRequest(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    checklist: SceneChecklist = Field(default_factory=SceneChecklist)
    landmark_short: str = Field(default="", max_length=240)


class SmsDecodeIngestRequest(BaseModel):
    sms_text: str = Field(..., min_length=10, max_length=160)
    reporter_token: str = Field(default="sms-gateway-sim", max_length=64)


class DispatcherOverrideRequest(BaseModel):
    actor: str = Field(..., min_length=2, max_length=80)
    new_severity: Optional[SeverityLevel] = None
    new_hospital_id: Optional[str] = None
    new_state: Optional[IncidentState] = None
    reason: str = Field(..., min_length=4, max_length=300)


class HospitalActionRequest(BaseModel):
    hospital_id: str
    accepted: bool
    reason: str = Field(default="", max_length=200)
    actor: str = Field(default="Hospital Desk (Simulated)", max_length=80)


class StateAdvanceRequest(BaseModel):
    target_state: IncidentState
    actor: str = Field(default="Dispatcher Console", max_length=80)
    note: str = Field(default="", max_length=240)


class SystemResetRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=32)
    reseed_demo: bool = False


class OpenIncidentPayload(BaseModel):
    """Open Incident Specification v1.0 (Section 3.5) for ERSS-112 compatible handoff."""
    spec_version: str = "1.0.0"
    simulation_notice: str = "SIMULATED_POC_ADAPTER_NOT_LIVE_112"
    incident_id: str
    reported_at_utc: str
    state: IncidentState
    location: Dict[str, Any]
    severity: SeverityLevel
    confidence: float
    victim_count: int
    hazards: List[str]
    triage_rationale: str
    recommended_hospital: Optional[Dict[str, Any]]
    consent_flags: Dict[str, Any]
    witness_report_count: int
