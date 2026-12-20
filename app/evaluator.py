"""Reproducible 50-scenario Evaluation Simulator for FirstWitness PoC (Section 4 & Card 02 Section 6)."""

import tempfile
import time
from pathlib import Path
from typing import Dict, List

from app.coverage import CorridorNetwork
from app.db import init_db
from app.engine import IncidentEngine, RateLimitError
from app.models import (
    BystanderReportIn,
    EntryChannel,
    HospitalActionRequest,
    IncidentState,
    SceneChecklist,
    SeverityLevel,
)
from app.sms_codec import decode_sms_report, encode_sms_report
from app.triage import evaluate_triage


def run_evaluation_suite() -> Dict:
    """Execute 50 reproducible scenarios and report metrics + explicit failure boundaries."""
    t0 = time.perf_counter()
    network = CorridorNetwork()
    node_list = list(network.nodes.values())

    with tempfile.TemporaryDirectory() as tmpdir:
        db_file = Path(tmpdir) / "eval.db"
        init_db(db_file)
        engine = IncidentEngine(network=network, db_path=db_file)

        results: List[Dict] = []

        # Group 1 (15 scenarios): Severe / Critical triage + AI non-downgrade invariant
        for i in range(15):
            node = node_list[i % len(node_list)]
            checklist = SceneChecklist(
                unconscious_or_breathing_issue=(i % 2 == 0),
                heavy_bleeding=True,
                trapped_in_vehicle=(i % 3 == 0),
                fire_or_fuel_leak=(i % 5 == 0),
                multiple_victims=(i % 4 == 0),
                victim_count=1 + (i % 3),
            )
            # Deliberately include benign-sounding words in some notes to test non-downgrade invariant
            note = "Victim looks minor? maybe small scratch" if i % 2 == 0 else "Highway motorcycle crash, heavy bleeding"
            triage = evaluate_triage(checklist, note)
            expected_min = (
                SeverityLevel.CRITICAL
                if (checklist.unconscious_or_breathing_issue or checklist.fire_or_fuel_leak or checklist.trapped_in_vehicle)
                else SeverityLevel.SEVERE
            )
            passed = triage["final_severity"].value in (SeverityLevel.CRITICAL.value, SeverityLevel.SEVERE.value)
            if expected_min == SeverityLevel.CRITICAL:
                passed = triage["final_severity"] == SeverityLevel.CRITICAL
            results.append({
                "scenario_id": f"SC-{len(results)+1:02d}",
                "category": "triage_and_non_downgrade",
                "passed": passed,
                "detail": f"{node['name']} -> {triage['final_severity'].value} (conf {triage['confidence']})",
            })

        # Group 2 (10 scenarios): Multi-witness duplicate correlation (2 witnesses per crash -> 1 incident)
        for i in range(10):
            node = node_list[(i + 2) % len(node_list)]
            lat1, lon1 = node["lat"] + (i * 0.02), node["lon"] + (i * 0.02)
            # Second witness ~180m away
            lat2, lon2 = lat1 + 0.0012, lon1 + 0.0010
            r1 = engine.ingest_report(
                BystanderReportIn(
                    channel=EntryChannel.QR_HIGHWAY,
                    reporter_token=f"eval-w1-{i}",
                    lat=lat1,
                    lon=lon1,
                    landmark_text=f"{node['name']} km post",
                    checklist=SceneChecklist(heavy_bleeding=True, victim_count=1),
                    skip_rate_limit=True,
                )
            )
            r2 = engine.ingest_report(
                BystanderReportIn(
                    channel=EntryChannel.TELEGRAM_SIM,
                    reporter_token=f"eval-w2-{i}",
                    lat=lat2,
                    lon=lon2,
                    landmark_text=f"Near {node['name']}",
                    checklist=SceneChecklist(unconscious_or_breathing_issue=True, victim_count=2),
                    skip_rate_limit=True,
                )
            )
            passed = (
                not r1["duplicate_correlated"]
                and r2["duplicate_correlated"]
                and r1["incident_id"] == r2["incident_id"]
                and r2["witness_report_count"] == 2
                and r2["incident"]["severity"] == SeverityLevel.CRITICAL.value
            )
            results.append({
                "scenario_id": f"SC-{len(results)+1:02d}",
                "category": "duplicate_correlation",
                "passed": passed,
                "detail": f"2 channels merged -> {r1['incident_id']}",
            })

        # Group 3 (10 scenarios): Compact SMS <=160-char encode/decode + corruption rejection
        for i in range(10):
            node = node_list[i % len(node_list)]
            cl = SceneChecklist(
                unconscious_or_breathing_issue=(i % 2 == 0),
                heavy_bleeding=(i % 3 == 0),
                trapped_in_vehicle=(i % 4 == 0),
                victim_count=1 + (i % 4),
            )
            sms = encode_sms_report(node["lat"], node["lon"], cl, f"NH48 KM{i*12}")
            ok_valid, decoded = decode_sms_report(sms)
            # Corrupt one character in coordinates to test CRC rejection
            corrupted = sms[:8] + ("9" if sms[8] != "9" else "8") + sms[9:]
            ok_bad, _ = decode_sms_report(corrupted)
            passed = len(sms) <= 160 and ok_valid and not ok_bad and decoded["checklist"].victim_count == cl.victim_count
            results.append({
                "scenario_id": f"SC-{len(results)+1:02d}",
                "category": "sms_offline_codec",
                "passed": passed,
                "detail": f"len={len(sms)} chars, CRC verified & corruption rejected",
            })

        # Group 4 (5 scenarios): Ambiguous / low-confidence 112 fallback
        for i in range(5):
            node = node_list[i % len(node_list)]
            res = engine.ingest_report(
                BystanderReportIn(
                    channel=EntryChannel.WEB_APP,
                    reporter_token=f"eval-ambig-{i}",
                    lat=node["lat"] + 0.15 + i * 0.03,
                    lon=node["lon"] - 0.12,
                    checklist=SceneChecklist(victim_count=1),
                    voice_or_text_note="",
                    skip_rate_limit=True,
                )
            )
            inc = res["incident"]
            passed = inc["fallback_112_triggered"] and inc["state"] == IncidentState.NEEDS_HUMAN_REVIEW.value
            results.append({
                "scenario_id": f"SC-{len(results)+1:02d}",
                "category": "uncertainty_112_fallback",
                "passed": passed,
                "detail": f"conf={inc['triage_confidence']} -> {inc['state']}",
            })

        # Group 5 (5 scenarios): Capability-aware hospital routing + decline reroute
        for i in range(5):
            # Place severe neuro/bleeding crash right at Ambur (N08), where HOSP-05 is Level III basic only
            n08 = network.nodes["N08"]
            res = engine.ingest_report(
                BystanderReportIn(
                    channel=EntryChannel.WEB_APP,
                    reporter_token=f"eval-hosp-{i}",
                    lat=n08["lat"] + 0.04 + i * 0.02,
                    lon=n08["lon"] + 0.04,
                    checklist=SceneChecklist(unconscious_or_breathing_issue=True, heavy_bleeding=True, victim_count=1),
                    skip_rate_limit=True,
                )
            )
            inc = res["incident"]
            first_hosp = inc["assigned_hospital_id"]
            # Must NOT pick HOSP-05 (Level III basic stabilization) when neuro+blood_bank are needed
            skipped_level3 = first_hosp in ("HOSP-04", "HOSP-06")
            after_decline = engine.hospital_action(
                inc["incident_id"],
                HospitalActionRequest(hospital_id=first_hosp, accepted=False, reason="Simulated trauma bay full"),
            )
            rerouted_hosp = after_decline["assigned_hospital_id"]
            passed = skipped_level3 and rerouted_hosp is not None and rerouted_hosp != first_hosp
            results.append({
                "scenario_id": f"SC-{len(results)+1:02d}",
                "category": "capability_routing_and_reroute",
                "passed": passed,
                "detail": f"{first_hosp} declined -> rerouted to {rerouted_hosp}",
            })

        # Group 6 (5 scenarios): Misuse / rate-limit guard & edge-case limitations
        for i in range(5):
            token = f"spammer-{i}"
            blocked = False
            for attempt in range(7):
                try:
                    engine.ingest_report(
                        BystanderReportIn(
                            reporter_token=token,
                            lat=12.91 + i * 0.03,
                            lon=79.13 + attempt * 0.03,
                            checklist=SceneChecklist(heavy_bleeding=True),
                        )
                    )
                except RateLimitError:
                    blocked = True
                    break
            results.append({
                "scenario_id": f"SC-{len(results)+1:02d}",
                "category": "misuse_rate_limit_guard",
                "passed": blocked,
                "detail": "Rate limit blocked 6th rapid submission within 120s window",
            })

    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    total = len(results)
    passed_count = sum(1 for r in results if r["passed"])

    by_category: Dict[str, Dict[str, int]] = {}
    for r in results:
        cat = by_category.setdefault(r["category"], {"total": 0, "passed": 0})
        cat["total"] += 1
        if r["passed"]:
            cat["passed"] += 1

    coverage = network.analyze_golden_hour_coverage(recommend_k=2)

    known_failure_modes = [
        {
            "case": "Opposite-carriageway simultaneous crashes (<500 m apart, <15 min)",
            "behavior": "Spatio-temporal correlator merges both into one incident until dispatcher manually overrides or opens a separate record.",
        },
        {
            "case": "Zero cellular coverage (both data and SMS unavailable)",
            "behavior": "Report remains queued locally in browser storage; user is instructed to dial 112 directly where voice fallback works.",
        },
        {
            "case": "Long landmark text in SMS fallback (>20 characters)",
            "behavior": "Encoder truncates landmark to 20 ASCII chars and strips non-ASCII scripts to preserve the 160-character SMS ceiling.",
        },
        {
            "case": "Severe peak-hour urban congestion or flooded detour",
            "behavior": "Corridor travel times use free-flow speed assumptions; actual ambulance arrival can exceed simulated ETA.",
        },
    ]

    return {
        "total_scenarios": total,
        "passed_scenarios": passed_count,
        "pass_rate_pct": round(100.0 * passed_count / total, 1),
        "execution_time_ms": elapsed_ms,
        "by_category": by_category,
        "coverage_benchmark": {
            "baseline_covered_pct": coverage["baseline_covered_pct"],
            "optimized_covered_pct": coverage["optimized_covered_pct"],
            "recommended_sites": [r["node_name"] for r in coverage["recommended_prepositioning"]],
            "baseline_avg_min": coverage["baseline_avg_total_min"],
            "optimized_avg_min": coverage["optimized_avg_total_min"],
        },
        "known_failure_modes": known_failure_modes,
        "scenarios": results,
    }
