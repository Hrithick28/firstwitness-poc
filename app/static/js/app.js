const STATE_ORDER = [
  "REPORTED", "VALIDATING", "TRIAGING", "DISPATCH_PENDING",
  "DISPATCH_ACKNOWLEDGED", "AMBULANCE_ASSIGNED", "EN_ROUTE",
  "AT_SCENE", "TRANSPORTING", "CLOSED"
];

const FRIENDLY_STATE = {
  REPORTED: "Reported",
  VALIDATING: "Validated",
  TRIAGING: "Triaged",
  DISPATCH_PENDING: "Awaiting Hospital",
  DISPATCH_ACKNOWLEDGED: "Hospital Confirmed",
  AMBULANCE_ASSIGNED: "Ambulance Assigned",
  EN_ROUTE: "Ambulance En Route",
  AT_SCENE: "At Crash Scene",
  TRANSPORTING: "Going to Hospital",
  CLOSED: "Completed",
  NEEDS_HUMAN_REVIEW: "Needs Dispatcher Review",
  DISPATCH_FAILED: "Dispatch Failed",
  HOSPITAL_DECLINED: "Hospital Declined"
};

let selectedIncidentId = null;
let offlineQueue = JSON.parse(localStorage.getItem("fw_offline_queue") || "[]");
let corridorData = null;
let leafletMap = null;
let leafletLayerGroup = null;
let miniMap = null;
let miniPin = null;
let useSvgFallback = false;
let lastFocusMode = "auto";
let activeTickerTimer = null;

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function sevPill(sev) {
  const map = { CRITICAL: "pill-crit", SEVERE: "pill-sev", MODERATE: "pill-mod", LOW: "pill-ok" };
  return `<span class="pill ${map[sev] || "pill-poc"}">${esc(sev)}</span>`;
}

function showToast(msg) {
  const el = document.getElementById("global-toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.remove("hidden");
  setTimeout(() => el.classList.add("hidden"), 3200);
}

// ---------------------------------------------------------------------------
// Header Live Counters & Tab Navigation
// ---------------------------------------------------------------------------
async function refreshHeaderStats() {
  try {
    const res = await fetch("/api/v1/incidents");
    if (!res.ok) return;
    const data = await res.json();
    const list = data.incidents || [];
    const active = list.filter((i) => i.state !== "CLOSED").length;
    const crit = list.filter((i) => i.severity === "CRITICAL" && i.state !== "CLOSED").length;
    document.getElementById("hdr-active-cnt").textContent = active;
    document.getElementById("hdr-crit-cnt").textContent = crit;
    document.getElementById("tab-disp-count").textContent = list.length;
  } catch (_) {}
}

document.querySelectorAll(".tab").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById(`tab-${btn.dataset.tab}`).classList.add("active");

    if (btn.dataset.tab === "dispatcher") loadIncidents();
    if (btn.dataset.tab === "tracker") loadTracker();
    if (btn.dataset.tab === "coverage") loadCoverage();
    if (btn.dataset.tab === "dashboard") loadDashboardMetrics();
  });
});

// ---------------------------------------------------------------------------
// Complete System Reset Modal
// ---------------------------------------------------------------------------
const resetModal = document.getElementById("reset-modal");
const resetPwdInput = document.getElementById("reset-password-input");
const resetModalMsg = document.getElementById("reset-modal-msg");

document.getElementById("btn-open-reset-modal").addEventListener("click", () => {
  resetPwdInput.value = "";
  resetPwdInput.type = "password";
  document.getElementById("toggle-show-reset-pwd").checked = false;
  resetModalMsg.textContent = "";
  resetModal.classList.remove("hidden");
  resetPwdInput.focus();
});

document.getElementById("toggle-show-reset-pwd").addEventListener("change", (e) => {
  resetPwdInput.type = e.target.checked ? "text" : "password";
});

document.getElementById("btn-cancel-reset").addEventListener("click", () => {
  resetModal.classList.add("hidden");
});

resetPwdInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter") {
    e.preventDefault();
    executeSystemReset(false);
  }
});

async function executeSystemReset(reseedDemo) {
  const pwd = resetPwdInput.value.trim();
  if (!pwd) {
    resetModalMsg.textContent = "Please enter access password.";
    resetPwdInput.focus();
    return;
  }
  resetModalMsg.textContent = "Resetting system...";
  try {
    const res = await fetch("/api/v1/system/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ password: pwd, reseed_demo: reseedDemo })
    });
    const data = await res.json();
    if (!res.ok) {
      resetModalMsg.textContent = data.detail || "Incorrect password.";
      return;
    }
    offlineQueue = [];
    localStorage.setItem("fw_offline_queue", "[]");
    updateQueueUI();
    selectedIncidentId = null;
    lastFocusMode = "auto";
    resetFormFields();
    await Promise.all([refreshHeaderStats(), loadSmsReceipts(), loadIncidents(), loadTracker(), loadDashboardMetrics()]);
    if (document.getElementById("tab-coverage").classList.contains("active")) {
      await loadCoverage();
    }
    resetModal.classList.add("hidden");
    showToast(reseedDemo ? "System reset to 3 clean demo samples." : "All incidents wiped completely (0 incidents).");
  } catch (err) {
    resetModalMsg.textContent = "Server error while resetting. Check connection.";
  }
}

document.getElementById("btn-confirm-wipe").addEventListener("click", () => executeSystemReset(false));
document.getElementById("btn-confirm-reseed").addEventListener("click", () => executeSystemReset(true));

// ---------------------------------------------------------------------------
// Interactive Mini-Map, Device GPS, Manual Set Location & Reverse Geocode
// ---------------------------------------------------------------------------
function initMiniMap(lat, lon) {
  if (typeof L === "undefined") return;
  if (!miniMap) {
    miniMap = L.map("bystander-mini-map", {
      zoomControl: false,
      attributionControl: false
    }).setView([lat, lon], 13);
    L.tileLayer("https://{s}.google.com/vt/lyrs=m&x={x}&y={y}&z={z}", {
      maxZoom: 19,
      subdomains: ["mt0", "mt1", "mt2", "mt3"]
    }).addTo(miniMap);

    miniPin = L.marker([lat, lon], { draggable: true }).addTo(miniMap);
    miniPin.on("dragend", async (ev) => {
      const p = ev.target.getLatLng();
      applyLocation(p.lat, p.lng, "Looking up street/road name...", "Pinned on Map", "pill-poc", null, false);
      const place = await reverseGeocode(p.lat, p.lng);
      document.getElementById("landmark_text").value = place;
    });
    miniMap.on("click", async (ev) => {
      const { lat: clat, lng: clon } = ev.latlng;
      applyLocation(clat, clon, "Looking up street/road name...", "Pinned on Map", "pill-poc", null, false);
      const place = await reverseGeocode(clat, clon);
      document.getElementById("landmark_text").value = place;
    });
  } else {
    miniMap.setView([lat, lon], 13);
    if (miniPin) miniPin.setLatLng([lat, lon]);
  }
}

async function loadCorridorPresets() {
  const res = await fetch("/api/v1/corridor");
  corridorData = await res.json();
  const sel = document.getElementById("location-preset");
  corridorData.nodes.forEach((n) => {
    const opt = document.createElement("option");
    opt.value = n.id;
    opt.textContent = `${n.name} (${n.road}, km ${n.km})`;
    sel.appendChild(opt);
  });
  sel.addEventListener("change", () => {
    const node = corridorData.nodes.find((n) => n.id === sel.value);
    if (node) {
      applyLocation(node.lat, node.lon, `${node.road} ${node.name} (km ${node.km})`, "Demo Spot Selected", "pill-poc", null);
    }
  });
}

function updateCoordsReadout(lat, lon, accuracyM) {
  const accText = accuracyM ? ` (±${Math.round(accuracyM)} m)` : "";
  document.getElementById("gps-coords-display").innerHTML =
    `GPS: <strong>${Number(lat).toFixed(5)}, ${Number(lon).toFixed(5)}</strong>${accText} &bull; <a class="gmap-link" href="https://maps.google.com/?q=${lat},${lon}" target="_blank" rel="noopener">Verify on Google Maps</a>`;
}

function applyLocation(lat, lon, placeText, badgeText, badgeClass, accuracyM, recenterMini = true) {
  document.getElementById("lat").value = Number(lat).toFixed(5);
  document.getElementById("lon").value = Number(lon).toFixed(5);
  if (placeText) {
    document.getElementById("landmark_text").value = placeText;
  }
  const badge = document.getElementById("gps-status-badge");
  badge.textContent = badgeText;
  badge.className = `pill ${badgeClass}`;
  updateCoordsReadout(lat, lon, accuracyM);
  if (recenterMini) {
    initMiniMap(Number(lat), Number(lon));
  } else if (miniPin) {
    miniPin.setLatLng([Number(lat), Number(lon)]);
  }
}

async function reverseGeocode(lat, lon) {
  try {
    const resp = await fetch(
      `https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat=${lat}&lon=${lon}&zoom=16`,
      { headers: { "Accept": "application/json" } }
    );
    if (resp.ok) {
      const data = await resp.json();
      if (data && data.display_name) {
        const parts = data.display_name.split(",").slice(0, 3).map((s) => s.trim());
        return parts.join(", ");
      }
    }
  } catch (_) {}

  if (corridorData && corridorData.nodes) {
    let best = null;
    let bestD = Infinity;
    for (const n of corridorData.nodes) {
      const d = Math.hypot(n.lat - lat, n.lon - lon);
      if (d < bestD) { bestD = d; best = n; }
    }
    if (best && bestD < 0.35) {
      return `Near ${best.road} ${best.name} (km ${best.km})`;
    }
  }
  return `Location (${Number(lat).toFixed(4)}, ${Number(lon).toFixed(4)})`;
}

async function detectDeviceLocation(isManualClick = false) {
  const badge = document.getElementById("gps-status-badge");
  badge.textContent = "Detecting device GPS...";
  badge.className = "pill pill-mod";

  if (!navigator.geolocation) {
    applyLocation(
      document.getElementById("lat").value,
      document.getElementById("lon").value,
      document.getElementById("landmark_text").value || "Manual / Demo Location",
      "Browser GPS unsupported — pin or set GPS",
      "pill-sim",
      null
    );
    return;
  }

  navigator.geolocation.getCurrentPosition(
    async (pos) => {
      const { latitude, longitude, accuracy } = pos.coords;
      applyLocation(latitude, longitude, "Looking up street/road name...", `Device GPS Locked (±${Math.round(accuracy)} m)`, "pill-ok", accuracy);
      const place = await reverseGeocode(latitude, longitude);
      document.getElementById("landmark_text").value = place;
    },
    async () => {
      if (isManualClick) {
        badge.textContent = "Location permission blocked — click map or Set Location";
        badge.className = "pill pill-crit";
      } else {
        applyLocation(
          document.getElementById("lat").value,
          document.getElementById("lon").value,
          document.getElementById("landmark_text").value || "NH-48 Ambur Bypass KM 149",
          "GPS permission off — using default spot",
          "pill-sim",
          null
        );
      }
    },
    { enableHighAccuracy: true, timeout: 7000, maximumAge: 30000 }
  );
}

document.getElementById("btn-detect-gps").addEventListener("click", () => detectDeviceLocation(true));
document.getElementById("btn-reset-location").addEventListener("click", () => {
  document.getElementById("location-preset").value = "";
  detectDeviceLocation(true);
});

document.getElementById("btn-set-latlon").addEventListener("click", async () => {
  const latVal = parseFloat(document.getElementById("lat").value);
  const lonVal = parseFloat(document.getElementById("lon").value);
  if (Number.isNaN(latVal) || Number.isNaN(lonVal) || latVal < -90 || latVal > 90 || lonVal < -180 || lonVal > 180) {
    const badge = document.getElementById("gps-status-badge");
    badge.textContent = "Invalid Latitude (-90..90) or Longitude (-180..180)";
    badge.className = "pill pill-crit";
    return;
  }
  document.getElementById("location-preset").value = "";
  applyLocation(latVal, lonVal, "Resolving exact place name...", "Manual GPS Set", "pill-poc", null);
  const place = await reverseGeocode(latVal, lonVal);
  document.getElementById("landmark_text").value = place;
});

// ---------------------------------------------------------------------------
// Real-Time Interactive Triage Preview & Language Switcher
// ---------------------------------------------------------------------------
const CLIENT_FIRST_AID = {
  scene_safety: {
    en: ["1. Protect Scene", "Park clear of traffic, switch on hazard lights, keep bystanders off carriageway."],
    ta: ["1. இடத்தைப் பாதுகாக்கவும்", "போக்குவரத்திற்கு இடையூறின்றி நிறுத்தி ஹசார்ட் விளக்குகளை போடவும்."],
    hi: ["1. स्थल सुरक्षित करें", "यातायात से हटकर रुकें, हैज़र्ड लाइट जलाएं और सड़क से भीड़ हटाएं।"]
  },
  airway_or_unconscious: {
    en: ["Airway & Breathing", "Tap shoulders loudly. Do NOT remove tight helmet unless vomiting or unable to breathe."],
    ta: ["மூச்சு சோதனை", "தோளைத் தட்டி பேசவும். வாந்தி/மூச்சுத் திணறல் இல்லாவிட்டால் ஹெல்மெட்டை அகற்றாதீர்கள்."],
    hi: ["सांस और होश", "कंधे थपथपाएं। उल्टी या सांस रुकने की स्थिति न हो तो हेलमेट न उतारें।"]
  },
  hemorrhage: {
    en: ["Control Bleeding", "Apply firm steady pressure with clean cloth. Layer fresh cloth on top if soaked."],
    ta: ["இரத்தப்போக்கு கட்டுப்பாடு", "சுத்தமான துணியால் காயத்தின் மீது நேரடியாக அழுத்தம் கொடுக்கவும்."],
    hi: ["रक्तस्राव रोकें", "साफ कपड़े से घाव पर सीधा दबाव डालें; भीगा कपड़ा न हटाएं।"]
  },
  head_or_spine_injury: {
    en: ["Head / Spine Protection", "Do NOT lift or twist neck. Steady the head gently with rolled cloth on both sides."],
    ta: ["தலை / முதுகு பாதுகாப்பு", "தூக்கவோ கழுத்தைத் திருப்பவோ வேண்டாம். இருபுறமும் துணியால் ஆதரவு கொடுங்கள்."],
    hi: ["सिर / रीढ़ सुरक्षा", "घायल को उठाएं नहीं। सिर के दोनों ओर कपड़े से सहारा देकर स्थिर रखें।"]
  },
  suspected_fracture: {
    en: ["Fracture Support", "Do NOT straighten bent limbs. Support injured limb in position with folded cloth/cardboard."],
    ta: ["எலும்பு முறிவு", "வளைந்த கை/காலை நேராக்க வேண்டாம். துணி/அட்டையால் அசையாமல் தாங்கவும்."],
    hi: ["हड्डी की चोट", "मुड़े अंग को सीधा न करें; गत्ते या कपड़े से सहारा दें।"]
  },
  chest_or_abdominal_trauma: {
    en: ["Internal Impact Care", "Do NOT give water or food by mouth. Loosen tight belts and collars."],
    ta: ["மார்பு / வயிறு காயம்", "தண்ணீர் அல்லது உணவு கொடுக்க வேண்டாம். பெல்ட், காலரை தளர்த்தவும்."],
    hi: ["सीने / पेट की चोट", "पानी या भोजन न दें। तंग बेल्ट और कॉलर ढीला करें।"]
  },
  extrication_needed: {
    en: ["Trapped Victim", "Do not pull trapped limbs forcefully. Reassure victim until rescue crew arrives."],
    ta: ["சிக்கிய நபர்", "கை கால்களை இழுக்காதீர்கள். மீட்புக் குழு வரும் வரை அமைதிப்படுத்தவும்."],
    hi: ["फंसे हुए घायल", "फंसे अंगों को न खींचें; बचाव दल आने तक शांत रखें।"]
  },
  fire_or_fuel_hazard: {
    en: ["Fire / Burns", "Turn off ignition if safe. Cool burns with clean water; never apply ice, oil or toothpaste."],
    ta: ["தீ / எரிபொருள்", "இக்னிஷனை அணைக்கவும். தீக்காயத்திற்கு சுத்தமான நீர் ஊற்றவும்; ஐஸ்/எண்ணெய் வேண்டாம்."],
    hi: ["आग / जलन", "इग्निशन बंद करें। जले हिस्से पर साफ पानी डालें; बर्फ या तेल न लगाएं।"]
  },
  vulnerable_victim: {
    en: ["Child / Elderly / Pregnant", "Keep warm against shock. Tilt pregnant victim slightly left using cloth under right hip."],
    ta: ["குழந்தை / கர்ப்பிணி", "குளிரிலிருந்து காக்கவும். கர்ப்பிணி வலது இடுப்பின் கீழ் துணி வைத்து இடது சாய்க்கவும்."],
    hi: ["बच्चे / बुजुर्ग / गर्भवती", "गर्म रखें। गर्भवती महिला के दाहिने कूल्हे के नीचे कपड़ा रखकर हल्का बाईं ओर झुकाएं।"]
  }
};

function updateLiveTriagePreview() {
  const cl = getChecklistFromForm();
  const caps = [];
  const hazards = [];
  if (cl.unconscious_or_breathing_issue) { hazards.push("airway_or_unconscious"); caps.push("neuro", "icu"); }
  if (cl.heavy_bleeding) { hazards.push("hemorrhage"); caps.push("blood_bank"); }
  if (cl.head_or_spine_injury) { hazards.push("head_or_spine_injury"); caps.push("neuro", "icu"); }
  if (cl.suspected_fracture) { hazards.push("suspected_fracture"); caps.push("ortho"); }
  if (cl.chest_or_abdominal_trauma) { hazards.push("chest_or_abdominal_trauma"); caps.push("icu", "blood_bank"); }
  if (cl.trapped_in_vehicle) { hazards.push("extrication_needed"); caps.push("ortho", "icu"); }
  if (cl.fire_or_fuel_leak) { hazards.push("fire_or_fuel_hazard"); caps.push("burn", "icu"); }
  if (cl.high_speed_or_ejected) { caps.push("neuro", "ortho"); }
  if (cl.vulnerable_victim) { hazards.push("vulnerable_victim"); caps.push("icu", "pediatric_obg"); }
  if (cl.multiple_victims || cl.victim_count >= 2) { caps.push("icu"); }

  const sevFlags = [cl.heavy_bleeding, cl.suspected_fracture, cl.chest_or_abdominal_trauma, cl.trapped_in_vehicle, cl.high_speed_or_ejected, cl.vulnerable_victim, cl.multiple_victims].filter(Boolean).length;
  let sev = "LOW";
  let pillCls = "pill-ok";
  if (cl.unconscious_or_breathing_issue || cl.fire_or_fuel_leak || cl.head_or_spine_injury || (cl.heavy_bleeding && cl.trapped_in_vehicle) || cl.victim_count >= 4 || sevFlags >= 3) {
    sev = "CRITICAL"; pillCls = "pill-crit";
  } else if (sevFlags >= 1) {
    sev = "SEVERE"; pillCls = "pill-sev";
  } else if (document.getElementById("voice_or_text_note").value.trim()) {
    sev = "MODERATE"; pillCls = "pill-mod";
  }

  const badge = document.getElementById("preview-sev-badge");
  badge.textContent = sev;
  badge.className = `pill ${pillCls}`;
  const uniqCaps = [...new Set(caps)];
  document.getElementById("preview-caps-text").textContent = uniqCaps.length
    ? `Required care: ${uniqCaps.join(", ")}`
    : "No injury taps yet — low confidence triggers 112 fallback";

  // Also refresh local first-aid preview if user hasn't submitted yet
  const lang = document.getElementById("language").value || "en";
  const keys = ["scene_safety", ...hazards];
  const box = document.getElementById("first-aid-panel");
  box.innerHTML = keys.filter((k) => CLIENT_FIRST_AID[k]).map((k, idx) => {
    const [t, s] = CLIENT_FIRST_AID[k][lang] || CLIENT_FIRST_AID[k].en;
    return `<div class="fa-step-card"><span class="fa-num">${idx + 1}</span><div><strong>${esc(t)}</strong><br/>${esc(s)}</div></div>`;
  }).join("") + `<p class="subtext">Adapted from Indian Red Cross &amp; St John Ambulance bystander protocols.</p>`;
}

document.querySelectorAll(".tap-tile input, #victim_count, #voice_or_text_note").forEach((el) => {
  el.addEventListener("change", updateLiveTriagePreview);
  el.addEventListener("input", updateLiveTriagePreview);
});

document.querySelectorAll(".lang-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".lang-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    document.getElementById("language").value = btn.dataset.lang;
    updateLiveTriagePreview();
  });
});
document.getElementById("language").addEventListener("change", (e) => {
  document.querySelectorAll(".lang-btn").forEach((b) => b.classList.toggle("active", b.dataset.lang === e.target.value));
  updateLiveTriagePreview();
});

// ---------------------------------------------------------------------------
// Checklist & Form Reset Controls
// ---------------------------------------------------------------------------
function clearChecklistTaps(keepDefaults = false) {
  document.getElementById("chk_unconscious").checked = false;
  document.getElementById("chk_bleeding").checked = keepDefaults;
  document.getElementById("chk_head_spine").checked = false;
  document.getElementById("chk_fracture").checked = false;
  document.getElementById("chk_chest_abd").checked = false;
  document.getElementById("chk_trapped").checked = false;
  document.getElementById("chk_fire").checked = false;
  document.getElementById("chk_high_speed").checked = false;
  document.getElementById("chk_vulnerable").checked = false;
  document.getElementById("chk_multiple").checked = keepDefaults;
  updateLiveTriagePreview();
}

function resetFormFields() {
  clearChecklistTaps(false);
  document.getElementById("victim_count").value = 1;
  document.getElementById("voice_or_text_note").value = "";
  document.getElementById("photo_file").value = "";
  document.getElementById("consent_accepted").checked = true;
  document.getElementById("anonymous_helper").checked = true;
  document.getElementById("channel").value = "web_app";
  document.getElementById("reporter_token").value = "bystander-01";
  document.getElementById("skip_rate_limit").checked = false;
  document.getElementById("report-result").classList.add("hidden");
  document.getElementById("testing-sim-result").classList.add("hidden");
  resetSmsSection();
  updateLiveTriagePreview();
}

document.getElementById("btn-clear-checklist").addEventListener("click", () => {
  clearChecklistTaps(false);
  showToast("Injury taps cleared.");
});
document.getElementById("btn-reset-form").addEventListener("click", () => {
  resetFormFields();
  detectDeviceLocation(false);
  showToast("Report form reset.");
});

// ---------------------------------------------------------------------------
// Testing Options: 2nd Witness Merge & Spam Guard Simulator
// ---------------------------------------------------------------------------
document.getElementById("btn-reset-testing").addEventListener("click", () => {
  document.getElementById("channel").value = "web_app";
  document.getElementById("reporter_token").value = "bystander-01";
  document.getElementById("skip_rate_limit").checked = false;
  document.getElementById("testing-sim-result").classList.add("hidden");
  showToast("Testing options reset.");
});

document.getElementById("btn-sim-2nd-witness").addEventListener("click", () => {
  const lat = parseFloat(document.getElementById("lat").value) || 12.7916;
  const lon = parseFloat(document.getElementById("lon").value) || 78.7167;
  const lat2 = (lat + 0.0009).toFixed(5);
  const lon2 = (lon + 0.0007).toFixed(5);
  document.getElementById("channel").value = "telegram_sim";
  document.getElementById("reporter_token").value = "bystander-02";
  applyLocation(lat2, lon2, document.getElementById("landmark_text").value, "2nd Witness (~120 m away)", "pill-poc", null, false);

  const out = document.getElementById("testing-sim-result");
  out.classList.remove("hidden", "warn");
  out.innerHTML = `<strong>2nd Witness Ready:</strong> Switched channel to <code>telegram_sim</code>, ID to <code>bystander-02</code>, and shifted GPS ~120 m away. Click <strong>Send Emergency Report</strong> to merge with the primary crash!`;
});

document.getElementById("btn-sim-spam").addEventListener("click", async () => {
  const token = `spam-test-${Date.now().toString().slice(-4)}`;
  document.getElementById("reporter_token").value = token;
  const out = document.getElementById("testing-sim-result");
  out.classList.remove("hidden", "warn");
  out.innerHTML = `Testing rate limiter with Reporter ID <code>${esc(token)}</code>...`;

  let allowed = 0;
  let blockedMsg = "";
  const baseLat = parseFloat(document.getElementById("lat").value) || 12.7916;
  const baseLon = parseFloat(document.getElementById("lon").value) || 78.7167;

  for (let i = 1; i <= 6; i++) {
    const res = await fetch("/api/v1/reports", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        channel: "web_app",
        consent_accepted: true,
        anonymous_helper: true,
        reporter_token: token,
        lat: baseLat + i * 0.02,
        lon: baseLon + i * 0.02,
        landmark_text: `Spam Guard Test #${i}`,
        checklist: { heavy_bleeding: true, victim_count: 1 },
        skip_rate_limit: false
      })
    });
    if (res.ok) allowed++;
    else {
      const err = await res.json();
      blockedMsg = `Report #${i} blocked (HTTP ${res.status}): ${err.detail}`;
      break;
    }
  }
  out.innerHTML = `<strong>Spam Guard Verified:</strong> Allowed ${allowed} reports in 120s window, then <strong>${esc(blockedMsg)}</strong>.`;
  refreshHeaderStats();
  loadDashboardMetrics();
});

// ---------------------------------------------------------------------------
// Bystander Submission & First Aid
// ---------------------------------------------------------------------------
function getChecklistFromForm() {
  return {
    unconscious_or_breathing_issue: document.getElementById("chk_unconscious").checked,
    heavy_bleeding: document.getElementById("chk_bleeding").checked,
    trapped_in_vehicle: document.getElementById("chk_trapped").checked,
    fire_or_fuel_leak: document.getElementById("chk_fire").checked,
    multiple_victims: document.getElementById("chk_multiple").checked,
    head_or_spine_injury: document.getElementById("chk_head_spine").checked,
    suspected_fracture: document.getElementById("chk_fracture").checked,
    chest_or_abdominal_trauma: document.getElementById("chk_chest_abd").checked,
    high_speed_or_ejected: document.getElementById("chk_high_speed").checked,
    vulnerable_victim: document.getElementById("chk_vulnerable").checked,
    victim_count: parseInt(document.getElementById("victim_count").value || "1", 10),
  };
}

function renderFirstAid(firstAid) {
  const box = document.getElementById("first-aid-panel");
  if (!firstAid) return;
  box.innerHTML = firstAid.steps.map((s, idx) => `
    <div class="fa-step-card">
      <span class="fa-num">${idx + 1}</span>
      <div><strong>${esc(s.title)}</strong><br/>${esc(s.step)}</div>
    </div>
  `).join("") + `<p class="subtext">${esc(firstAid.source_note)}</p>`;
}

function renderReportOutcome(data) {
  const box = document.getElementById("report-result");
  box.classList.remove("hidden", "warn");
  const inc = data.incident;
  if (inc.fallback_112_triggered) box.classList.add("warn");

  const hosp = inc.ranked_hospitals[0];
  const skippedL3 = inc.ranked_hospitals.find((h) => h.trauma_level === "Level III" && h.travel_minutes_estimated < (hosp ? hosp.travel_minutes_estimated : 999));
  box.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
      <strong>Report Sent &mdash; Incident <code>${esc(data.incident_id)}</code></strong>
      <div>${sevPill(inc.severity)} <span class="pill pill-poc">${esc(FRIENDLY_STATE[inc.state] || inc.state)}</span></div>
    </div>
    <div class="mt-sm">
      <div><strong>What happened:</strong> ${data.duplicate_correlated ? `Matched to existing crash nearby (${data.witness_report_count} witnesses linked).` : "Created one new coordinated incident record."}</div>
      <div><strong>Matched Trauma Hospital:</strong> ${hosp ? `<strong>${esc(hosp.name)}</strong> (${esc(hosp.trauma_level)} &bull; ${esc(hosp.city || "")} &bull; ${hosp.distance_km} km, ~${hosp.travel_minutes_estimated} min drive)` : "Pending"}</div>
      ${hosp && hosp.address ? `<div class="subtext">Address: ${esc(hosp.address)} &bull; Care matched: ${esc((hosp.matched_capabilities || []).join(", ") || "basic")}</div>` : ""}
      ${skippedL3 ? `<div class="subtext">Note: Skipped closer ${esc(skippedL3.name)} (Level III, ${skippedL3.distance_km} km) because it lacks ${esc((skippedL3.missing_capabilities || []).join(", "))}.</div>` : ""}
      <div><strong>Ambulance (Simulated):</strong> ${esc(inc.assigned_ambulance_id)} &mdash; ETA ~${inc.eta_minutes} min</div>
    </div>
    <div class="btn-row mt-sm">
      <button type="button" class="btn btn-secondary btn-sm" onclick="jumpToMap('${esc(data.incident_id)}')">View Crash &amp; Hospitals on Map &rarr;</button>
      <button type="button" class="btn btn-secondary btn-sm" onclick="jumpToDispatcher('${esc(data.incident_id)}')">Open Dispatcher Console</button>
    </div>
    ${inc.fallback_112_triggered ? `<div class="mt-sm"><strong>Low Confidence Fallback:</strong> Please also dial <strong>112</strong> directly and share GPS <code>${inc.lat}, ${inc.lon}</code>.</div>` : ""}
    ${data.photo_privacy ? `<div class="mt-sm"><strong>Privacy:</strong> EXIF removed &amp; ${data.photo_privacy.faces_blurred} face(s) blurred. <br/><img style="max-width:200px;border-radius:6px;margin-top:6px;" src="/uploads/${esc(data.photo_privacy.stored_filename)}" alt="Redacted scene"/></div>` : ""}
  `;
  renderFirstAid(data.first_aid);
  refreshHeaderStats();
}

document.getElementById("bystander-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const photoInput = document.getElementById("photo_file");
  const cl = getChecklistFromForm();
  const fd = new FormData();
  fd.append("channel", document.getElementById("channel").value);
  fd.append("consent_accepted", document.getElementById("consent_accepted").checked);
  fd.append("anonymous_helper", document.getElementById("anonymous_helper").checked);
  fd.append("reporter_token", document.getElementById("reporter_token").value);
  fd.append("lat", document.getElementById("lat").value);
  fd.append("lon", document.getElementById("lon").value);
  fd.append("landmark_text", document.getElementById("landmark_text").value);
  fd.append("unconscious_or_breathing_issue", cl.unconscious_or_breathing_issue);
  fd.append("heavy_bleeding", cl.heavy_bleeding);
  fd.append("trapped_in_vehicle", cl.trapped_in_vehicle);
  fd.append("fire_or_fuel_leak", cl.fire_or_fuel_leak);
  fd.append("multiple_victims", cl.multiple_victims);
  fd.append("head_or_spine_injury", cl.head_or_spine_injury);
  fd.append("suspected_fracture", cl.suspected_fracture);
  fd.append("chest_or_abdominal_trauma", cl.chest_or_abdominal_trauma);
  fd.append("high_speed_or_ejected", cl.high_speed_or_ejected);
  fd.append("vulnerable_victim", cl.vulnerable_victim);
  fd.append("victim_count", cl.victim_count);
  fd.append("voice_or_text_note", document.getElementById("voice_or_text_note").value);
  fd.append("language", document.getElementById("language").value);
  fd.append("skip_rate_limit", document.getElementById("skip_rate_limit").checked);
  if (photoInput.files.length > 0) fd.append("photo", photoInput.files[0]);

  const res = await fetch("/api/v1/reports/with-photo", { method: "POST", body: fd });
  const data = await res.json();
  if (!res.ok) {
    const box = document.getElementById("report-result");
    box.classList.remove("hidden");
    box.classList.add("warn");
    box.textContent = data.detail || "Could not send report";
    return;
  }
  selectedIncidentId = data.incident_id;
  lastFocusMode = data.incident_id;
  renderReportOutcome(data);
  showToast(`Incident ${data.incident_id} coordinated.`);
});

// ---------------------------------------------------------------------------
// Offline Queue & SMS Backup Delivery
// ---------------------------------------------------------------------------
function updateQueueUI() {
  document.getElementById("offline-queue-info").textContent = `${offlineQueue.length} report(s) saved on this device`;
}
updateQueueUI();

function resetSmsSection() {
  document.getElementById("sms_code_box").value = "";
  document.getElementById("sms-human-preview").textContent = "";
  document.getElementById("sms-char-pill").textContent = "0 / 160 chars";
  document.getElementById("sms-char-bar").style.width = "0%";
  document.getElementById("btn-open-sms-app").classList.add("disabled-link");
  document.getElementById("sms-result").classList.add("hidden");
}

document.getElementById("btn-reset-sms").addEventListener("click", () => {
  resetSmsSection();
  showToast("SMS draft cleared.");
});

document.getElementById("btn-clear-queue").addEventListener("click", () => {
  offlineQueue = [];
  localStorage.setItem("fw_offline_queue", "[]");
  updateQueueUI();
  showToast("Offline queue cleared.");
});

function formatChecklistSummary(cl) {
  const flags = [];
  if (cl.unconscious_or_breathing_issue) flags.push("Unconscious/Breathing");
  if (cl.heavy_bleeding) flags.push("Heavy Bleeding");
  if (cl.head_or_spine_injury) flags.push("Head/Spine");
  if (cl.suspected_fracture) flags.push("Fracture");
  if (cl.chest_or_abdominal_trauma) flags.push("Chest/Abdominal");
  if (cl.trapped_in_vehicle) flags.push("Trapped");
  if (cl.fire_or_fuel_leak) flags.push("Fire/Fuel");
  if (cl.high_speed_or_ejected) flags.push("High-Speed/Ejected");
  if (cl.vulnerable_victim) flags.push("Child/Elderly/Pregnant");
  if (cl.multiple_victims) flags.push("Multiple Victims");
  return flags.length ? flags.join(", ") : "No major hazard flags";
}

function formatUtcTime(isoStr) {
  if (!isoStr) return "-";
  const d = new Date(isoStr);
  return `${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })} (${isoStr.slice(11, 19)} UTC)`;
}

async function loadSmsReceipts() {
  try {
    const res = await fetch("/api/v1/sms/receipts");
    if (!res.ok) return;
    const data = await res.json();
    document.getElementById("sms-receipt-count").textContent = data.receipts.length;
    const list = document.getElementById("sms-receipts-list");
    if (!data.receipts.length) {
      list.innerHTML = `<p class="subtext">No SMS fallback reports received yet.</p>`;
      return;
    }
    list.innerHTML = data.receipts.map((r) => `
      <div class="act-item">
        <div>
          <strong>${esc(r.incident_id)}</strong> (${esc(r.report_id)}) &mdash; <span class="pill pill-ok">Verified</span><br/>
          <span class="subtext"><strong>To:</strong> ${esc(r.destination)} &rarr; ${esc(r.matched_hospital)}</span><br/>
          <span class="subtext"><strong>When:</strong> ${esc(formatUtcTime(r.received_at_utc))} &bull; ${esc(r.landmark)}</span>
        </div>
        <button type="button" class="btn btn-secondary btn-sm" onclick="jumpToDispatcher('${esc(r.incident_id)}')">View</button>
      </div>
    `).join("");
  } catch (_) {}
}

window.jumpToDispatcher = function (incidentId) {
  selectedIncidentId = incidentId;
  lastFocusMode = incidentId;
  document.querySelector('.tab[data-tab="dispatcher"]').click();
};

window.jumpToMap = function (incidentId) {
  selectedIncidentId = incidentId;
  lastFocusMode = incidentId;
  document.querySelector('.tab[data-tab="coverage"]').click();
};

document.getElementById("btn-queue-offline").addEventListener("click", () => {
  offlineQueue.push({
    channel: document.getElementById("channel").value,
    consent_accepted: document.getElementById("consent_accepted").checked,
    anonymous_helper: document.getElementById("anonymous_helper").checked,
    reporter_token: document.getElementById("reporter_token").value,
    lat: parseFloat(document.getElementById("lat").value),
    lon: parseFloat(document.getElementById("lon").value),
    landmark_text: document.getElementById("landmark_text").value,
    checklist: getChecklistFromForm(),
    voice_or_text_note: document.getElementById("voice_or_text_note").value,
    language: document.getElementById("language").value,
    skip_rate_limit: document.getElementById("skip_rate_limit").checked,
  });
  localStorage.setItem("fw_offline_queue", JSON.stringify(offlineQueue));
  updateQueueUI();
  showToast("Saved to offline device queue.");
});

document.getElementById("btn-flush-queue").addEventListener("click", async () => {
  if (!offlineQueue.length) return;
  const item = offlineQueue.shift();
  localStorage.setItem("fw_offline_queue", JSON.stringify(offlineQueue));
  updateQueueUI();
  const res = await fetch("/api/v1/reports", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(item)
  });
  const data = await res.json();
  if (res.ok) renderReportOutcome(data);
});

document.getElementById("btn-encode-sms").addEventListener("click", async () => {
  const lat = parseFloat(document.getElementById("lat").value);
  const lon = parseFloat(document.getElementById("lon").value);
  const cl = getChecklistFromForm();
  const res = await fetch("/api/v1/sms/encode", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      lat: lat,
      lon: lon,
      checklist: cl,
      landmark_short: document.getElementById("landmark_text").value
    })
  });
  const data = await res.json();
  const box = document.getElementById("sms_code_box");
  const preview = document.getElementById("sms-human-preview");
  const smsLink = document.getElementById("btn-open-sms-app");
  if (res.ok && data.sms_text) {
    box.value = data.sms_text;
    document.getElementById("sms-char-pill").textContent = `${data.length} / 160 chars`;
    document.getElementById("sms-char-bar").style.width = `${Math.min(100, Math.round((data.length / 160) * 100))}%`;
    preview.textContent = `Includes: ${lat.toFixed(4)}, ${lon.toFixed(4)} | ${cl.victim_count} victim(s) | ${formatChecklistSummary(cl)} | CRC16 error-check`;
    smsLink.href = `sms:112?body=${encodeURIComponent(data.sms_text)}`;
    smsLink.classList.remove("disabled-link");
  } else {
    box.value = data.detail || "Encoding failed";
    preview.textContent = "";
    smsLink.classList.add("disabled-link");
  }
});

document.getElementById("btn-send-sms-sim").addEventListener("click", async () => {
  const smsText = document.getElementById("sms_code_box").value.trim();
  if (!smsText) {
    document.getElementById("btn-encode-sms").click();
    return;
  }
  const res = await fetch("/api/v1/sms/decode-ingest", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ sms_text: smsText })
  });
  const data = await res.json();
  const out = document.getElementById("sms-result");
  out.classList.remove("hidden", "warn");
  if (!res.ok) {
    out.classList.add("warn");
    out.textContent = data.detail || "SMS delivery/checksum verification failed";
    return;
  }
  selectedIncidentId = data.incident_id;
  lastFocusMode = data.incident_id;
  const rc = data.delivery_receipt;
  out.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
      <strong>SMS Delivery Receipt</strong>
      <span class="pill pill-ok">Delivered &amp; CRC16 Verified</span>
    </div>
    <div class="mt-xs" style="font-size:12.5px;">
      <div><strong>Reached Who:</strong> ${esc(rc.destination)}</div>
      <div><strong>Assigned Hospital:</strong> ${esc(rc.matched_hospital)}</div>
      <div><strong>Reached When:</strong> ${esc(formatUtcTime(rc.received_at_utc))}</div>
      <div><strong>Incident ID:</strong> <code>${esc(rc.incident_id)}</code> (${rc.duplicate_correlated ? "linked to existing crash" : "new incident created"}) &bull; ${data.decoded_sms.length}/160 chars</div>
    </div>
    <div class="btn-row mt-sm">
      <button type="button" class="btn btn-secondary btn-sm" onclick="jumpToDispatcher('${esc(rc.incident_id)}')">Verify in Dispatcher View &rarr;</button>
      <button type="button" class="btn btn-secondary btn-sm" onclick="jumpToMap('${esc(rc.incident_id)}')">Locate on Map</button>
    </div>
  `;
  loadSmsReceipts();
  refreshHeaderStats();
});

// ---------------------------------------------------------------------------
// Dispatcher View
// ---------------------------------------------------------------------------
async function loadIncidents() {
  const res = await fetch("/api/v1/incidents");
  const data = await res.json();
  const listEl = document.getElementById("incident-list");
  refreshHeaderStats();
  if (!data.incidents.length) {
    listEl.innerHTML = `<p class="subtext">No incidents yet. Report a crash in Tab 1.</p>`;
    document.getElementById("detail-title").textContent = "No Incidents";
    document.getElementById("detail-sub").textContent = "";
    document.getElementById("detail-badges").innerHTML = "";
    document.getElementById("incident-detail-body").innerHTML = `<p class="subtext">System is clean. Submit a crash report in Tab 1 or use System Reset to restore demo samples.</p>`;
    return;
  }
  if (!selectedIncidentId || !data.incidents.find((i) => i.incident_id === selectedIncidentId)) {
    selectedIncidentId = data.incidents[0].incident_id;
  }

  listEl.innerHTML = data.incidents.map((inc) => `
    <div class="inc-card sev-${esc(inc.severity)} ${inc.incident_id === selectedIncidentId ? "selected" : ""}" data-id="${esc(inc.incident_id)}">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong>${esc(inc.incident_id)}</strong>
        ${sevPill(inc.severity)}
      </div>
      <div class="subtext" style="margin:3px 0 7px;">${esc(inc.landmark_text || inc.nearest_node_id)}</div>
      <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:6px;font-size:11.5px;">
        <span class="pill pill-poc">${esc(FRIENDLY_STATE[inc.state] || inc.state)}</span>
        <span class="subtext" style="margin:0;">${inc.witness_reports.length} witness(es)</span>
      </div>
    </div>
  `).join("");

  listEl.querySelectorAll(".inc-card").forEach((el) => {
    el.addEventListener("click", () => {
      selectedIncidentId = el.dataset.id;
      lastFocusMode = el.dataset.id;
      loadIncidents();
    });
  });

  const current = data.incidents.find((i) => i.incident_id === selectedIncidentId) || data.incidents[0];
  renderIncidentDetail(current);
}

function humanEventText(ev) {
  if (ev.action === "REPORT_RECEIVED") return "First bystander report received";
  if (ev.action === "VALIDATED_UNIQUE_INCIDENT") return "Checked duplicates & assigned unique ID";
  if (ev.action === "TRIAGE_COMPLETED") return `Triage set severity to ${ev.details.final_severity}`;
  if (ev.action === "DISPATCH_READY") return `Matched hospital ${ev.details.recommended_hospital || "-"}`;
  if (ev.action === "FLAGGED_FOR_HUMAN_REVIEW") return "Low confidence — flagged for human callback";
  if (ev.action === "DUPLICATE_CORRELATED") return `Merged witness report #${ev.details.witness_count} (${ev.details.distance_to_primary_m} m away)`;
  if (ev.action === "HOSPITAL_DECLINED") return `Hospital ${ev.details.hospital_id} declined (${ev.details.reason})`;
  if (ev.action === "REROUTED_TO_NEXT_CAPABLE_HOSPITAL") return `Automatically rerouted to ${ev.details.new_hospital_name}`;
  if (ev.action === "HOSPITAL_ACCEPTED") return `Hospital ${ev.details.hospital_id} confirmed trauma bay`;
  if (ev.action === "DISPATCHER_OVERRIDE") return `Dispatcher override: ${ev.details.reason}`;
  if (ev.action === "STATE_TRANSITION") return `Moved to ${FRIENDLY_STATE[ev.to_state] || ev.to_state}`;
  return ev.action;
}

function renderIncidentDetail(inc) {
  document.getElementById("detail-title").textContent = `${inc.incident_id} — ${inc.landmark_text || inc.nearest_node_id}`;
  document.getElementById("detail-sub").textContent = `${inc.victim_count} victim(s) | ${inc.witness_reports.length} linked witness report(s) | Confidence ${(inc.triage_confidence * 100).toFixed(0)}%`;
  document.getElementById("detail-badges").innerHTML = `${sevPill(inc.severity)} <span class="pill pill-poc">${esc(FRIENDLY_STATE[inc.state] || inc.state)}</span>`;

  const idx = STATE_ORDER.indexOf(inc.state);
  const stripHtml = STATE_ORDER.map((st, i) => {
    let cls = "step-node";
    if (st === inc.state) cls += " current";
    else if (idx >= 0 && i < idx) cls += " done";
    return `<span class="${cls}">${FRIENDLY_STATE[st]}</span>`;
  }).join("") + (idx === -1 ? `<span class="step-node exc">${esc(FRIENDLY_STATE[inc.state] || inc.state)}</span>` : "");

  const hospRows = inc.ranked_hospitals.slice(0, 5).map((h) => {
    const isSel = h.hospital_id === inc.assigned_hospital_id;
    const capChips = (h.matched_capabilities || []).map((c) => `<span class="cap-chip">${esc(c)}</span>`).join("");
    return `
      <tr class="${isSel ? "hosp-selected" : ""}">
        <td><strong>${esc(h.name)}</strong><br/><span class="subtext">${esc(h.trauma_level)} &bull; ${esc(h.address || h.city || "")}</span></td>
        <td>${capChips || `<span class="cap-chip">basic</span>`}${h.missing_capabilities && h.missing_capabilities.length ? `<br/><span class="subtext">Lacks: ${esc(h.missing_capabilities.join(", "))}</span>` : ""}</td>
        <td><strong>${h.travel_minutes_estimated} min</strong> (${h.distance_km} km)<br/><span class="subtext">Sim ICU beds: ${h.icu_beds_available_simulated}</span></td>
        <td>
          ${isSel ? `<span class="pill pill-ok">Selected</span> ` : ""}
          <button class="btn btn-sm btn-success" onclick="hospitalAction('${inc.incident_id}','${h.hospital_id}',true)">Accept</button>
          <button class="btn btn-sm btn-danger" onclick="hospitalAction('${inc.incident_id}','${h.hospital_id}',false)">Decline</button>
        </td>
      </tr>
    `;
  }).join("");

  const timelineHtml = inc.event_logs.map((ev) => `
    <div class="act-item">
      <div><strong>${esc(humanEventText(ev))}</strong><br/><span class="subtext">${esc(ev.actor)}</span></div>
      <span class="subtext">${esc(ev.timestamp_utc.slice(11, 19))} UTC</span>
    </div>
  `).join("");

  document.getElementById("incident-detail-body").innerHTML = `
    <div class="step-track">${stripHtml}</div>

    <div class="reassure-banner" style="justify-content:space-between;align-items:center;">
      <div><strong>Triage Decision:</strong> ${esc(inc.triage_rationale)}</div>
      <button type="button" class="btn btn-secondary btn-sm" onclick="jumpToMap('${esc(inc.incident_id)}')">Locate on Map &rarr;</button>
    </div>

    <h3>Best Trauma-Capable Hospitals (Accept or Decline to Test Auto-Reroute)</h3>
    <div class="table-wrap">
      <table class="tbl">
        <thead><tr><th>Hospital</th><th>Matched Care</th><th>Drive Time</th><th>Action</th></tr></thead>
        <tbody>${hospRows}</tbody>
      </table>
    </div>

    <h3>Timeline of What Happened</h3>
    <div class="activity-feed">${timelineHtml}</div>

    <details class="details-box mt-md">
      <summary>Dispatcher Human Override (Optional)</summary>
      <form onsubmit="submitOverride(event, '${inc.incident_id}')" class="row-3 mt-sm">
        <label>Dispatcher Name <input type="text" id="ov_actor" value="Dispatcher-01" required /></label>
        <label>Change Severity
          <select id="ov_sev">
            <option value="">(Keep ${esc(inc.severity)})</option>
            <option value="CRITICAL">CRITICAL</option>
            <option value="SEVERE">SEVERE</option>
            <option value="MODERATE">MODERATE</option>
            <option value="LOW">LOW</option>
          </select>
        </label>
        <label>Reason (logged) <input type="text" id="ov_reason" placeholder="Confirmed on 112 callback" required /></label>
        <div><button type="submit" class="btn btn-primary btn-sm">Apply Override</button></div>
      </form>
    </details>

    <details class="details-box mt-sm">
      <summary>Technical Details: ERSS Open Incident JSON (Simulated Handoff)</summary>
      <pre class="json-box mt-sm">${esc(JSON.stringify(inc.erss_payload, null, 2))}</pre>
    </details>
  `;
}

window.hospitalAction = async function (incidentId, hospitalId, accepted) {
  const res = await fetch(`/api/v1/incidents/${incidentId}/hospital-action`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      hospital_id: hospitalId,
      accepted: accepted,
      reason: accepted ? "Trauma bay confirmed" : "Trauma ICU bay occupied"
    })
  });
  if (res.ok) {
    loadIncidents();
    showToast(accepted ? "Hospital confirmed trauma bay." : "Hospital declined — rerouted to next capable hospital.");
  }
};

window.submitOverride = async function (e, incidentId) {
  e.preventDefault();
  const sev = document.getElementById("ov_sev").value || null;
  const res = await fetch(`/api/v1/incidents/${incidentId}/override`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      actor: document.getElementById("ov_actor").value,
      new_severity: sev,
      reason: document.getElementById("ov_reason").value
    })
  });
  if (res.ok) {
    loadIncidents();
    showToast("Dispatcher override logged.");
  }
};

document.getElementById("btn-refresh-incidents").addEventListener("click", loadIncidents);

// ---------------------------------------------------------------------------
// Live Ambulance Tracker (with Live Ticking Countdown)
// ---------------------------------------------------------------------------
function formatCountdown(deadlineIso) {
  const sec = Math.max(0, Math.floor((new Date(deadlineIso).getTime() - Date.now()) / 1000));
  const m = String(Math.floor(sec / 60)).padStart(2, "0");
  const s = String(sec % 60).padStart(2, "0");
  return { text: `${m}:${s}`, sec };
}

async function loadTracker() {
  if (activeTickerTimer) clearInterval(activeTickerTimer);
  const res = await fetch("/api/v1/incidents");
  const data = await res.json();
  const body = document.getElementById("tracker-body");
  if (!data.incidents.length) {
    body.innerHTML = `<p class="subtext">No incidents recorded yet.</p>`;
    return;
  }
  body.innerHTML = data.incidents.map((inc) => {
    const idx = STATE_ORDER.indexOf(inc.state);
    const nextState = idx >= 0 && idx < STATE_ORDER.length - 1 ? STATE_ORDER[idx + 1] : null;
    const pct = idx >= 0 ? Math.round(((idx + 1) / STATE_ORDER.length) * 100) : 25;
    const hosp = inc.ranked_hospitals.find((h) => h.hospital_id === inc.assigned_hospital_id) || inc.ranked_hospitals[0];
    const cd = formatCountdown(inc.golden_hour_deadline);
    return `
      <div class="tracker-card">
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
          <div>
            <strong>${esc(inc.incident_id)}</strong> &mdash; ${esc(inc.landmark_text || inc.nearest_node_id)}
            ${sevPill(inc.severity)}
          </div>
          <div>
            <span class="pill ${cd.sec > 1200 ? "pill-ok" : "pill-crit"}">
              Golden Hour Left: <span class="gh-tick" data-deadline="${esc(inc.golden_hour_deadline)}">${cd.text}</span>
            </span>
          </div>
        </div>
        <div class="route-visual">
          <div class="route-stop"><strong>Ambulance</strong><br/><span class="subtext">${esc(inc.assigned_ambulance_id)} (ETA ~${inc.eta_minutes} min)</span></div>
          <div class="route-arrow">&rarr;</div>
          <div class="route-stop"><strong>Crash Scene</strong><br/><span class="subtext">${esc(FRIENDLY_STATE[inc.state] || inc.state)}</span></div>
          <div class="route-arrow">&rarr;</div>
          <div class="route-stop"><strong>Matched Hospital</strong><br/><span class="subtext">${hosp ? `${esc(hosp.name)} (${hosp.trauma_level})` : "Pending"}</span></div>
        </div>
        <div class="progress-track"><div class="progress-fill" style="width:${pct}%"></div></div>
        <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
          <div style="display:flex;gap:12px;align-items:center;flex-wrap:wrap;">
            <span class="subtext">Workflow progress: <strong>${pct}%</strong></span>
            <button type="button" class="btn btn-secondary btn-sm" onclick="jumpToMap('${esc(inc.incident_id)}')">Locate on Map</button>
            <a class="gmap-link" href="https://www.google.com/maps?q=${inc.lat},${inc.lon}" target="_blank" rel="noopener">Open Scene in Google Maps</a>
          </div>
          ${nextState ? `<button class="btn btn-sm btn-primary" onclick="advanceIncident('${inc.incident_id}','${nextState}')">Simulate Next Step: ${FRIENDLY_STATE[nextState]}</button>` : (inc.state === "CLOSED" ? `<span class="pill pill-ok">Case Completed</span>` : `<span class="pill pill-mod">${esc(FRIENDLY_STATE[inc.state] || inc.state)}</span>`)}
        </div>
      </div>
    `;
  }).join("");

  activeTickerTimer = setInterval(() => {
    document.querySelectorAll(".gh-tick").forEach((el) => {
      const cd = formatCountdown(el.dataset.deadline);
      el.textContent = cd.text;
    });
  }, 1000);
}

window.advanceIncident = async function (incidentId, targetState) {
  await fetch(`/api/v1/incidents/${incidentId}/advance`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ target_state: targetState, actor: "Simulated Ambulance Tracker" })
  });
  loadTracker();
  refreshHeaderStats();
  showToast(`Incident ${incidentId} moved to ${FRIENDLY_STATE[targetState] || targetState}`);
};

document.getElementById("btn-refresh-tracker").addEventListener("click", loadTracker);

// ---------------------------------------------------------------------------
// Golden-Hour Coverage & Dynamic Incident-Focused Map
// ---------------------------------------------------------------------------
document.getElementById("btn-toggle-map-mode").addEventListener("click", () => {
  useSvgFallback = !useSvgFallback;
  document.getElementById("leaflet-map-wrap").classList.toggle("hidden", useSvgFallback);
  document.getElementById("svg-map-wrap").classList.toggle("hidden", !useSvgFallback);
  document.getElementById("btn-toggle-map-mode").textContent = useSvgFallback ? "Switch to Live Map" : "Switch to Schematic View";
  if (!useSvgFallback && leafletMap) setTimeout(() => leafletMap.invalidateSize(), 150);
});

document.getElementById("map-focus-select").addEventListener("change", (e) => {
  lastFocusMode = e.target.value;
  if (lastFocusMode !== "corridor") selectedIncidentId = lastFocusMode;
  loadCoverage();
});

document.getElementById("btn-reset-coverage").addEventListener("click", () => {
  document.getElementById("toggle-preposition").checked = false;
  useSvgFallback = false;
  lastFocusMode = "auto";
  document.getElementById("leaflet-map-wrap").classList.remove("hidden");
  document.getElementById("svg-map-wrap").classList.add("hidden");
  document.getElementById("btn-toggle-map-mode").textContent = "Switch to Schematic View";
  loadCoverage();
  showToast("Map view reset.");
});

async function loadCoverage() {
  const applyRec = document.getElementById("toggle-preposition").checked;
  const [baseRes, ambRes] = await Promise.all([
    fetch("/api/v1/coverage?recommend_k=2"),
    fetch("/api/v1/ambulances")
  ]);
  const baseData = await baseRes.json();
  const ambData = await ambRes.json();
  const incidents = ambData.incidents || [];

  const sel = document.getElementById("map-focus-select");
  const prevVal = lastFocusMode;
  sel.innerHTML = "";
  incidents.forEach((inc) => {
    const opt = document.createElement("option");
    opt.value = inc.incident_id;
    opt.textContent = `Crash Focus: ${inc.incident_id} — ${(inc.landmark_text || inc.nearest_node_id).slice(0, 32)}`;
    sel.appendChild(opt);
  });
  const corOpt = document.createElement("option");
  corOpt.value = "corridor";
  corOpt.textContent = "NH-48 Corridor Planning (68 Segments)";
  sel.appendChild(corOpt);

  if (applyRec) {
    lastFocusMode = "corridor";
  } else if (lastFocusMode === "auto") {
    if (selectedIncidentId && incidents.find((i) => i.incident_id === selectedIncidentId)) {
      lastFocusMode = selectedIncidentId;
    } else if (incidents.length) {
      lastFocusMode = incidents[0].incident_id;
    } else {
      lastFocusMode = "corridor";
    }
  } else if (lastFocusMode !== "corridor" && !incidents.find((i) => i.incident_id === lastFocusMode)) {
    lastFocusMode = incidents.length ? incidents[0].incident_id : "corridor";
  } else if (prevVal === "corridor" && !applyRec) {
    lastFocusMode = "corridor";
  }
  sel.value = lastFocusMode;

  const focusedInc = lastFocusMode !== "corridor"
    ? incidents.find((i) => i.incident_id === lastFocusMode) || null
    : null;

  if (applyRec) {
    const recIds = baseData.recommended_prepositioning.map((r) => r.node_id).join(",");
    const optRes = await fetch(`/api/v1/coverage?recommend_k=2&extra_nodes=${encodeURIComponent(recIds)}`);
    renderCoverage(await optRes.json(), ambData, true, focusedInc);
  } else {
    renderCoverage(baseData, ambData, false, focusedInc);
  }
}

function ensureLeafletMap() {
  if (typeof L === "undefined") {
    useSvgFallback = true;
    document.getElementById("leaflet-map-wrap").classList.add("hidden");
    document.getElementById("svg-map-wrap").classList.remove("hidden");
    return false;
  }
  if (!leafletMap) {
    leafletMap = L.map("leaflet-map").setView([12.78, 79.05], 8);
    const googleStreets = L.tileLayer("https://{s}.google.com/vt/lyrs=m&x={x}&y={y}&z={z}", {
      maxZoom: 19, subdomains: ["mt0", "mt1", "mt2", "mt3"], attribution: "Google Maps"
    });
    const googleHybrid = L.tileLayer("https://{s}.google.com/vt/lyrs=y&x={x}&y={y}&z={z}", {
      maxZoom: 19, subdomains: ["mt0", "mt1", "mt2", "mt3"], attribution: "Google Satellite"
    });
    const osmLayer = L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19, attribution: "&copy; OpenStreetMap"
    });
    googleStreets.addTo(leafletMap);
    L.control.layers({ "Google Maps": googleStreets, "Google Satellite": googleHybrid, "OpenStreetMap": osmLayer }).addTo(leafletMap);
    leafletLayerGroup = L.layerGroup().addTo(leafletMap);
  }
  return true;
}

function renderLeafletMap(data, ambData, applied, focusedInc) {
  if (!ensureLeafletMap()) return;
  leafletLayerGroup.clearLayers();
  const boundsPts = [];

  if (focusedInc) {
    const cLat = focusedInc.lat;
    const cLon = focusedInc.lon;
    boundsPts.push([cLat, cLon]);

    L.circle([cLat, cLon], {
      radius: 15000, color: "#0d9488", fillColor: "#0d9488", fillOpacity: 0.06, weight: 1.5, dashArray: "5,5"
    }).addTo(leafletLayerGroup);

    const crashIcon = L.divIcon({
      className: "",
      html: `<div style="background:#dc2626;color:#fff;font-size:11px;font-weight:700;padding:3px 7px;border-radius:6px;border:2px solid #fff;box-shadow:0 2px 8px rgba(0,0,0,.45);">CRASH</div>`,
      iconSize: [52, 22], iconAnchor: [26, 11]
    });
    L.marker([cLat, cLon], { icon: crashIcon }).bindPopup(
      `<strong>${esc(focusedInc.incident_id)} (${esc(focusedInc.severity)})</strong><br/>${esc(focusedInc.landmark_text)}<br/>Victims: ${focusedInc.victim_count} | Status: ${esc(FRIENDLY_STATE[focusedInc.state] || focusedInc.state)}<br/><a href="https://www.google.com/maps?q=${cLat},${cLon}" target="_blank" rel="noopener">Open Crash in Google Maps</a>`
    ).addTo(leafletLayerGroup).openPopup();

    const hospitals = (focusedInc.ranked_hospitals || []).filter((h) => h.lat != null && h.lon != null).slice(0, 5);
    hospitals.forEach((h, idx) => {
      boundsPts.push([h.lat, h.lon]);
      const isSelected = h.hospital_id === focusedInc.assigned_hospital_id;
      const isTrauma = h.trauma_level === "Level I" || h.trauma_level === "Level II";
      const bg = isSelected ? "#0d9488" : (isTrauma ? "#2563eb" : "#64748b");
      const icon = L.divIcon({
        className: "",
        html: `<div style="background:${bg};color:#fff;font-size:10px;font-weight:700;padding:2px 6px;border-radius:5px;border:2px solid #fff;box-shadow:0 1px 5px rgba(0,0,0,.4);">${isSelected ? "H*" : `H${idx + 1}`}</div>`,
        iconSize: [26, 20], iconAnchor: [13, 10]
      });
      L.marker([h.lat, h.lon], { icon }).bindPopup(
        `<strong>${esc(h.name)}</strong> (${esc(h.trauma_level)})<br/>${esc(h.address || h.city || "")}<br/>Drive: <strong>${h.travel_minutes_estimated} min</strong> (${h.distance_km} km)<br/>Matched: ${esc((h.matched_capabilities || []).join(", "))}<br/><a href="https://www.google.com/maps/dir/${cLat},${cLon}/${h.lat},${h.lon}" target="_blank" rel="noopener">Directions from Crash in Google Maps</a>`
      ).addTo(leafletLayerGroup);

      if (isSelected) {
        L.polyline([[cLat, cLon], [h.lat, h.lon]], {
          color: "#0d9488", weight: 4, opacity: 0.85, dashArray: "8,6"
        }).addTo(leafletLayerGroup);
      }
    });

    const matchedAmb = (ambData.ambulances || []).find((a) => a.incident_id === focusedInc.incident_id);
    if (matchedAmb) {
      boundsPts.push([matchedAmb.lat, matchedAmb.lon]);
      const ambIcon = L.divIcon({
        className: "",
        html: `<div style="background:#d97706;color:#fff;font-size:10px;font-weight:700;padding:2px 7px;border-radius:999px;border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,.45);">AMB</div>`,
        iconSize: [38, 20], iconAnchor: [19, 10]
      });
      L.marker([matchedAmb.lat, matchedAmb.lon], { icon: ambIcon }).bindPopup(
        `<strong>${esc(matchedAmb.ambulance_id)}</strong><br/>Status: <strong>${esc(FRIENDLY_STATE[matchedAmb.status] || matchedAmb.status)}</strong><br/>ETA: ~${matchedAmb.eta_minutes || "-"} min<br/><a href="${esc(matchedAmb.google_maps_route_url)}" target="_blank" rel="noopener">Track Route in Google Maps</a>`
      ).addTo(leafletLayerGroup);

      L.polyline([[matchedAmb.lat, matchedAmb.lon], [cLat, cLon]], {
        color: "#d97706", weight: 4, opacity: 0.9
      }).addTo(leafletLayerGroup);
    }
  } else {
    const nodeMap = {};
    data.nodes.forEach((n) => {
      nodeMap[n.id] = n;
      boundsPts.push([n.lat, n.lon]);
    });

    data.edges.forEach((e) => {
      const u = nodeMap[e.from];
      const v = nodeMap[e.to];
      L.polyline([[u.lat, u.lon], [v.lat, v.lon]], {
        color: e.road_type === "highway" ? "#334155" : "#64748b",
        weight: e.road_type === "highway" ? 5 : 3,
        opacity: 0.8
      }).addTo(leafletLayerGroup);
    });

    data.points.forEach((p) => {
      L.circleMarker([p.lat, p.lon], {
        radius: 5, fillColor: p.within_golden_hour ? "#059669" : "#dc2626", color: "#ffffff", weight: 1, fillOpacity: 0.9
      }).bindPopup(
        `<strong>${esc(p.label)}</strong><br/>Total time: <strong>${p.total_golden_hour_min} min</strong><br/>Nearest Trauma Center: ${esc(p.nearest_capable_hospital)}`
      ).addTo(leafletLayerGroup);
    });

    data.hospitals.forEach((h) => {
      const n = nodeMap[h.node_id];
      const isTrauma = h.trauma_level === "Level I" || h.trauma_level === "Level II";
      const icon = L.divIcon({
        className: "",
        html: `<div style="background:${isTrauma ? "#2563eb" : "#64748b"};color:#fff;font-size:10px;font-weight:700;padding:2px 5px;border-radius:4px;border:1.5px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.35);">H</div>`,
        iconSize: [20, 20], iconAnchor: [10, 10]
      });
      L.marker([n.lat, n.lon], { icon }).bindPopup(
        `<strong>${esc(h.name)}</strong> (${esc(h.trauma_level)})<br/>Capabilities: ${esc(h.capabilities.join(", "))}<br/><a href="https://www.google.com/maps?q=${n.lat},${n.lon}" target="_blank" rel="noopener">Open in Google Maps</a>`
      ).addTo(leafletLayerGroup);
    });

    if (applied) {
      data.recommended_prepositioning.forEach((r, idx) => {
        const n = nodeMap[r.node_id];
        const icon = L.divIcon({
          className: "",
          html: `<div style="background:#0d9488;color:#fff;font-size:10px;font-weight:700;padding:2px 6px;border-radius:999px;border:2px solid #fff;box-shadow:0 1px 4px rgba(0,0,0,.4);">+A${idx + 1}</div>`,
          iconSize: [28, 20], iconAnchor: [14, 10]
        });
        L.marker([n.lat, n.lon], { icon }).bindPopup(
          `<strong>Recommended Post #${idx + 1}: ${esc(r.node_name)}</strong><br/>Coverage rises to ${r.cumulative_covered_pct}%`
        ).addTo(leafletLayerGroup);
      });
    }

    (ambData.ambulances || []).forEach((a) => {
      const busy = a.status !== "STANDBY_AT_BASE";
      const icon = L.divIcon({
        className: "",
        html: `<div style="background:${busy ? "#d97706" : "#0b1f35"};color:#fff;font-size:10px;font-weight:700;padding:2px 6px;border-radius:999px;border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,.45);">AMB</div>`,
        iconSize: [34, 20], iconAnchor: [17, 10]
      });
      L.marker([a.lat, a.lon], { icon }).bindPopup(
        `<strong>${esc(a.ambulance_id)}</strong><br/>Status: <strong>${esc(FRIENDLY_STATE[a.status] || a.status)}</strong><br/>${esc(a.target_description)}<br/><a href="${esc(a.google_maps_route_url)}" target="_blank" rel="noopener">Track Route in Google Maps</a>`
      ).addTo(leafletLayerGroup);
    });
  }

  setTimeout(() => {
    leafletMap.invalidateSize();
    if (boundsPts.length) leafletMap.fitBounds(boundsPts, { padding: [35, 35], maxZoom: 13 });
  }, 150);
}

window.focusAmbulanceOnMap = function (lat, lon) {
  if (leafletMap && !useSvgFallback) leafletMap.setView([lat, lon], 13);
};

function renderCoverage(data, ambData, applied, focusedInc) {
  if (focusedInc) {
    const topHosp = (focusedInc.ranked_hospitals || [])[0];
    document.getElementById("coverage-summary").innerHTML = `
      <div class="kpi-card teal"><div class="kpi-val">${esc(focusedInc.incident_id)}</div><div class="kpi-lbl">${esc(focusedInc.landmark_text || focusedInc.nearest_node_id)}</div></div>
      <div class="kpi-card green"><div class="kpi-val">${topHosp ? `${topHosp.travel_minutes_estimated} min` : "-"}</div><div class="kpi-lbl">Drive to ${topHosp ? esc(topHosp.name) : "Hospital"} (${topHosp ? `${topHosp.distance_km} km` : "-"})</div></div>
      <div class="kpi-card"><div class="kpi-val">${esc(focusedInc.assigned_ambulance_id || "-")}</div><div class="kpi-lbl">Assigned Ambulance (ETA ~${focusedInc.eta_minutes} min)</div></div>
      <div class="kpi-card amber"><div class="kpi-val">${focusedInc.golden_hour_remaining_minutes} min</div><div class="kpi-lbl">Golden-Hour Window Remaining</div></div>
    `;
  } else {
    document.getElementById("coverage-summary").innerHTML = `
      <div class="kpi-card teal"><div class="kpi-val">${data.active_covered_pct}%</div><div class="kpi-lbl">Corridor Covered &le; 60 min (${applied ? "With 2 New Posts" : "Current Baseline"})</div></div>
      <div class="kpi-card green"><div class="kpi-val">${data.baseline_covered_pct}% &rarr; ${data.optimized_covered_pct}%</div><div class="kpi-lbl">Coverage Gain from Pre-Positioning</div></div>
      <div class="kpi-card"><div class="kpi-val">${data.baseline_avg_total_min} &rarr; ${data.optimized_avg_total_min} min</div><div class="kpi-lbl">Average Time to Trauma Hospital</div></div>
      <div class="kpi-card amber"><div class="kpi-val">${data.baseline_max_total_min} min</div><div class="kpi-lbl">Longest Rural Spur Delay</div></div>
    `;
  }

  renderLeafletMap(data, ambData, applied, focusedInc);

  const nodeMap = {};
  data.nodes.forEach((n) => (nodeMap[n.id] = n));

  let svg = "";
  data.edges.forEach((e) => {
    const u = nodeMap[e.from];
    const v = nodeMap[e.to];
    svg += `<line x1="${u.x}" y1="${u.y}" x2="${v.x}" y2="${v.y}" stroke="${e.road_type === "highway" ? "#475569" : "#94a3b8"}" stroke-width="${e.road_type === "highway" ? 5 : 3}" stroke-linecap="round"/>`;
  });
  data.points.forEach((p) => {
    svg += `<circle cx="${p.x}" cy="${p.y}" r="5.5" fill="${p.within_golden_hour ? "#059669" : "#dc2626"}" stroke="#fff" stroke-width="1.2">
      <title>${esc(p.label)}: ${p.total_golden_hour_min} min total</title>
    </circle>`;
  });
  data.nodes.forEach((n) => {
    svg += `<text x="${n.x}" y="${n.y - 11}" font-size="10" font-weight="600" fill="#0b1f35" text-anchor="middle">${esc(n.name)}</text>`;
  });
  data.hospitals.forEach((h) => {
    const n = nodeMap[h.node_id];
    const isTrauma = h.trauma_level === "Level I" || h.trauma_level === "Level II";
    svg += `<rect x="${n.x - 6}" y="${n.y + 8}" width="12" height="12" rx="2" fill="${isTrauma ? "#2563eb" : "#64748b"}" stroke="#fff" stroke-width="1.2">
      <title>${esc(h.name)} (${esc(h.trauma_level)})</title>
    </rect>`;
  });
  data.active_ambulance_nodes.forEach((nid) => {
    const n = nodeMap[nid];
    svg += `<circle cx="${n.x}" cy="${n.y}" r="9" fill="none" stroke="#d97706" stroke-width="2.5">
      <title>Ambulance Station: ${esc(n.name)}</title>
    </circle>`;
  });
  document.getElementById("corridor-svg").innerHTML = svg;

  const fleetEl = document.getElementById("ambulance-fleet-list");
  const visibleAmbs = focusedInc
    ? (ambData.ambulances || []).filter((a) => a.incident_id === focusedInc.incident_id)
    : (ambData.ambulances || []);

  fleetEl.innerHTML = visibleAmbs.map((a) => {
    const busy = a.status !== "STANDBY_AT_BASE";
    const statusLabel = a.status === "STANDBY_AT_BASE"
      ? "Standby at Base"
      : (FRIENDLY_STATE[a.status] || (a.status.startsWith("ASSIGNED (") ? "Assigned & Standby" : a.status));
    return `
      <div class="act-item" style="flex-direction:column;align-items:flex-start;gap:4px;">
        <div style="display:flex;justify-content:space-between;width:100%;align-items:center;gap:6px;flex-wrap:wrap;">
          <strong>${esc(a.ambulance_id)}</strong>
          <span class="pill ${busy ? "pill-mod" : "pill-ok"}">${esc(statusLabel)}</span>
        </div>
        <span class="subtext">${esc(a.target_description)}</span>
        <div style="display:flex;gap:10px;flex-wrap:wrap;margin-top:2px;">
          <button type="button" class="btn btn-secondary btn-sm" onclick="focusAmbulanceOnMap(${a.lat},${a.lon})">Locate on Map</button>
          <a class="gmap-link" style="align-self:center;" href="${esc(a.google_maps_route_url)}" target="_blank" rel="noopener">Open Route in Google Maps &rarr;</a>
        </div>
      </div>
    `;
  }).join("") || `<p class="subtext">No ambulance assigned yet.</p>`;

  const sideEl = document.getElementById("coverage-sidebar");
  if (focusedInc) {
    const hosps = (focusedInc.ranked_hospitals || []).slice(0, 4);
    sideEl.innerHTML = `
      <h3>Closest Trauma Hospitals to Crash</h3>
      ${hosps.map((h) => {
        const isSel = h.hospital_id === focusedInc.assigned_hospital_id;
        return `
          <div class="rec-card" style="${isSel ? "" : "background:#f8fafc;border-color:#dce3ec;"}">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
              <strong>${esc(h.name)}</strong>
              ${isSel ? `<span class="pill pill-ok">Selected</span>` : `<span class="pill pill-poc">${esc(h.trauma_level)}</span>`}
            </div>
            <div class="subtext">${esc(h.address || h.city || "")}</div>
            <div style="margin-top:3px;"><strong>${h.travel_minutes_estimated} min</strong> (${h.distance_km} km) &bull; <a class="gmap-link" href="https://www.google.com/maps/dir/${focusedInc.lat},${focusedInc.lon}/${h.lat},${h.lon}" target="_blank" rel="noopener">Google Maps Directions</a></div>
          </div>
        `;
      }).join("")}
    `;
  } else {
    const gaps = data.points.filter((p) => !p.within_golden_hour);
    sideEl.innerHTML = `
      <h3>Recommended New Ambulance Sites</h3>
      ${data.recommended_prepositioning.map((r, i) => `
        <div class="rec-card">
          <strong>#${i + 1}: ${esc(r.node_name)}</strong> (${esc(r.road)})<br/>
          Raises coverage to <strong>${r.cumulative_covered_pct}%</strong> (avg ${r.cumulative_avg_total_min} min)
        </div>
      `).join("")}
      <details class="details-box">
        <summary>View ${gaps.length} Underserved Road Points (&gt;60 min)</summary>
        <ul style="margin:6px 0 0;padding-left:18px;max-height:150px;overflow-y:auto;">
          ${gaps.map((g) => `<li>${esc(g.label)}: <strong>${g.total_golden_hour_min} min</strong></li>`).join("")}
        </ul>
      </details>
    `;
  }

  document.getElementById("coverage-assumptions").innerHTML = `
    <strong>Model Assumptions:</strong> ${esc(data.assumptions.data_notice)}
    (Highway ${data.assumptions.highway_speed_kmph} km/h, rural spur ${data.assumptions.rural_spur_speed_kmph} km/h,
    ${data.assumptions.dispatch_mobilization_min} min dispatch + ${data.assumptions.scene_stabilization_min} min on-scene stabilization).
  `;
}

document.getElementById("toggle-preposition").addEventListener("change", loadCoverage);

// ---------------------------------------------------------------------------
// Tab 5: Visual Impact Dashboard & Automated Verification Lab
// ---------------------------------------------------------------------------
function renderBarChart(containerId, items, colorClass) {
  const maxVal = Math.max(1, ...items.map((i) => i.count));
  document.getElementById(containerId).innerHTML = items.map((i) => {
    const pct = Math.round((i.count / maxVal) * 100);
    return `
      <div class="bar-row">
        <div class="bar-meta"><span>${esc(i.label)}</span><span>${i.count}</span></div>
        <div class="bar-track"><div class="bar-fill ${i.color || colorClass}" style="width:${pct}%"></div></div>
      </div>
    `;
  }).join("") || `<p class="subtext">No data yet.</p>`;
}

async function loadDashboardMetrics() {
  const [mRes, iRes] = await Promise.all([
    fetch("/api/v1/dashboard/metrics"),
    fetch("/api/v1/incidents")
  ]);
  const m = await mRes.json();
  const incData = await iRes.json();

  document.getElementById("dashboard-kpis").innerHTML = `
    <div class="kpi-card"><div class="kpi-val">${m.total_unique_incidents}</div><div class="kpi-lbl">Unique Crashes Managed</div></div>
    <div class="kpi-card teal"><div class="kpi-val">${m.total_witness_reports}</div><div class="kpi-lbl">Total Witness Reports</div></div>
    <div class="kpi-card green"><div class="kpi-val">${m.duplicates_correlated}</div><div class="kpi-lbl">Duplicate Calls Merged</div></div>
    <div class="kpi-card amber"><div class="kpi-val">${m.hospital_declines_rerouted}</div><div class="kpi-lbl">Auto-Rerouted Hospitals</div></div>
    <div class="kpi-card"><div class="kpi-val">${m.avg_simulated_ambulance_eta_min} min</div><div class="kpi-lbl">Avg Simulated Ambulance ETA</div></div>
  `;

  const stateItems = Object.entries(m.by_state).map(([k, v]) => ({
    label: FRIENDLY_STATE[k] || k,
    count: v,
    color: k === "NEEDS_HUMAN_REVIEW" ? "amber" : k === "CLOSED" ? "green" : "navy"
  }));
  renderBarChart("chart-states", stateItems, "navy");

  const sevColor = { CRITICAL: "red", SEVERE: "amber", MODERATE: "teal", LOW: "green" };
  const sevItems = Object.entries(m.by_severity).map(([k, v]) => ({
    label: k,
    count: v,
    color: sevColor[k] || "teal"
  }));
  renderBarChart("chart-severity", sevItems, "teal");

  const recentHtml = incData.incidents.slice(0, 4).map((inc) => `
    <div class="act-item">
      <div>
        <strong>${esc(inc.incident_id)}</strong> &mdash; ${esc(inc.landmark_text || inc.nearest_node_id)}<br/>
        <span class="subtext">${inc.victim_count} victim(s) &bull; ${inc.witness_reports.length} witness(es) &bull; Hospital: ${esc(inc.assigned_hospital_id || "Pending")}</span>
      </div>
      <div>${sevPill(inc.severity)} <span class="pill pill-poc">${esc(FRIENDLY_STATE[inc.state] || inc.state)}</span></div>
    </div>
  `).join("");
  document.getElementById("recent-activity").innerHTML = recentHtml || `<p class="subtext">No incidents yet.</p>`;
  document.getElementById("sim-disclosure").innerHTML = `<strong>Transparency Notice:</strong> ${esc(m.simulation_disclosure)}`;
}

document.getElementById("btn-refresh-metrics").addEventListener("click", loadDashboardMetrics);

document.getElementById("btn-reset-eval").addEventListener("click", () => {
  document.getElementById("eval-output").innerHTML = `<p class="subtext">Click <strong>Run 50 Tests</strong> to execute all verification scenarios and inspect pass rates.</p>`;
  showToast("Test output cleared.");
});

document.getElementById("btn-run-eval").addEventListener("click", async () => {
  const out = document.getElementById("eval-output");
  out.innerHTML = `<p class="subtext">Executing 50 verification scenarios...</p>`;
  const res = await fetch("/api/v1/evaluate", { method: "POST" });
  const ev = await res.json();

  const friendlyCat = {
    triage_and_non_downgrade: "Checklist Safety (AI Never Downgrades)",
    duplicate_correlation: "Multi-Witness Duplicate Merging",
    sms_offline_codec: "Offline SMS Compression & Checksum",
    uncertainty_112_fallback: "Low-Confidence 112 Fallback",
    capability_routing_and_reroute: "Trauma Hospital Match & Auto-Reroute",
    misuse_rate_limit_guard: "Spam / Misuse Rate Limiting"
  };

  const pct = ev.pass_rate_pct;
  const r = 42;
  const circ = 2 * Math.PI * r;
  const offset = circ * (1 - pct / 100);

  const barsHtml = Object.entries(ev.by_category).map(([k, v]) => {
    const p = Math.round((v.passed / v.total) * 100);
    return `
      <div class="bar-row">
        <div class="bar-meta"><span>${esc(friendlyCat[k] || k)}</span><span>${v.passed} / ${v.total} passed</span></div>
        <div class="bar-track"><div class="bar-fill green" style="width:${p}%"></div></div>
      </div>
    `;
  }).join("");

  out.innerHTML = `
    <div class="eval-hero">
      <svg width="108" height="108" viewBox="0 0 108 108" aria-label="Pass Rate Gauge">
        <circle cx="54" cy="54" r="${r}" fill="none" stroke="#e2e8f0" stroke-width="10"/>
        <circle cx="54" cy="54" r="${r}" fill="none" stroke="#059669" stroke-width="10"
          stroke-dasharray="${circ}" stroke-dashoffset="${offset}"
          stroke-linecap="round" transform="rotate(-90 54 54)"/>
        <text x="54" y="52" text-anchor="middle" font-size="18" font-weight="800" fill="#0b1f35">${pct}%</text>
        <text x="54" y="68" text-anchor="middle" font-size="10" font-weight="600" fill="#526074">${ev.passed_scenarios}/${ev.total_scenarios}</text>
      </svg>
      <div>
        <div style="font-size:17px;font-weight:800;color:var(--navy);">${ev.passed_scenarios} / ${ev.total_scenarios} Scenarios Passed</div>
        <div class="subtext mt-xs">Execution time: <strong>${ev.execution_time_ms} ms</strong> &bull; Coverage benchmark: <strong>${ev.coverage_benchmark.baseline_covered_pct}% &rarr; ${ev.coverage_benchmark.optimized_covered_pct}%</strong></div>
      </div>
    </div>
    <div class="bar-chart">${barsHtml}</div>
    <details class="details-box">
      <summary>Where the System Has Known Limits (${ev.known_failure_modes.length})</summary>
      <ul style="margin:8px 0 0;padding-left:18px;font-size:12px;">
        ${ev.known_failure_modes.map((f) => `<li style="margin-bottom:5px;"><strong>${esc(f.case)}:</strong> ${esc(f.behavior)}</li>`).join("")}
      </ul>
    </details>
  `;
});

// Boot
loadCorridorPresets().then(() => detectDeviceLocation(false));
loadSmsReceipts();
refreshHeaderStats();
updateLiveTriagePreview();
