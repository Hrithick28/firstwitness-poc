"""Generate a crisp, typo-free FirstWitness Updated System Architecture diagram."""

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches


def draw_architecture(out_path: str):
    fig, ax = plt.subplots(figsize=(14.0, 8.6), dpi=220)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.axis("off")
    fig.patch.set_facecolor("#ffffff")

    def box(x, y, w, h, title, body="", fc="#f8fafc", ec="#cbd5e1", lw=1.2, title_color="#0f2942", fs=8.3, ls="-"):
        rect = mpatches.FancyBboxPatch(
            (x, y), w, h, boxstyle="round,pad=0.25,rounding_size=0.7",
            facecolor=fc, edgecolor=ec, linewidth=lw, linestyle=ls
        )
        ax.add_patch(rect)
        if body:
            title_lines = title.count("\n") + 1
            title_y = y + h - 0.9
            ax.text(x + w / 2, title_y, title, ha="center", va="top", fontsize=fs, fontweight="bold", color=title_color, linespacing=1.15)
            body_y = title_y - (title_lines * 2.1) - 0.5
            ax.text(x + w / 2, body_y, body, ha="center", va="top", fontsize=fs - 1.2, color="#334155", linespacing=1.2)
        else:
            ax.text(x + w / 2, y + h / 2, title, ha="center", va="center", fontsize=fs, fontweight="bold", color=title_color, linespacing=1.15)

    # Header
    ax.text(1.5, 96.8, "FirstWitness — Updated Six-Layer System Architecture", fontsize=14.5, fontweight="bold", color="#0f2942")
    ax.text(1.5, 94.0, "One accident -> One incident -> One coordinated emergency response -> One measurable outcome", fontsize=9.2, color="#0f766e", fontweight="bold")
    box(76.5, 93.0, 22.0, 5.2, "ERSS-112 Compatible\nPost-Crash Intelligence", fc="#eff6ff", ec="#1d4ed8", fs=8.2)

    # Left rail: Incident Lifecycle State Machine
    box(1.5, 14.5, 15.5, 76.5, "", fc="#f8fafc", ec="#94a3b8", lw=1.2)
    ax.text(9.25, 89.6, "Incident Lifecycle\n(State Machine)", ha="center", va="top", fontsize=8.6, fontweight="bold", color="#0f2942", linespacing=1.15)
    states = [
        "REPORTED", "VALIDATING", "TRIAGING", "DISPATCH_PENDING",
        "DISPATCH_ACK", "AMBULANCE_ASSIGNED", "EN_ROUTE",
        "AT_SCENE", "TRANSPORTING", "CLOSED"
    ]
    sy = 80.5
    for idx, st in enumerate(states):
        fc = "#dcfce7" if st == "CLOSED" else "#ffffff"
        ec = "#15803d" if st == "CLOSED" else "#94a3b8"
        box(2.7, sy, 13.1, 3.6, st, fc=fc, ec=ec, lw=0.9, fs=6.8)
        if idx < len(states) - 1:
            ax.annotate("", xy=(9.25, sy - 1.35), xytext=(9.25, sy - 0.1), arrowprops=dict(arrowstyle="->", lw=0.8, color="#64748b"))
        sy -= 5.0
    box(2.7, 16.0, 13.1, 11.2, "Exception States", "NEEDS_HUMAN_REVIEW\nDISPATCH_FAILED\nHOSPITAL_DECLINED", fc="#fef2f2", ec="#b91c1c", fs=6.8, title_color="#b91c1c")

    # Center 6 layers + Central Engine
    cx, cw = 18.8, 60.0

    # Layer 1: Input
    box(cx, 82.8, cw, 8.2, "", fc="#f0f9ff", ec="#0284c7", lw=1.2)
    ax.text(cx + 1.0, 89.8, "1. INPUT", fontsize=8.8, fontweight="bold", color="#0369a1", va="top")
    box(cx + 11.2, 83.8, 11.2, 6.2, "QR Post [PoC]", "Highway markers", fc="#fff", ec="#0284c7", fs=7.5)
    box(cx + 23.2, 83.8, 11.2, 6.2, "Web App [PoC]", "No-install form", fc="#fff", ec="#0284c7", fs=7.5)
    box(cx + 35.2, 83.8, 11.2, 6.2, "Telegram [Sim]", "Bot webhook", fc="#fff", ec="#b45309", fs=7.5, ls="--")
    box(cx + 47.2, 83.8, 11.4, 6.2, "OEM eCall", "[Roadmap]", fc="#f1f5f9", ec="#64748b", fs=7.4, ls=":")

    # Layer 2: Capture
    box(cx, 72.0, cw, 8.8, "", fc="#f0fdfa", ec="#0d9488", lw=1.2)
    ax.text(cx + 1.0, 79.6, "2. CAPTURE", fontsize=8.8, fontweight="bold", color="#0f766e", va="top")
    box(cx + 11.2, 73.0, 15.2, 6.8, "Sec 134A Consent [PoC]", "Good Samaritan notice\n& anonymous option", fc="#fff", ec="#0d9488", fs=7.3)
    box(cx + 27.3, 73.0, 14.8, 6.8, "GPS + Landmark [PoC]", "Corridor node snap\n& KM post", fc="#fff", ec="#0d9488", fs=7.3)
    box(cx + 43.0, 73.0, 15.6, 6.8, "5-Tap Checklist [PoC]", "Text/voice note +\nface-blurred photo", fc="#fff", ec="#0d9488", fs=7.3)

    # Layer 3: Validation & Intelligence
    box(cx, 60.2, cw, 9.6, "", fc="#eef2ff", ec="#4f46e5", lw=1.2)
    ax.text(cx + 1.0, 68.5, "3. VALIDATION\n& TRIAGE", fontsize=8.2, fontweight="bold", color="#3730a3", va="top")
    box(cx + 11.2, 61.3, 12.6, 7.4, "Misuse Guard", "Rate limit &\nbounds [PoC]", fc="#fff", ec="#4f46e5", fs=7.3)
    box(cx + 24.7, 61.3, 15.8, 7.4, "Hybrid Triage [PoC]", "Checklist-first +\nno AI downgrade", fc="#fff", ec="#4f46e5", fs=7.3)
    box(cx + 41.4, 61.3, 17.2, 7.4, "112 Fallback [PoC]", "Low confidence -> plain\n112 + human review", fc="#fef2f2", ec="#b91c1c", fs=7.2, title_color="#b91c1c")

    # Central Engine
    box(cx, 46.5, cw, 11.5, "", fc="#ecfdf5", ec="#059669", lw=2.0)
    ax.text(cx + 1.0, 56.6, "CENTRAL ENGINE\n(Orchestrator)", fontsize=8.3, fontweight="bold", color="#065f46", va="top")
    box(cx + 12.2, 47.7, 14.8, 9.0, "Unique ID &\nCorrelation [PoC]", "500m / 15min merge;\nlink witness evidence", fc="#fff", ec="#059669", fs=7.2)
    box(cx + 27.9, 47.7, 14.8, 9.0, "State Machine\n& Audit Log [PoC]", "Actor, transition &\ntimestamp history", fc="#fff", ec="#059669", fs=7.2)
    box(cx + 43.6, 47.7, 15.0, 9.0, "Response\nOrchestrator [PoC]", "Triggers ERSS, hospital\npicker & tracker", fc="#fff", ec="#059669", fs=7.2)

    # Layer 4: Response
    box(cx, 33.8, cw, 10.6, "", fc="#f5f3ff", ec="#7c3aed", lw=1.2)
    ax.text(cx + 1.0, 43.2, "4. RESPONSE", fontsize=8.6, fontweight="bold", color="#5b21b6", va="top")
    box(cx + 11.2, 34.9, 11.4, 8.4, "ERSS Adapter", "Open JSON\n[Simulated]", fc="#fffbeb", ec="#b45309", fs=7.2, ls="--")
    box(cx + 23.4, 34.9, 12.8, 8.4, "Hospital Picker", "Capability rank +\naccept/reroute [PoC]", fc="#fff", ec="#7c3aed", fs=7.1)
    box(cx + 37.0, 34.9, 10.4, 8.4, "First-Aid Guide", "EN/TA/HI\nsteps [PoC]", fc="#fff", ec="#7c3aed", fs=7.1)
    box(cx + 48.2, 34.9, 10.4, 8.4, "Override &\nFamily [Pitch]", "Dispatcher edit &\nSMS notify", fc="#faf5ff", ec="#9333ea", fs=7.0, ls="--")

    # Layer 5: Tracking
    box(cx, 24.4, cw, 7.4, "", fc="#fffbeb", ec="#d97706", lw=1.2)
    ax.text(cx + 1.0, 30.8, "5. TRACKING", fontsize=8.6, fontweight="bold", color="#b45309", va="top")
    box(cx + 12.2, 25.3, 27.0, 5.6, "Live Incident & Golden-Hour Timer [PoC Sim]", "EN_ROUTE -> AT_SCENE -> TRANSPORTING -> CLOSED", fc="#fff", ec="#d97706", fs=7.2)
    box(cx + 40.2, 25.3, 18.4, 5.6, "Ambulance ETA [Sim]", "Simulated road movement", fc="#fffbeb", ec="#b45309", fs=7.2, ls="--")

    # Layer 6: Data & Insights
    box(cx, 14.5, cw, 8.0, "", fc="#eff6ff", ec="#2563eb", lw=1.2)
    ax.text(cx + 1.0, 21.4, "6. DATA &\nINSIGHTS", fontsize=8.2, fontweight="bold", color="#1d4ed8", va="top")
    box(cx + 12.2, 15.4, 14.2, 6.2, "Crash Event Log", "SQLite audit\nmetrics [PoC]", fc="#fff", ec="#2563eb", fs=7.2)
    box(cx + 27.3, 15.4, 14.8, 6.2, "Authority Dashboard", "Triage & reroute\nKPIs [PoC]", fc="#fff", ec="#2563eb", fs=7.2)
    box(cx + 43.0, 15.4, 15.6, 6.2, "Golden-Hour Map", ">60m gaps & pre-\npositioning [PoC]", fc="#fff", ec="#059669", fs=7.2)

    # Vertical flow arrows in center
    for y_top, y_bot in [(82.8, 80.8), (72.0, 69.8), (60.2, 58.0), (46.5, 44.4), (33.8, 31.8), (24.4, 22.5)]:
        ax.annotate("", xy=(cx + cw / 2, y_bot), xytext=(cx + cw / 2, y_top),
                    arrowprops=dict(arrowstyle="->", lw=1.6, color="#0f2942"))

    # Right rail: Cross-Cutting Controls
    rx, rw = 80.5, 18.0
    box(rx, 26.0, rw, 65.0, "", fc="#f8fafc", ec="#94a3b8", lw=1.2)
    ax.text(rx + rw / 2, 89.6, "Cross-Cutting Controls", ha="center", va="top", fontsize=8.6, fontweight="bold", color="#0f2942")
    box(rx + 0.9, 73.5, rw - 1.8, 13.0, "Privacy & Security", "Face blur (OpenCV),\nEXIF strip, 24h delete,\nconsent flags [PoC]", fc="#fff", ec="#64748b", fs=7.3)
    box(rx + 0.9, 58.0, rw - 1.8, 13.5, "Delivery Fallback", "Offline queue + <=160c\nSMS CRC16 codec +\nsim gateway [PoC Sim]", fc="#fffbeb", ec="#b45309", fs=7.2, ls="--")
    box(rx + 0.9, 43.0, rw - 1.8, 13.0, "Open Incident Spec", "JSON + OpenAPI v1.0\nfor ERSS-112 handoff\n[PoC Simulated]", fc="#fff", ec="#1d4ed8", fs=7.3)
    box(rx + 0.9, 28.0, rw - 1.8, 13.0, "Evaluation Simulator", "50 reproducible test\nscenarios & failure\nboundaries [PoC]", fc="#fff", ec="#059669", fs=7.3)

    # Legend at bottom
    box(1.5, 2.5, 97.0, 9.5, "", fc="#f8fafc", ec="#cbd5e1", lw=1.0)
    ax.text(3.0, 10.6, "Stage & Simulation Legend (Honest Claim Boundaries):", fontsize=8.8, fontweight="bold", color="#0f2942", va="top")
    box(3.0, 3.8, 19.5, 4.2, "PoC (Implemented)", fc="#ffffff", ec="#0284c7", fs=7.6)
    box(24.5, 3.8, 22.5, 4.2, "PoC (Simulated Integration)", fc="#fffbeb", ec="#b45309", fs=7.6, ls="--")
    box(49.0, 3.8, 22.5, 4.2, "Pitch Stage (Designed Workflow)", fc="#faf5ff", ec="#9333ea", fs=7.6, ls="--")
    box(73.5, 3.8, 23.0, 4.2, "Roadmap (Future Partner API)", fc="#f1f5f9", ec="#64748b", fs=7.6, ls=":")

    plt.tight_layout(pad=0.3)
    fig.savefig(out_path, dpi=220)
    plt.close(fig)


if __name__ == "__main__":
    draw_architecture(r"V:\Road Safety\FirstWitness-PoC\docs\architecture_diagram.png")
    print("Saved updated architecture diagram.")
