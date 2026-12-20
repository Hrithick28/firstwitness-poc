"""Configuration and explicit implementation-stage metadata for FirstWitness PoC."""

from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
UPLOAD_DIR = BASE_DIR / "uploads"
DB_PATH = BASE_DIR / "firstwitness_poc.db"

UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Duplicate correlation window (Section 3.2)
DUPLICATE_RADIUS_METERS = 500.0
DUPLICATE_WINDOW_MINUTES = 15

# Misuse / rate limiting (Section 4)
RATE_LIMIT_MAX_REPORTS = 5
RATE_LIMIT_WINDOW_SECONDS = 120

# Privacy retention policy (Section 3.9)
MEDIA_RETENTION_HOURS = 24

# Golden hour window
GOLDEN_HOUR_MINUTES = 60

# System reset access code
SYSTEM_RESET_PASSWORD = "1028"

# Explicit stage boundary tags (Section 3.8 & Section 6)
STAGE_LABELS = {
    "bystander_capture": "PoC",
    "misuse_guard_and_correlation": "PoC",
    "checklist_hybrid_triage": "PoC",
    "incident_management_engine": "PoC",
    "hospital_capability_picker": "PoC",
    "dispatcher_console_override": "PoC",
    "erss_dispatch_adapter": "PoC (Simulated)",
    "ambulance_tracking_eta": "PoC (Simulated)",
    "sms_offline_gateway": "PoC with simulated gateway",
    "golden_hour_coverage_map": "PoC",
    "local_responder_and_family_notify": "Pitch",
    "oem_telematics_and_live_112": "Roadmap",
}
