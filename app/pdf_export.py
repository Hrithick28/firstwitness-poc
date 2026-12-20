"""Generate a clean landscape A4 PDF summary of all patients/incidents and their current status."""

import io
from datetime import datetime, timezone
from typing import Dict, List

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


def generate_patients_status_pdf(incidents: List[Dict]) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=12 * mm,
        rightMargin=12 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
    )
    styles = getSampleStyleSheet()
    title_s = ParagraphStyle("t", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=15, textColor=colors.HexColor("#0F2942"), spaceAfter=3)
    sub_s = ParagraphStyle("s", parent=styles["Normal"], fontName="Helvetica", fontSize=9, textColor=colors.HexColor("#475569"), spaceAfter=8)
    hdr_s = ParagraphStyle("h", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.2, textColor=colors.white)
    cell_s = ParagraphStyle("c", parent=styles["Normal"], fontName="Helvetica", fontSize=7.8, textColor=colors.HexColor("#1E293B"), leading=10.5)
    bold_s = ParagraphStyle("b", parent=cell_s, fontName="Helvetica-Bold")

    total_inc = len(incidents)
    total_victims = sum(int(i.get("victim_count", 1)) for i in incidents)
    crit_cnt = sum(1 for i in incidents if i.get("severity") == "CRITICAL")
    active_cnt = sum(1 for i in incidents if i.get("state") != "CLOSED")
    closed_cnt = total_inc - active_cnt

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    story = [
        Paragraph("FirstWitness — Patients &amp; Crash Incidents Status Report", title_s),
        Paragraph(
            f"Generated: {now_str}  |  Incidents: {total_inc}  |  Total Injured Victims: {total_victims}  |  "
            f"Critical: {crit_cnt}  |  Active: {active_cnt}  |  Closed: {closed_cnt}",
            sub_s,
        ),
    ]

    if not incidents:
        story.append(Spacer(1, 8))
        story.append(Paragraph("No crash incidents or patients are currently recorded in the system.", cell_s))
    else:
        rows = [[
            Paragraph("Incident ID", hdr_s),
            Paragraph("Location / Landmark", hdr_s),
            Paragraph("Victims", hdr_s),
            Paragraph("Severity", hdr_s),
            Paragraph("Current Status", hdr_s),
            Paragraph("Injuries / Hazards", hdr_s),
            Paragraph("Matched Hospital", hdr_s),
            Paragraph("Ambulance &amp; ETA (Sim)", hdr_s),
            Paragraph("Golden Hr Left", hdr_s),
        ]]

        for inc in incidents:
            hosp = next(
                (h for h in inc.get("ranked_hospitals", []) if h["hospital_id"] == inc.get("assigned_hospital_id")),
                (inc.get("ranked_hospitals") or [None])[0],
            )
            hosp_str = (
                f"{hosp['name']} ({hosp['trauma_level']}, {hosp['distance_km']} km)"
                if hosp else "Pending assignment"
            )
            hazards_str = ", ".join(h.replace("_", " ") for h in inc.get("hazards", [])) or "Unconfirmed"
            amb_str = f"{inc.get('assigned_ambulance_id') or '-'} (~{inc.get('eta_minutes') or '-'} min)"
            gh_str = f"{inc.get('golden_hour_remaining_minutes', '-')} / 60 min"

            rows.append([
                Paragraph(inc["incident_id"], bold_s),
                Paragraph(f"{inc.get('landmark_text') or '-'}<br/>({inc['lat']:.4f}, {inc['lon']:.4f})", cell_s),
                Paragraph(str(inc.get("victim_count", 1)), bold_s),
                Paragraph(inc.get("severity", "-"), bold_s),
                Paragraph(inc.get("state", "-"), cell_s),
                Paragraph(hazards_str, cell_s),
                Paragraph(hosp_str, cell_s),
                Paragraph(amb_str, cell_s),
                Paragraph(gh_str, cell_s),
            ])

        tbl = Table(
            rows,
            colWidths=[23 * mm, 44 * mm, 13 * mm, 19 * mm, 32 * mm, 38 * mm, 48 * mm, 33 * mm, 22 * mm],
            repeatRows=1,
        )
        tstyle = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0F2942")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#CBD5E1")),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ]
        for idx in range(1, len(rows)):
            if idx % 2 == 0:
                tstyle.append(("BACKGROUND", (0, idx), (-1, idx), colors.HexColor("#F8FAFC")))
        tbl.setStyle(TableStyle(tstyle))
        story.append(tbl)

    story.append(Spacer(1, 8))
    story.append(
        Paragraph(
            "Note: Ambulance ETA, ERSS-112 dispatch handoff, and hospital bed availability in this PoC are simulated.",
            sub_s,
        )
    )
    doc.build(story)
    return buf.getvalue()
