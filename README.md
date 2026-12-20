# FirstWitness

**ERSS-112 Compatible Post-Crash Intelligence & Golden-Hour Coverage Layer**  
*Road Safety Innovation Challenge & Hackathon 2027 — Theme 3: Emergency Care that Saves Crash Victims*

![FirstWitness Updated Six-Layer System Architecture](docs/architecture_diagram.png)

---

## 1. Theme and Problem

**Selected Theme:** Theme 3 — Emergency Care that Saves Crash Victims.

On Indian highways and rural connector roads, bystander emergency calls often lack exact GPS coordinates, structured injury severity, and deduplication across multiple witnesses. Existing dispatch workflows also frequently route crash victims to the nearest clinic rather than a hospital with neurosurgical, blood-bank, or ICU trauma capability, losing critical minutes of the 60-minute golden hour. According to the Ministry of Road Transport and Highways (MoRTH) *Road Accidents in India 2023* report, India recorded **4,80,583** road crashes and **1,72,890** fatalities in 2023, with National Highways accounting for **36.5%** of fatalities (**63,112** deaths) despite comprising roughly 5% of total road length.

---

## 2. Solution Overview

FirstWitness is a software layer built around one core rule:

> **One accident → One incident → One coordinated emergency response → One measurable outcome.**

It does **not** replace ERSS-112 or state 108 ambulance services. Instead, it turns unstructured bystander inputs (auto-detected device GPS, 10-aspect injury checklist, privacy-redacted scene photo, or offline `<=160`-character SMS fallback) into an authoritative, deduplicated, auditable incident record with an Open Incident JSON handoff, capability-matched trauma hospital routing (both along the NH-48 corridor and regionally across Tamil Nadu / India), a live interactive Google Maps / Leaflet locator, and a Golden-Hour Coverage Map for pre-positioning ambulances.

**Primary users:**
- **Bystanders / Good Samaritans** at a crash site (protected under Section 134A of the Motor Vehicles Act, 1988).
- **Emergency Dispatchers** reviewing structured checklist data, linked witness evidence, capability-ranked hospitals (with accept/decline auto-reroute), and logged human overrides.
- **Highway & Health Authorities** exporting patient status PDFs, tracking live ambulances, and using the Golden-Hour Coverage Map to identify road segments `>60` minutes from trauma-capable care.

---

## 3. How It Works

| Layer / Component | What It Does | Stage |
|---|---|---|
| **1. Input** | No-install Web App, Highway QR entry, Telegram Bot simulator, interactive mini-map pin-drop, auto device GPS + reverse geocoding + manual `Set Location` | `PoC` (`Telegram Simulated`) |
| **1b. Delivery Fallback** | Browser offline queue + compact `<=160`-char 10-flag SMS encoder/decoder with CRC16 checksum + live SMS delivery receipt verification (`/api/v1/sms/receipts`) | `PoC (Simulated Gateway)` |
| **2. Capture** | Section 134A Good Samaritan consent, 10-aspect injury & hazard checklist, text note keyword detection, OpenCV face-blurred & EXIF-stripped photo | `PoC` |
| **3. Validation & Triage** | Anti-spam rate-limit guard (`5` reports / `120 s`), checklist-first hybrid triage (AI/text signals can escalate risk but never downgrade severity), low-confidence fallback to plain `112` | `PoC` |
| **Central Engine** | Unique Incident ID (`FW-2026-XXXX`), `500 m / 15 min` duplicate correlation (links witness evidence), 10-state lifecycle + exception states, timestamped audit log, password-protected system reset | `PoC` |
| **4. Response** | Open Incident JSON (`OpenAPI v1.0`), capability-ranked hospital picker (NH-48 graph + regional trauma centers + filtered OSM lookup) with accept/decline rerouting, EN/TA/HI first-aid guide, dispatcher override | `PoC` (`ERSS Simulated`), `Pitch` (family notify) |
| **5. Tracking & Export** | Live incident lifecycle tracker, ticking 60-min golden-hour countdown, simulated ambulance coordinates & Google Maps route links, one-click Landscape A4 **Patients Status PDF** export | `PoC (Simulated)` |
| **6. Data & Insights** | Interactive Crash-Focused & Corridor Google Maps/Leaflet view, Authority Dashboard bar charts, Golden-Hour Coverage Map (`>60 min` gap detection & pre-positioning optimizer) | `PoC` |
| **External Telemetry** | Automated OEM eCall / telematics crash triggers & live government 112/hospital APIs | `Roadmap` |

### Incident Lifecycle State Machine
`REPORTED → VALIDATING → TRIAGING → DISPATCH_PENDING → DISPATCH_ACKNOWLEDGED → AMBULANCE_ASSIGNED → EN_ROUTE → AT_SCENE → TRANSPORTING → CLOSED`  
Controlled exception states: `NEEDS_HUMAN_REVIEW`, `DISPATCH_FAILED`, `HOSPITAL_DECLINED`.

---

## 4. Setup and Run

### Prerequisites
- Python 3.10+

### Quick Launch (Windows)
Double-click **`start_ui.bat`** inside `FirstWitness-PoC\` (or `Open_FirstWitness_UI.bat` in the parent folder). It automatically checks Python, seeds 3 demo incidents on first run, starts FastAPI/Uvicorn, and opens `http://127.0.0.1:8000` in your browser.

### Manual Installation & Startup
```bash
cd FirstWitness-PoC
pip install -r requirements.txt

# Optional: populate 3 demo incidents (multi-witness merge, SMS fallback, 112 fallback)
python -m scripts.seed_demo

# Start the web application and OpenAPI server
uvicorn app.main:app --reload --port 8000
```
Open `http://127.0.0.1:8000` in any browser. Interactive API documentation (including the Open Incident Specification schema) is available at `http://127.0.0.1:8000/docs`.

### Running Tests & Evaluation Suite
```bash
# Unit & integration tests (12 tests)
python -m tests.run_all

# Reproducible 50-scenario evaluation benchmark
python -m scripts.run_eval
```

---

## 5. Data or Components

This is a **software-only PoC** with zero custom electronics cost (`Rs 0` hardware BOM beyond standard smartphones and cloud hosting).

- **`app/data/corridor.json`**: Curated road-network graph of the **NH-48 (Sriperumbudur–Krishnagiri) corridor and SH-9 / SH-127 rural feeder spurs** (18 corridor nodes, 17 road edges, 7 hospitals across Level I / II / III trauma tiers, and 3 baseline ALS ambulance stations).
  - *Explicit assumptions:* Free-flow highway speed `62–68 km/h`, rural spur speed `34–42 km/h`, `6 min` dispatch mobilization, `8 min` on-scene stabilization, `60 min` golden-hour threshold. Hospital ICU bed availability is simulated.
- **`app/data/regional_hospitals.json`**: Curated Level I / II / III trauma centers across Coimbatore, Palakkad, Erode, Salem, Tiruchirappalli, Hosur, Chennai, Madurai, and Bengaluru (with filtered OpenStreetMap hospital lookup fallback for any other coordinates).
- **Software stack:** FastAPI, Uvicorn, Pydantic, SQLite (WAL mode), OpenCV (`haarcascade_frontalface_default.xml` for automatic face blur), Pillow (EXIF metadata removal), ReportLab (Patients Status PDF export), Leaflet + Google Maps / OpenStreetMap layers, Vanilla HTML/CSS/SVG/JS.

---

## 6. Results

### Observed Test & Benchmark Output
Running `python -m tests.run_all` and `python -m scripts.run_eval`:
- **Unit & integration tests:** **12 / 12 passed** (including 10-flag SMS roundtrip, out-of-corridor Ettimadai → Coimbatore Level I trauma routing, password-protected system reset, PDF export validation, and Google Maps ambulance locator URLs).
- **50-scenario evaluation simulator:** **50 / 50 scenarios passed (100.0%)** in **~293–426 ms**:
  - Checklist-first triage & AI non-downgrade invariant: `15 / 15`
  - Multi-witness duplicate correlation (2 channels → 1 incident): `10 / 10`
  - Compact `<=160`-char SMS codec round-trip & CRC rejection: `10 / 10`
  - Low-confidence plain-112 fallback & human review routing: `5 / 5`
  - Capability-aware hospital routing & decline rerouting: `5 / 5`
  - Rate-limit misuse guard blocking rapid spam: `5 / 5`
- **Golden-Hour Coverage Map (68 sampled corridor points, every ~5 km):**
  - Baseline coverage (`<= 60 min` total time to Level I/II trauma care): **38.2%** (mean **98.3 min**).
  - With 2 recommended ambulance pre-positioning sites (**Kaveripakkam** and **Natrampalli**): **50.0%** (**+11.8 percentage points**, mean reduced to **92.4 min**).

### Known Limitations
1. **Simultaneous opposite-carriageway crashes (`<500 m` apart, `<15 min`):** Merged into one incident until a dispatcher overrides or opens a separate record.
2. **Complete cellular dead zones (neither data nor SMS):** Reports stay queued in browser storage and prompt direct `112` dialing.
3. **Long landmarks in SMS fallback:** Truncated to 20 ASCII characters to keep the `<=160`-character SMS ceiling.
4. **Static free-flow routing:** Travel times do not model peak-hour congestion or flood detours.
5. **Simulated external interfaces:** ERSS-112 dispatch, SMS gateway delivery, ambulance movement, and hospital bed availability are simulated in this PoC.

---

## 7. Live Deployment, Demo & Pitch Links

- **Live Web App (Public HTTPS):** https://firstwitness-poc.onrender.com *(auto-seeded on boot; free-tier instance may take ~30–50s to wake if idle)*
- **Interactive API Docs (OpenAPI / Swagger):** https://firstwitness-poc.onrender.com/docs
- **GitHub Repository:** https://github.com/Hrithick28/firstwitness-poc
- **Idea Submission (Google Drive):** https://drive.google.com/file/d/1o7CV4SVCeTbhhWohI56uloXpln10A5iV/view?usp=sharing
- **Demo Video (Google Drive):** https://drive.google.com/file/d/13NXZzMFKqriAy5evIkUCeR9Yf5hisk77/view?usp=sharing
- **Pitch Deck (Google Slides):** https://docs.google.com/presentation/d/12kT1yKx7RPr8jf0Ak4dj6Rsx3AsTX1Xj/edit?usp=sharing&ouid=104761041961185153524&rtpof=true&sd=true

---

## 8. Team

| Member Name | Role & Contribution |
|---|---|
| **Hrithick B** | **Team Lead & Core Architect** — Six-layer system architecture, Central Incident Management Engine, 10-state lifecycle & audit log, duplicate correlation, checklist-first hybrid triage, ERSS Open Incident JSON API, and system reset security |
| **Deepak K** | **Routing & Geospatial Intelligence** — NH-48 corridor graph routing, Golden-Hour Coverage Map & pre-positioning optimizer, regional trauma hospital registry (`regional_hospitals.json` + OSM lookup), and live Google Maps / Leaflet ambulance locator |
| **Shailesh R K** | **Frontend Command UI & Resilient Capture** — Interactive 5-tab command interface, auto device GPS & reverse geocoding, 10-aspect injury checklist & live triage estimator, `<=160`-char SMS codec + delivery receipts, and Landscape A4 Patients PDF export |
| **Prajin K** | **Privacy, Verification & Documentation** — OpenCV face blurring & Pillow EXIF metadata stripping, multilingual first-aid protocols (EN/TA/HI), 50-scenario evaluation simulator, 12-test verification suite, and repository documentation |
