"""Central Incident Management Engine for FirstWitness PoC (Sections 3.1–3.7, 5)."""

import json
import sqlite3
import time
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Tuple

from app.config import (
    DATA_DIR,
    DUPLICATE_RADIUS_METERS,
    DUPLICATE_WINDOW_MINUTES,
    GOLDEN_HOUR_MINUTES,
    RATE_LIMIT_MAX_REPORTS,
    RATE_LIMIT_WINDOW_SECONDS,
    STAGE_LABELS,
    UPLOAD_DIR,
)
from app.coverage import CorridorNetwork, haversine_meters
from app.db import get_conn
from app.models import (
    BystanderReportIn,
    DispatcherOverrideRequest,
    HospitalActionRequest,
    IncidentState,
    OpenIncidentPayload,
    SceneChecklist,
    SeverityLevel,
    StateAdvanceRequest,
)
from app.triage import evaluate_triage, get_first_aid_steps


_SEVERITY_RANK = {
    SeverityLevel.LOW.value: 1,
    SeverityLevel.MODERATE.value: 2,
    SeverityLevel.SEVERE.value: 3,
    SeverityLevel.CRITICAL.value: 4,
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(dt: Optional[datetime] = None) -> str:
    return (dt or _utc_now()).isoformat()


class RateLimitError(Exception):
    pass


CORRIDOR_MAX_SNAP_METERS = 35000.0


class IncidentEngine:
    def __init__(self, network: Optional[CorridorNetwork] = None, db_path=None):
        self.network = network or CorridorNetwork()
        self.db_path = db_path
        reg_path = DATA_DIR / "regional_hospitals.json"
        with open(reg_path, "r", encoding="utf-8") as f:
            self.regional_hospitals: List[Dict] = json.load(f)
        self._osm_cache: Dict[str, List[Dict]] = {}

    def _conn(self):
        return get_conn(self.db_path) if self.db_path else get_conn()

    def _next_incident_id(self, conn: sqlite3.Connection) -> str:
        row = conn.execute("SELECT COUNT(*) AS c FROM incidents").fetchone()
        seq = (row["c"] if row else 0) + 1
        return f"FW-2026-{seq:04d}"

    def _log_event(
        self,
        conn: sqlite3.Connection,
        incident_id: str,
        actor: str,
        action: str,
        from_state: Optional[str],
        to_state: Optional[str],
        details: Dict,
    ) -> None:
        conn.execute(
            """
            INSERT INTO event_logs (incident_id, timestamp_utc, actor, action, from_state, to_state, details_json)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (incident_id, _utc_iso(), actor, action, from_state, to_state, json.dumps(details)),
        )

    def _check_rate_limit(self, conn: sqlite3.Connection, reporter_token: str) -> None:
        now = time.time()
        cutoff = now - RATE_LIMIT_WINDOW_SECONDS
        conn.execute("DELETE FROM rate_limits WHERE submitted_epoch < ?", (cutoff,))
        cnt = conn.execute(
            "SELECT COUNT(*) AS c FROM rate_limits WHERE reporter_token = ?",
            (reporter_token,),
        ).fetchone()["c"]
        if cnt >= RATE_LIMIT_MAX_REPORTS:
            raise RateLimitError(
                f"Misuse guard: reporter '{reporter_token}' exceeded {RATE_LIMIT_MAX_REPORTS} reports in {RATE_LIMIT_WINDOW_SECONDS}s."
            )
        conn.execute(
            "INSERT INTO rate_limits (reporter_token, submitted_epoch) VALUES (?, ?)",
            (reporter_token, now),
        )

    def _lookup_osm_hospitals(self, lat: float, lon: float) -> List[Dict]:
        """Lightweight cached Nominatim search when crash is outside curated corridors."""
        key = f"{round(lat, 2)}_{round(lon, 2)}"
        if key in self._osm_cache:
            return self._osm_cache[key]
        skip_terms = (
            "ayurveda", "ayurvedic", "homeo", "siddha", "dental", "eye", "vision",
            "fertility", "ivf", "maternity", "skin", "derma", "vet", "animal", "pet", "child"
        )
        found: List[Dict] = []
        try:
            d = 0.25
            params = urllib.parse.urlencode({
                "q": "hospital",
                "format": "jsonv2",
                "bounded": 1,
                "limit": 12,
                "viewbox": f"{lon - d},{lat + d},{lon + d},{lat - d}",
            })
            req = urllib.request.Request(
                f"https://nominatim.openstreetmap.org/search?{params}",
                headers={"User-Agent": "FirstWitnessPoC/1.0"},
            )
            with urllib.request.urlopen(req, timeout=3.0) as resp:
                rows = json.loads(resp.read().decode("utf-8"))
                for idx, item in enumerate(rows):
                    name = item.get("name") or item.get("display_name", "").split(",")[0]
                    if not name:
                        continue
                    if any(term in name.lower() for term in skip_terms):
                        continue
                    display = item.get("display_name", "")
                    parts = [p.strip() for p in display.split(",") if p.strip()]
                    city = parts[1] if len(parts) > 1 else "Nearby"
                    found.append({
                        "id": f"OSM-{idx+1:02d}",
                        "name": f"{name} (OSM Nearby)",
                        "city": city,
                        "address": ", ".join(parts[:4]),
                        "lat": float(item["lat"]),
                        "lon": float(item["lon"]),
                        "trauma_level": "Unverified Tier",
                        "capabilities": ["basic_stabilization", "icu"],
                        "icu_beds_available_simulated": 2,
                        "is_simulated_availability": True,
                    })
        except Exception:
            pass
        self._osm_cache[key] = found
        return found

    def rank_hospitals(
        self,
        nearest_node_id: str,
        required_capabilities: List[str],
        severity: str,
        declined_ids: Optional[List[str]] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
    ) -> List[Dict]:
        """Rank hospitals by trauma capability match first, then road travel time.

        Uses the NH-48 road graph when the crash is within 35 km of the curated corridor;
        otherwise uses regional trauma hospitals (and live OSM fallback) with real distances.
        """
        declined = set(declined_ids or [])
        ranked: List[Dict] = []
        req_set = set(required_capabilities)
        needs_high_trauma = severity in (SeverityLevel.CRITICAL.value, SeverityLevel.SEVERE.value)

        in_corridor = nearest_node_id in self.network.nodes
        node_dist_m = 0.0
        if in_corridor and lat is not None and lon is not None:
            n = self.network.nodes[nearest_node_id]
            node_dist_m = haversine_meters(lat, lon, n["lat"], n["lon"])
            in_corridor = node_dist_m <= CORRIDOR_MAX_SNAP_METERS

        if in_corridor:
            access_km = round((node_dist_m / 1000.0) * 1.25, 1)
            access_min = round((access_km / 45.0) * 60.0, 1)
            for h in self.network.hospitals:
                if h["id"] in declined:
                    continue
                h_node = self.network.nodes[h["node_id"]]
                graph_min, graph_km = self.network.shortest_travel_minutes(nearest_node_id, h["node_id"])
                travel_min = round(graph_min + access_min, 1)
                dist_km = round(graph_km + access_km, 1)
                cap_set = set(h["capabilities"])
                matched = sorted(req_set & cap_set)
                missing = sorted(req_set - cap_set)
                match_ratio = len(matched) / max(1, len(req_set))

                level_bonus = {"Level I": 35.0, "Level II": 24.0, "Level III": 5.0}.get(h["trauma_level"], 0.0)
                if needs_high_trauma and h["trauma_level"] == "Level III":
                    level_bonus -= 25.0
                bed_bonus = 6.0 if h["icu_beds_available_simulated"] > 0 else -12.0
                score = round((match_ratio * 60.0) + level_bonus + bed_bonus - (travel_min * 0.45), 1)

                ranked.append({
                    "hospital_id": h["id"],
                    "name": h["name"],
                    "node_id": h["node_id"],
                    "lat": h_node["lat"],
                    "lon": h_node["lon"],
                    "city": h_node["name"],
                    "address": f"{h_node['road']}, {h_node['name']}",
                    "trauma_level": h["trauma_level"],
                    "capabilities": h["capabilities"],
                    "matched_capabilities": matched,
                    "missing_capabilities": missing,
                    "travel_minutes_estimated": max(1.0, travel_min) if dist_km > 0.2 else travel_min,
                    "distance_km": dist_km,
                    "icu_beds_available_simulated": h["icu_beds_available_simulated"],
                    "is_simulated_availability": h["is_simulated_availability"],
                    "score": score,
                })
        else:
            # Crash outside NH-48 PoC corridor: evaluate regional trauma centers near (lat, lon)
            candidates = []
            for rh in self.regional_hospitals:
                if rh["id"] in declined:
                    continue
                straight_km = haversine_meters(lat, lon, rh["lat"], rh["lon"]) / 1000.0
                if straight_km <= 85.0:
                    candidates.append((rh, straight_km))

            if len(candidates) < 2:
                for oh in self._lookup_osm_hospitals(lat, lon):
                    if oh["id"] in declined:
                        continue
                    straight_km = haversine_meters(lat, lon, oh["lat"], oh["lon"]) / 1000.0
                    candidates.append((oh, straight_km))

            for h, straight_km in candidates:
                dist_km = round(straight_km * 1.32, 1)  # Road tortuosity factor
                travel_min = round(max(3.0, (dist_km / 42.0) * 60.0), 1)
                cap_set = set(h["capabilities"])
                matched = sorted(req_set & cap_set)
                missing = sorted(req_set - cap_set)
                match_ratio = len(matched) / max(1, len(req_set))

                level_bonus = {"Level I": 35.0, "Level II": 24.0, "Level III": 5.0, "Unverified Tier": 12.0}.get(h["trauma_level"], 0.0)
                if needs_high_trauma and h["trauma_level"] == "Level III":
                    level_bonus -= 25.0
                bed_bonus = 6.0 if h["icu_beds_available_simulated"] > 0 else -12.0
                score = round((match_ratio * 60.0) + level_bonus + bed_bonus - (travel_min * 0.45), 1)

                ranked.append({
                    "hospital_id": h["id"],
                    "name": h["name"],
                    "node_id": h.get("city", "Regional"),
                    "lat": h["lat"],
                    "lon": h["lon"],
                    "city": h.get("city", "Regional"),
                    "address": h.get("address", h.get("city", "Regional")),
                    "trauma_level": h["trauma_level"],
                    "capabilities": h["capabilities"],
                    "matched_capabilities": matched,
                    "missing_capabilities": missing,
                    "travel_minutes_estimated": travel_min,
                    "distance_km": dist_km,
                    "icu_beds_available_simulated": h["icu_beds_available_simulated"],
                    "is_simulated_availability": h["is_simulated_availability"],
                    "score": score,
                })

        ranked.sort(key=lambda item: (-item["score"], item["travel_minutes_estimated"]))
        return ranked

    def _pick_nearest_ambulance(
        self,
        nearest_node_id: str,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
    ) -> Tuple[str, float]:
        if nearest_node_id not in self.network.nodes:
            return "108-REGIONAL-ALS (Sim)", 12.0

        node_dist_m = 0.0
        if lat is not None and lon is not None:
            n = self.network.nodes[nearest_node_id]
            node_dist_m = haversine_meters(lat, lon, n["lat"], n["lon"])

        if node_dist_m > CORRIDOR_MAX_SNAP_METERS:
            return "108-REGIONAL-ALS (Sim)", 12.0

        access_min = ((node_dist_m / 1000.0) * 1.25 / 45.0) * 60.0
        best_amb = self.network.baseline_ambulances[0]
        best_min = float("inf")
        for amb in self.network.baseline_ambulances:
            t_min, _ = self.network.shortest_travel_minutes(amb["node_id"], nearest_node_id)
            if t_min < best_min:
                best_min = t_min
                best_amb = amb
        total_eta = round(best_min + access_min + self.network.assumptions["dispatch_mobilization_min"], 1)
        return best_amb["id"], total_eta

    def _build_erss_payload(
        self,
        incident_id: str,
        reported_at: str,
        state: IncidentState,
        lat: float,
        lon: float,
        nearest_node_id: str,
        landmark_text: str,
        severity: SeverityLevel,
        confidence: float,
        victim_count: int,
        hazards: List[str],
        rationale: str,
        recommended_hospital: Optional[Dict],
        consent_flags: Dict,
        witness_count: int,
    ) -> Dict:
        payload = OpenIncidentPayload(
            incident_id=incident_id,
            reported_at_utc=reported_at,
            state=state,
            location={
                "lat": lat,
                "lon": lon,
                "nearest_corridor_node": nearest_node_id,
                "landmark": landmark_text,
            },
            severity=severity,
            confidence=confidence,
            victim_count=victim_count,
            hazards=hazards,
            triage_rationale=rationale,
            recommended_hospital=recommended_hospital,
            consent_flags=consent_flags,
            witness_report_count=witness_count,
        )
        return payload.model_dump(mode="json")

    def _find_duplicate_incident(
        self, conn: sqlite3.Connection, lat: float, lon: float, now_dt: datetime
    ) -> Optional[sqlite3.Row]:
        cutoff = now_dt - timedelta(minutes=DUPLICATE_WINDOW_MINUTES)
        rows = conn.execute(
            "SELECT * FROM incidents WHERE state != ? ORDER BY created_at DESC",
            (IncidentState.CLOSED.value,),
        ).fetchall()
        for row in rows:
            created = datetime.fromisoformat(row["created_at"])
            if created < cutoff:
                continue
            dist_m = haversine_meters(lat, lon, row["lat"], row["lon"])
            if dist_m <= DUPLICATE_RADIUS_METERS:
                return row
        return None

    def ingest_report(
        self,
        report: BystanderReportIn,
        photo_meta: Optional[Dict] = None,
        raw_sms_code: Optional[str] = None,
    ) -> Dict:
        """Process a bystander report through misuse guard, correlation, triage, and orchestration."""
        if not report.consent_accepted:
            raise ValueError("Good Samaritan notice/consent must be acknowledged before submitting.")

        now_dt = _utc_now()
        now_iso = now_dt.isoformat()
        report_id = f"RPT-{uuid.uuid4().hex[:8].upper()}"

        with self._conn() as conn:
            if not report.skip_rate_limit:
                self._check_rate_limit(conn, report.reporter_token)

            triage = evaluate_triage(report.checklist, report.voice_or_text_note)
            nearest_node_id, node_dist_m = self.network.nearest_node(report.lat, report.lon)
            effective_node_id = nearest_node_id if node_dist_m <= CORRIDOR_MAX_SNAP_METERS else "REGIONAL"
            dup = self._find_duplicate_incident(conn, report.lat, report.lon, now_dt)

            if dup is not None:
                incident_id = dup["incident_id"]
                conn.execute(
                    """
                    INSERT INTO witness_reports (
                        report_id, incident_id, received_at, channel, reporter_token,
                        lat, lon, landmark_text, checklist_json, voice_or_text_note,
                        photo_redacted_path, photo_retention_until, raw_sms_code
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        report_id,
                        incident_id,
                        now_iso,
                        report.channel.value,
                        report.reporter_token,
                        report.lat,
                        report.lon,
                        report.landmark_text,
                        report.checklist.model_dump_json(),
                        report.voice_or_text_note,
                        photo_meta["stored_filename"] if photo_meta else None,
                        photo_meta["retention_until_utc"] if photo_meta else None,
                        raw_sms_code,
                    ),
                )

                # Merge higher severity / victim count without ever downgrading
                existing_sev = dup["severity"]
                new_sev = triage["final_severity"].value
                merged_sev = (
                    new_sev
                    if _SEVERITY_RANK[new_sev] > _SEVERITY_RANK[existing_sev]
                    else existing_sev
                )
                merged_victims = max(dup["victim_count"], report.checklist.victim_count)
                merged_hazards = sorted(set(json.loads(dup["hazards_json"])) | set(triage["hazards"]))
                cnt_row = conn.execute(
                    "SELECT COUNT(*) AS c FROM witness_reports WHERE incident_id = ?",
                    (incident_id,),
                ).fetchone()
                witness_count = cnt_row["c"]

                erss_payload = json.loads(dup["erss_payload_json"])
                erss_payload["severity"] = merged_sev
                erss_payload["victim_count"] = merged_victims
                erss_payload["hazards"] = merged_hazards
                erss_payload["witness_report_count"] = witness_count

                conn.execute(
                    """
                    UPDATE incidents
                    SET updated_at = ?, severity = ?, victim_count = ?, hazards_json = ?, erss_payload_json = ?
                    WHERE incident_id = ?
                    """,
                    (
                        now_iso,
                        merged_sev,
                        merged_victims,
                        json.dumps(merged_hazards),
                        json.dumps(erss_payload),
                        incident_id,
                    ),
                )

                self._log_event(
                    conn,
                    incident_id,
                    f"Channel:{report.channel.value}",
                    "DUPLICATE_CORRELATED",
                    dup["state"],
                    dup["state"],
                    {
                        "report_id": report_id,
                        "distance_to_primary_m": round(haversine_meters(report.lat, report.lon, dup["lat"], dup["lon"]), 1),
                        "witness_count": witness_count,
                    },
                )
                first_aid = get_first_aid_steps(merged_hazards, report.language)
                return {
                    "status": "correlated_to_existing_incident",
                    "incident_id": incident_id,
                    "report_id": report_id,
                    "duplicate_correlated": True,
                    "witness_report_count": witness_count,
                    "incident": self.get_incident(incident_id, conn=conn),
                    "first_aid": first_aid,
                }

            # Create authoritative new incident record
            incident_id = self._next_incident_id(conn)
            golden_deadline = (now_dt + timedelta(minutes=GOLDEN_HOUR_MINUTES)).isoformat()

            ranked_hospitals = self.rank_hospitals(
                nearest_node_id,
                triage["required_capabilities"],
                triage["final_severity"].value,
                lat=report.lat,
                lon=report.lon,
            )
            top_hospital = ranked_hospitals[0] if ranked_hospitals else None
            amb_id, eta_min = self._pick_nearest_ambulance(nearest_node_id, lat=report.lat, lon=report.lon)

            if triage["fallback_112_triggered"]:
                final_state = IncidentState.NEEDS_HUMAN_REVIEW
            else:
                final_state = IncidentState.DISPATCH_PENDING

            consent_flags = {
                "good_samaritan_notice_shown": True,
                "consent_accepted": report.consent_accepted,
                "anonymous_helper": report.anonymous_helper,
                "photo_redacted": bool(photo_meta),
            }

            erss_payload = self._build_erss_payload(
                incident_id=incident_id,
                reported_at=now_iso,
                state=final_state,
                lat=report.lat,
                lon=report.lon,
                nearest_node_id=effective_node_id,
                landmark_text=report.landmark_text,
                severity=triage["final_severity"],
                confidence=triage["confidence"],
                victim_count=report.checklist.victim_count,
                hazards=triage["hazards"],
                rationale=triage["rationale"],
                recommended_hospital=top_hospital,
                consent_flags=consent_flags,
                witness_count=1,
            )

            conn.execute(
                """
                INSERT INTO incidents (
                    incident_id, created_at, updated_at, state, lat, lon, nearest_node_id,
                    landmark_text, severity, checklist_severity, ai_suggested_severity,
                    triage_confidence, fallback_112_triggered, triage_rationale, victim_count,
                    hazards_json, checklist_json, assigned_hospital_id, declined_hospitals_json,
                    assigned_ambulance_id, eta_minutes, golden_hour_deadline,
                    erss_payload_json, consent_flags_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, ?)
                """,
                (
                    incident_id,
                    now_iso,
                    now_iso,
                    final_state.value,
                    report.lat,
                    report.lon,
                    effective_node_id,
                    report.landmark_text,
                    triage["final_severity"].value,
                    triage["checklist_severity"].value,
                    triage["ai_suggested_severity"].value,
                    triage["confidence"],
                    1 if triage["fallback_112_triggered"] else 0,
                    triage["rationale"],
                    report.checklist.victim_count,
                    json.dumps(triage["hazards"]),
                    report.checklist.model_dump_json(),
                    top_hospital["hospital_id"] if top_hospital else None,
                    amb_id,
                    eta_min,
                    golden_deadline,
                    json.dumps(erss_payload),
                    json.dumps(consent_flags),
                ),
            )

            conn.execute(
                """
                INSERT INTO witness_reports (
                    report_id, incident_id, received_at, channel, reporter_token,
                    lat, lon, landmark_text, checklist_json, voice_or_text_note,
                    photo_redacted_path, photo_retention_until, raw_sms_code
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    report_id,
                    incident_id,
                    now_iso,
                    report.channel.value,
                    report.reporter_token,
                    report.lat,
                    report.lon,
                    report.landmark_text,
                    report.checklist.model_dump_json(),
                    report.voice_or_text_note,
                    photo_meta["stored_filename"] if photo_meta else None,
                    photo_meta["retention_until_utc"] if photo_meta else None,
                    raw_sms_code,
                ),
            )

            # Audit trail of state progression
            self._log_event(
                conn, incident_id, f"Channel:{report.channel.value}", "REPORT_RECEIVED",
                None, IncidentState.REPORTED.value,
                {"report_id": report_id, "nearest_node": nearest_node_id, "node_distance_m": round(node_dist_m, 1)},
            )
            self._log_event(
                conn, incident_id, "MisuseGuard+Correlator", "VALIDATED_UNIQUE_INCIDENT",
                IncidentState.REPORTED.value, IncidentState.VALIDATING.value,
                {"duplicate_found": False},
            )
            self._log_event(
                conn, incident_id, "HybridTriage", "TRIAGE_COMPLETED",
                IncidentState.VALIDATING.value, IncidentState.TRIAGING.value,
                {
                    "checklist_severity": triage["checklist_severity"].value,
                    "ai_suggested_severity": triage["ai_suggested_severity"].value,
                    "final_severity": triage["final_severity"].value,
                    "confidence": triage["confidence"],
                    "fallback_112_triggered": triage["fallback_112_triggered"],
                },
            )
            self._log_event(
                conn,
                incident_id,
                "ERSSAdapter(Simulated)",
                "DISPATCH_READY" if final_state == IncidentState.DISPATCH_PENDING else "FLAGGED_FOR_HUMAN_REVIEW",
                IncidentState.TRIAGING.value,
                final_state.value,
                {
                    "recommended_hospital": top_hospital["hospital_id"] if top_hospital else None,
                    "simulated_ambulance": amb_id,
                    "estimated_eta_min": eta_min,
                },
            )

            first_aid = get_first_aid_steps(triage["hazards"], report.language)
            return {
                "status": "incident_created",
                "incident_id": incident_id,
                "report_id": report_id,
                "duplicate_correlated": False,
                "witness_report_count": 1,
                "incident": self.get_incident(incident_id, conn=conn),
                "first_aid": first_aid,
            }

    def get_incident(self, incident_id: str, conn: Optional[sqlite3.Connection] = None) -> Optional[Dict]:
        def _fetch(c: sqlite3.Connection) -> Optional[Dict]:
            row = c.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
            if not row:
                return None
            reports = c.execute(
                "SELECT * FROM witness_reports WHERE incident_id = ? ORDER BY received_at ASC",
                (incident_id,),
            ).fetchall()
            events = c.execute(
                "SELECT * FROM event_logs WHERE incident_id = ? ORDER BY id ASC",
                (incident_id,),
            ).fetchall()

            declined = json.loads(row["declined_hospitals_json"])
            checklist = SceneChecklist(**json.loads(row["checklist_json"]))
            triage_req = evaluate_triage(checklist)["required_capabilities"]
            ranked_hospitals = self.rank_hospitals(
                row["nearest_node_id"], triage_req, row["severity"], declined,
                lat=row["lat"], lon=row["lon"],
            )

            created_dt = datetime.fromisoformat(row["created_at"])
            elapsed_min = round((_utc_now() - created_dt).total_seconds() / 60.0, 1)
            remaining_golden_min = round(max(0.0, GOLDEN_HOUR_MINUTES - elapsed_min), 1)

            return {
                "incident_id": row["incident_id"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "state": row["state"],
                "lat": row["lat"],
                "lon": row["lon"],
                "nearest_node_id": row["nearest_node_id"],
                "landmark_text": row["landmark_text"],
                "severity": row["severity"],
                "checklist_severity": row["checklist_severity"],
                "ai_suggested_severity": row["ai_suggested_severity"],
                "triage_confidence": row["triage_confidence"],
                "fallback_112_triggered": bool(row["fallback_112_triggered"]),
                "triage_rationale": row["triage_rationale"],
                "victim_count": row["victim_count"],
                "hazards": json.loads(row["hazards_json"]),
                "checklist": checklist.model_dump(),
                "assigned_hospital_id": row["assigned_hospital_id"],
                "declined_hospitals": declined,
                "ranked_hospitals": ranked_hospitals,
                "assigned_ambulance_id": row["assigned_ambulance_id"],
                "eta_minutes": row["eta_minutes"],
                "elapsed_minutes": elapsed_min,
                "golden_hour_remaining_minutes": remaining_golden_min,
                "golden_hour_deadline": row["golden_hour_deadline"],
                "erss_payload": json.loads(row["erss_payload_json"]),
                "consent_flags": json.loads(row["consent_flags_json"]),
                "witness_reports": [
                    {
                        "report_id": r["report_id"],
                        "received_at": r["received_at"],
                        "channel": r["channel"],
                        "lat": r["lat"],
                        "lon": r["lon"],
                        "landmark_text": r["landmark_text"],
                        "voice_or_text_note": r["voice_or_text_note"],
                        "photo_redacted_path": r["photo_redacted_path"],
                        "photo_retention_until": r["photo_retention_until"],
                        "raw_sms_code": r["raw_sms_code"],
                    }
                    for r in reports
                ],
                "event_logs": [
                    {
                        "id": e["id"],
                        "timestamp_utc": e["timestamp_utc"],
                        "actor": e["actor"],
                        "action": e["action"],
                        "from_state": e["from_state"],
                        "to_state": e["to_state"],
                        "details": json.loads(e["details_json"]),
                    }
                    for e in events
                ],
            }

        if conn is not None:
            return _fetch(conn)
        with self._conn() as c:
            return _fetch(c)

    def list_incidents(self) -> List[Dict]:
        with self._conn() as conn:
            rows = conn.execute("SELECT incident_id FROM incidents ORDER BY created_at DESC").fetchall()
            return [self.get_incident(r["incident_id"], conn=conn) for r in rows]

    def hospital_action(self, incident_id: str, req: HospitalActionRequest) -> Dict:
        """Handle hospital acceptance or decline with automatic rerouting to next capable facility."""
        with self._conn() as conn:
            inc = self.get_incident(incident_id, conn=conn)
            if not inc:
                raise KeyError(f"Incident {incident_id} not found")

            now_iso = _utc_iso()
            prev_state = inc["state"]
            declined = list(inc["declined_hospitals"])

            if req.accepted:
                new_state = IncidentState.DISPATCH_ACKNOWLEDGED.value
                conn.execute(
                    "UPDATE incidents SET state = ?, assigned_hospital_id = ?, updated_at = ? WHERE incident_id = ?",
                    (new_state, req.hospital_id, now_iso, incident_id),
                )
                self._log_event(
                    conn, incident_id, req.actor, "HOSPITAL_ACCEPTED",
                    prev_state, new_state,
                    {"hospital_id": req.hospital_id, "reason": req.reason or "Bed and trauma team confirmed (simulated)"},
                )
            else:
                if req.hospital_id not in declined:
                    declined.append(req.hospital_id)
                self._log_event(
                    conn, incident_id, req.actor, "HOSPITAL_DECLINED",
                    prev_state, IncidentState.HOSPITAL_DECLINED.value,
                    {"hospital_id": req.hospital_id, "reason": req.reason or "Capacity unavailable (simulated)"},
                )
                checklist = SceneChecklist(**inc["checklist"])
                req_caps = evaluate_triage(checklist)["required_capabilities"]
                next_candidates = self.rank_hospitals(
                    inc["nearest_node_id"], req_caps, inc["severity"], declined,
                    lat=inc["lat"], lon=inc["lon"],
                )
                next_hosp = next_candidates[0] if next_candidates else None
                new_state = (
                    IncidentState.DISPATCH_PENDING.value
                    if next_hosp
                    else IncidentState.DISPATCH_FAILED.value
                )
                erss_payload = inc["erss_payload"]
                erss_payload["recommended_hospital"] = next_hosp
                erss_payload["state"] = new_state

                conn.execute(
                    """
                    UPDATE incidents
                    SET state = ?, assigned_hospital_id = ?, declined_hospitals_json = ?,
                        erss_payload_json = ?, updated_at = ?
                    WHERE incident_id = ?
                    """,
                    (
                        new_state,
                        next_hosp["hospital_id"] if next_hosp else None,
                        json.dumps(declined),
                        json.dumps(erss_payload),
                        now_iso,
                        incident_id,
                    ),
                )
                self._log_event(
                    conn, incident_id, "IncidentManagementEngine",
                    "REROUTED_TO_NEXT_CAPABLE_HOSPITAL" if next_hosp else "NO_CAPABLE_HOSPITAL_AVAILABLE",
                    IncidentState.HOSPITAL_DECLINED.value, new_state,
                    {
                        "declined_hospitals": declined,
                        "new_hospital_id": next_hosp["hospital_id"] if next_hosp else None,
                        "new_hospital_name": next_hosp["name"] if next_hosp else None,
                    },
                )
            return self.get_incident(incident_id, conn=conn)

    def dispatcher_override(self, incident_id: str, req: DispatcherOverrideRequest) -> Dict:
        """Apply human dispatcher override with mandatory reason logged to audit history."""
        with self._conn() as conn:
            inc = self.get_incident(incident_id, conn=conn)
            if not inc:
                raise KeyError(f"Incident {incident_id} not found")

            prev_sev = inc["severity"]
            prev_hosp = inc["assigned_hospital_id"]
            prev_state = inc["state"]

            new_sev = req.new_severity.value if req.new_severity else prev_sev
            new_hosp = req.new_hospital_id or prev_hosp
            new_state = req.new_state.value if req.new_state else (
                IncidentState.DISPATCH_ACKNOWLEDGED.value
                if prev_state == IncidentState.NEEDS_HUMAN_REVIEW.value
                else prev_state
            )

            erss_payload = inc["erss_payload"]
            erss_payload["severity"] = new_sev
            erss_payload["state"] = new_state

            now_iso = _utc_iso()
            conn.execute(
                """
                UPDATE incidents
                SET severity = ?, assigned_hospital_id = ?, state = ?,
                    fallback_112_triggered = 0, erss_payload_json = ?, updated_at = ?
                WHERE incident_id = ?
                """,
                (new_sev, new_hosp, new_state, json.dumps(erss_payload), now_iso, incident_id),
            )
            self._log_event(
                conn, incident_id, req.actor, "DISPATCHER_OVERRIDE",
                prev_state, new_state,
                {
                    "previous_severity": prev_sev,
                    "new_severity": new_sev,
                    "previous_hospital_id": prev_hosp,
                    "new_hospital_id": new_hosp,
                    "reason": req.reason,
                },
            )
            return self.get_incident(incident_id, conn=conn)

    def advance_state(self, incident_id: str, req: StateAdvanceRequest) -> Dict:
        """Transition an incident along the lifecycle (e.g. AMBULANCE_ASSIGNED -> EN_ROUTE -> AT_SCENE -> TRANSPORTING -> CLOSED)."""
        with self._conn() as conn:
            inc = self.get_incident(incident_id, conn=conn)
            if not inc:
                raise KeyError(f"Incident {incident_id} not found")

            prev_state = inc["state"]
            new_state = req.target_state.value
            now_iso = _utc_iso()
            erss_payload = inc["erss_payload"]
            erss_payload["state"] = new_state

            conn.execute(
                "UPDATE incidents SET state = ?, erss_payload_json = ?, updated_at = ? WHERE incident_id = ?",
                (new_state, json.dumps(erss_payload), now_iso, incident_id),
            )
            self._log_event(
                conn, incident_id, req.actor, "STATE_TRANSITION",
                prev_state, new_state,
                {"note": req.note or "Lifecycle progression"},
            )
            return self.get_incident(incident_id, conn=conn)

    def get_dashboard_metrics(self) -> Dict:
        """Compute Authority Dashboard statistics directly from stored incidents and event logs."""
        with self._conn() as conn:
            incidents = conn.execute("SELECT * FROM incidents").fetchall()
            reports_cnt = conn.execute("SELECT COUNT(*) AS c FROM witness_reports").fetchone()["c"]
            dup_cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM event_logs WHERE action = 'DUPLICATE_CORRELATED'"
            ).fetchone()["c"]
            decline_cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM event_logs WHERE action = 'HOSPITAL_DECLINED'"
            ).fetchone()["c"]
            override_cnt = conn.execute(
                "SELECT COUNT(*) AS c FROM event_logs WHERE action = 'DISPATCHER_OVERRIDE'"
            ).fetchone()["c"]

            by_state: Dict[str, int] = {}
            by_severity: Dict[str, int] = {}
            fallback_count = 0
            etas: List[float] = []
            for inc in incidents:
                by_state[inc["state"]] = by_state.get(inc["state"], 0) + 1
                by_severity[inc["severity"]] = by_severity.get(inc["severity"], 0) + 1
                if inc["fallback_112_triggered"]:
                    fallback_count += 1
                if inc["eta_minutes"] is not None:
                    etas.append(inc["eta_minutes"])

            return {
                "total_unique_incidents": len(incidents),
                "total_witness_reports": reports_cnt,
                "duplicates_correlated": dup_cnt,
                "hospital_declines_rerouted": decline_cnt,
                "dispatcher_overrides": override_cnt,
                "fallback_112_count": fallback_count,
                "avg_simulated_ambulance_eta_min": round(sum(etas) / len(etas), 1) if etas else 0.0,
                "by_state": by_state,
                "by_severity": by_severity,
                "stage_labels": STAGE_LABELS,
                "simulation_disclosure": (
                    "Ambulance ETA, ERSS-112 dispatch handoff, and hospital bed counts are simulated in this PoC."
                ),
            }

    def reset_system(self, reseed_demo: bool = False) -> Dict:
        """Clear all incidents, witness reports, audit logs, rate limits, and uploaded photos."""
        with self._conn() as conn:
            conn.execute("DELETE FROM witness_reports")
            conn.execute("DELETE FROM event_logs")
            conn.execute("DELETE FROM incidents")
            conn.execute("DELETE FROM rate_limits")

        removed_photos = 0
        if UPLOAD_DIR.exists():
            for p in UPLOAD_DIR.iterdir():
                if p.is_file() and p.name != ".gitkeep":
                    p.unlink(missing_ok=True)
                    removed_photos += 1

        if reseed_demo:
            from scripts.seed_demo import seed
            seed()

        return {
            "status": "reset_complete",
            "reseeded_demo": reseed_demo,
            "removed_photos": removed_photos,
            "remaining_incidents": len(self.list_incidents()),
        }

    def get_ambulance_statuses(self) -> List[Dict]:
        """Compute live simulated coordinates and status for each ambulance for map tracking."""
        incidents = self.list_incidents()
        active_by_amb: Dict[str, Dict] = {}
        for inc in incidents:
            if inc["state"] != IncidentState.CLOSED.value and inc.get("assigned_ambulance_id"):
                amb_id = inc["assigned_ambulance_id"]
                if amb_id not in active_by_amb:
                    active_by_amb[amb_id] = inc

        def _hosp_coords(inc: Dict) -> Optional[Tuple[float, float, str]]:
            hid = inc.get("assigned_hospital_id")
            for rh in inc.get("ranked_hospitals", []):
                if rh.get("hospital_id") == hid and rh.get("lat") is not None and rh.get("lon") is not None:
                    return rh["lat"], rh["lon"], rh["name"]
            for h in self.network.hospitals:
                if h["id"] == hid:
                    n = self.network.nodes[h["node_id"]]
                    return n["lat"], n["lon"], h["name"]
            for rh in self.regional_hospitals:
                if rh["id"] == hid:
                    return rh["lat"], rh["lon"], rh["name"]
            return None

        fleet: List[Dict] = []
        seen_ids = set()

        for amb in self.network.baseline_ambulances:
            seen_ids.add(amb["id"])
            base_node = self.network.nodes[amb["node_id"]]
            base_lat, base_lon = base_node["lat"], base_node["lon"]
            inc = active_by_amb.get(amb["id"])

            cur_lat, cur_lon = base_lat, base_lon
            status = "STANDBY_AT_BASE"
            inc_id = None
            target_desc = f"Stationed at {base_node['name']}"
            gmaps_dir_url = f"https://www.google.com/maps?q={cur_lat},{cur_lon}"

            if inc:
                inc_id = inc["incident_id"]
                c_lat, c_lon = inc["lat"], inc["lon"]
                st = inc["state"]
                hc = _hosp_coords(inc)
                if st in (IncidentState.AMBULANCE_ASSIGNED.value, IncidentState.EN_ROUTE.value):
                    cur_lat = round(base_lat + 0.55 * (c_lat - base_lat), 5)
                    cur_lon = round(base_lon + 0.55 * (c_lon - base_lon), 5)
                    status = st
                    target_desc = f"Heading to {inc.get('landmark_text') or inc_id}"
                elif st == IncidentState.AT_SCENE.value:
                    cur_lat, cur_lon = c_lat, c_lon
                    status = st
                    target_desc = f"At scene: {inc.get('landmark_text') or inc_id}"
                elif st == IncidentState.TRANSPORTING.value and hc:
                    cur_lat = round(c_lat + 0.50 * (hc[0] - c_lat), 5)
                    cur_lon = round(c_lon + 0.50 * (hc[1] - c_lon), 5)
                    status = st
                    target_desc = f"Transporting victim to {hc[2]}"
                else:
                    status = f"ASSIGNED ({st})"
                    target_desc = f"Standby for {inc_id} ({inc.get('landmark_text') or 'crash'})"

                if hc:
                    gmaps_dir_url = f"https://www.google.com/maps/dir/{cur_lat},{cur_lon}/{c_lat},{c_lon}/{hc[0]},{hc[1]}"
                else:
                    gmaps_dir_url = f"https://www.google.com/maps/dir/{cur_lat},{cur_lon}/{c_lat},{c_lon}"

            fleet.append({
                "ambulance_id": amb["id"],
                "callsign": amb["callsign"],
                "base_node_name": base_node["name"],
                "lat": cur_lat,
                "lon": cur_lon,
                "status": status,
                "incident_id": inc_id,
                "eta_minutes": inc["eta_minutes"] if inc else None,
                "target_description": target_desc,
                "google_maps_point_url": f"https://www.google.com/maps?q={cur_lat},{cur_lon}",
                "google_maps_route_url": gmaps_dir_url,
            })

        # Include any active regional 108 simulated dispatch outside the NH-48 corridor
        for inc in incidents:
            if inc["state"] == IncidentState.CLOSED.value:
                continue
            amb_id = inc.get("assigned_ambulance_id")
            if not amb_id or (amb_id in seen_ids):
                continue
            c_lat, c_lon = inc["lat"], inc["lon"]
            hc = _hosp_coords(inc)
            # Place regional ambulance realistically ~4 km away toward nearest hospital, or halfway en route
            base_r_lat = hc[0] if hc else (c_lat + 0.04)
            base_r_lon = hc[1] if hc else (c_lon + 0.03)
            cur_lat = round(c_lat + 0.35 * (base_r_lat - c_lat), 5)
            cur_lon = round(c_lon + 0.35 * (base_r_lon - c_lon), 5)
            if inc["state"] == IncidentState.AT_SCENE.value:
                cur_lat, cur_lon = c_lat, c_lon
            elif inc["state"] == IncidentState.TRANSPORTING.value and hc:
                cur_lat = round(c_lat + 0.50 * (hc[0] - c_lat), 5)
                cur_lon = round(c_lon + 0.50 * (hc[1] - c_lon), 5)

            route_url = (
                f"https://www.google.com/maps/dir/{cur_lat},{cur_lon}/{c_lat},{c_lon}/{hc[0]},{hc[1]}"
                if hc else f"https://www.google.com/maps/dir/{cur_lat},{cur_lon}/{c_lat},{c_lon}"
            )
            fleet.append({
                "ambulance_id": f"{amb_id} ({inc['incident_id']})",
                "callsign": "Regional 108 ALS (Simulated)",
                "base_node_name": inc.get("landmark_text") or "Regional",
                "lat": cur_lat,
                "lon": cur_lon,
                "status": inc["state"],
                "incident_id": inc["incident_id"],
                "eta_minutes": inc["eta_minutes"],
                "target_description": f"Assigned to {inc.get('landmark_text') or inc['incident_id']}",
                "google_maps_point_url": f"https://www.google.com/maps?q={cur_lat},{cur_lon}",
                "google_maps_route_url": route_url,
            })

        return fleet
