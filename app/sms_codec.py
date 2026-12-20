"""Compact <=160 character SMS report encoder/decoder with CRC16 validation (Section 3.6)."""

import binascii
import re
from typing import Dict, Tuple
from app.models import SceneChecklist


PREFIX = "FW1"


def _crc16_hex(payload: str) -> str:
    crc = binascii.crc_hqx(payload.encode("ascii"), 0xFFFF)
    return f"{crc:04X}"


def encode_sms_report(
    lat: float,
    lon: float,
    checklist: SceneChecklist,
    landmark_short: str = "",
) -> str:
    """Encode essential crash fields into a compact <=160 char ASCII SMS string."""
    flags = "".join(
        "1" if val else "0"
        for val in (
            checklist.unconscious_or_breathing_issue,
            checklist.heavy_bleeding,
            checklist.trapped_in_vehicle,
            checklist.fire_or_fuel_leak,
            checklist.multiple_victims,
            checklist.head_or_spine_injury,
            checklist.suspected_fracture,
            checklist.chest_or_abdominal_trauma,
            checklist.high_speed_or_ejected,
            checklist.vulnerable_victim,
        )
    )
    clean_landmark = re.sub(r"[^A-Za-z0-9 \-]", "", landmark_short).strip()[:20]
    body = f"{PREFIX}|{lat:.5f}|{lon:.5f}|{flags}|{checklist.victim_count}|{clean_landmark}"
    crc = _crc16_hex(body)
    sms = f"{body}|{crc}"
    if len(sms) > 160:
        raise ValueError(f"Encoded SMS exceeds 160 chars ({len(sms)})")
    return sms


def decode_sms_report(sms_text: str) -> Tuple[bool, Dict]:
    """Decode and verify CRC16 of a compact SMS report code (supports 5-bit & 10-bit flags)."""
    raw = sms_text.strip()
    if len(raw) > 160:
        return False, {"error": "SMS exceeds 160-character limit"}

    parts = raw.split("|")
    if len(parts) != 7 or parts[0] != PREFIX:
        return False, {"error": "Invalid format; expected FW1|lat|lon|flags|victims|landmark|CRC"}

    _, lat_s, lon_s, flags_s, victims_s, landmark, crc_s = parts
    body = "|".join(parts[:6])
    expected_crc = _crc16_hex(body)
    if crc_s.upper() != expected_crc:
        return False, {"error": f"Checksum mismatch (got {crc_s}, expected {expected_crc})"}

    try:
        lat = float(lat_s)
        lon = float(lon_s)
        victims = int(victims_s)
    except ValueError:
        return False, {"error": "Invalid numeric coordinate or victim count"}

    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return False, {"error": "Coordinates out of geographic range"}
    if len(flags_s) not in (5, 10) or any(c not in ("0", "1") for c in flags_s):
        return False, {"error": "Invalid checklist flags (expected 5 or 10 bits)"}
    if not (1 <= victims <= 50):
        return False, {"error": "Victim count out of range (1-50)"}

    padded = flags_s.ljust(10, "0")
    checklist = SceneChecklist(
        unconscious_or_breathing_issue=padded[0] == "1",
        heavy_bleeding=padded[1] == "1",
        trapped_in_vehicle=padded[2] == "1",
        fire_or_fuel_leak=padded[3] == "1",
        multiple_victims=padded[4] == "1",
        head_or_spine_injury=padded[5] == "1",
        suspected_fracture=padded[6] == "1",
        chest_or_abdominal_trauma=padded[7] == "1",
        high_speed_or_ejected=padded[8] == "1",
        vulnerable_victim=padded[9] == "1",
        victim_count=victims,
    )
    return True, {
        "lat": lat,
        "lon": lon,
        "checklist": checklist,
        "landmark_text": landmark,
        "raw_sms_code": raw,
    }
