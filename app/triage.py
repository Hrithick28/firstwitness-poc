"""Checklist-first hybrid triage and multilingual bystander first-aid guide (Section 3.7, 3.9, 4)."""

from typing import Dict, List
from app.models import SceneChecklist, SeverityLevel


_SEVERITY_RANK = {
    SeverityLevel.LOW: 1,
    SeverityLevel.MODERATE: 2,
    SeverityLevel.SEVERE: 3,
    SeverityLevel.CRITICAL: 4,
}

_CRITICAL_KEYWORDS = (
    "unconscious", "not breathing", "no pulse", "cardiac", "crush", "fire",
    "burning", "explosion", "pileup", "bus", "truck", "amputation", "head injury",
    "bleeding heavily", "trapped", "pinned", "electric", "live wire", "electrocution"
)
_SEVERE_KEYWORDS = (
    "bleeding", "fracture", "broken", "highway", "fast", "motorcycle", "helmet",
    "thrown", "ditch", "shock", "dizzy", "chest pain", "stomach", "pregnant", "child"
)
_AMBIGUOUS_KEYWORDS = ("unsure", "maybe", "not sure", "unclear", "just passed", "minor?", "don't know")


def evaluate_triage(checklist: SceneChecklist, voice_or_text_note: str = "") -> Dict:
    """Run checklist-first hybrid triage across 10 crash/trauma aspects.

    Safety invariant: AI/text signals may escalate or flag uncertainty for human review,
    but NEVER automatically downgrade checklist-derived severity.
    """
    hazards: List[str] = []
    required_capabilities: List[str] = []

    if checklist.unconscious_or_breathing_issue:
        hazards.append("airway_or_unconscious")
        required_capabilities.extend(["neuro", "icu"])
    if checklist.heavy_bleeding:
        hazards.append("hemorrhage")
        required_capabilities.append("blood_bank")
    if checklist.head_or_spine_injury:
        hazards.append("head_or_spine_injury")
        required_capabilities.extend(["neuro", "icu"])
    if checklist.suspected_fracture:
        hazards.append("suspected_fracture")
        required_capabilities.append("ortho")
    if checklist.chest_or_abdominal_trauma:
        hazards.append("chest_or_abdominal_trauma")
        required_capabilities.extend(["icu", "blood_bank"])
    if checklist.trapped_in_vehicle:
        hazards.append("extrication_needed")
        required_capabilities.extend(["ortho", "icu"])
    if checklist.fire_or_fuel_leak:
        hazards.append("fire_or_fuel_hazard")
        required_capabilities.extend(["burn", "icu"])
    if checklist.high_speed_or_ejected:
        hazards.append("high_speed_impact")
        required_capabilities.extend(["neuro", "ortho"])
    if checklist.vulnerable_victim:
        hazards.append("vulnerable_victim")
        required_capabilities.extend(["icu", "pediatric_obg"])
    if checklist.multiple_victims or checklist.victim_count >= 2:
        hazards.append("mass_or_multi_casualty")
        required_capabilities.append("icu")

    note_low = voice_or_text_note.lower().strip()
    if any(k in note_low for k in ("electric", "live wire", "pole", "shocked")):
        hazards.append("electrical_hazard")
        required_capabilities.extend(["burn", "icu"])

    # 1. Deterministic checklist severity (primary)
    severe_flag_count = sum(
        1 for flag in (
            checklist.heavy_bleeding,
            checklist.suspected_fracture,
            checklist.chest_or_abdominal_trauma,
            checklist.trapped_in_vehicle,
            checklist.high_speed_or_ejected,
            checklist.vulnerable_victim,
            checklist.multiple_victims,
        ) if flag
    )

    if (
        checklist.unconscious_or_breathing_issue
        or checklist.fire_or_fuel_leak
        or checklist.head_or_spine_injury
        or (checklist.heavy_bleeding and checklist.trapped_in_vehicle)
        or (checklist.chest_or_abdominal_trauma and checklist.high_speed_or_ejected)
        or checklist.victim_count >= 4
        or severe_flag_count >= 3
    ):
        checklist_sev = SeverityLevel.CRITICAL
    elif severe_flag_count >= 1:
        checklist_sev = SeverityLevel.SEVERE
    elif checklist.victim_count >= 1 and note_low:
        checklist_sev = SeverityLevel.MODERATE
    else:
        checklist_sev = SeverityLevel.LOW

    # 2. Auxiliary text/voice triage signal (assists only)
    ai_sev = checklist_sev
    ai_notes: List[str] = []

    if any(kw in note_low for kw in _CRITICAL_KEYWORDS):
        ai_sev = SeverityLevel.CRITICAL
        ai_notes.append("Text note mentions high-acuity life-threat indicators")
    elif any(kw in note_low for kw in _SEVERE_KEYWORDS):
        ai_sev = SeverityLevel.SEVERE
        ai_notes.append("Text note mentions trauma or high-impact indicators")

    if _SEVERITY_RANK[ai_sev] > _SEVERITY_RANK[checklist_sev]:
        final_sev = ai_sev
        rationale = f"Escalated from checklist {checklist_sev.value} to {final_sev.value} using scene note signals."
    else:
        final_sev = checklist_sev
        if _SEVERITY_RANK[ai_sev] < _SEVERITY_RANK[checklist_sev]:
            rationale = (
                f"Checklist severity {checklist_sev.value} retained; AI/text signal "
                "never downgrades checklist severity."
            )
        else:
            rationale = f"Checklist-confirmed severity {final_sev.value}."

    if ai_notes:
        rationale += " " + "; ".join(ai_notes) + "."

    # 3. Confidence and uncertainty fallback to plain 112 + dispatcher review
    has_any_flag = len(hazards) > 0
    ambiguous_text = any(kw in note_low for kw in _AMBIGUOUS_KEYWORDS)
    if has_any_flag and not ambiguous_text:
        confidence = 0.93 if len(hazards) >= 3 else 0.88 if len(hazards) == 2 else 0.82
        fallback_112 = False
    elif has_any_flag and ambiguous_text:
        confidence = 0.62
        fallback_112 = False
        rationale += " Reporter expressed uncertainty; flagged for dispatcher verification."
    elif note_low and not ambiguous_text:
        confidence = 0.72
        fallback_112 = False
    else:
        confidence = 0.42
        fallback_112 = True
        rationale += " Insufficient scene detail; trigger plain 112 call + location share fallback and human review."

    if not required_capabilities:
        required_capabilities = ["basic_stabilization"]
    else:
        required_capabilities = sorted(set(required_capabilities))

    return {
        "final_severity": final_sev,
        "checklist_severity": checklist_sev,
        "ai_suggested_severity": ai_sev,
        "confidence": round(confidence, 2),
        "fallback_112_triggered": fallback_112,
        "hazards": hazards,
        "required_capabilities": required_capabilities,
        "rationale": rationale,
    }


_FIRST_AID_LIBRARY: Dict[str, Dict[str, Dict[str, str]]] = {
    "scene_safety": {
        "en": {
            "title": "1. Protect the Scene First",
            "step": "Park clear of traffic, turn on hazard lights, and keep bystanders off the carriageway before approaching.",
        },
        "ta": {
            "title": "1. முதலில் இடத்தைப் பாதுகாக்கவும்",
            "step": "போக்குவரத்திற்கு இடையூறின்றி வாகனத்தை நிறுத்தி ஹசார்ட் விளக்குகளை போடவும். சாலையில் கூட்டத்தைத் தவிர்க்கவும்.",
        },
        "hi": {
            "title": "1. पहले दुर्घटना स्थल को सुरक्षित करें",
            "step": "यातायात से हटकर वाहन खड़ा करें, हैज़र्ड लाइट जलाएं और घायल के पास जाने से पहले सड़क से भीड़ हटाएं।",
        },
    },
    "electrical_hazard": {
        "en": {
            "title": "Live Wire / Electrical Hazard Warning",
            "step": "Stay at least 10 metres away from fallen power lines or electrified vehicles. Alert electricity board via 112 before touching anyone.",
        },
        "ta": {
            "title": "மின்சார கம்பி எச்சரிக்கை",
            "step": "அறுந்த மின் கம்பி அல்லது மின்சாரம் பாய்ந்த வாகனத்திலிருந்து 10 மீட்டர் தள்ளி நிற்கவும். மின் இணைப்பு துண்டிக்கப்படும் வரை தொடாதீர்கள்.",
        },
        "hi": {
            "title": "बिजली के तार का खतरा",
            "step": "गिरे हुए बिजली के तार या करंट लगे वाहन से कम से कम 10 मीटर दूर रहें। बिजली कटने से पहले किसी को न छुएं।",
        },
    },
    "fire_or_fuel_hazard": {
        "en": {
            "title": "Fire / Fuel Leak / Burn Care",
            "step": "Turn off ignition if safe. Keep flames/phones away from fuel. Cool burns with clean room-temperature water; never apply ice, oil, or toothpaste.",
        },
        "ta": {
            "title": "தீ / எரிபொருள் கசிவு & தீக்காயம்",
            "step": "பாதுகாப்பாக இருந்தால் இக்னிஷனை அணைக்கவும். தீக்காயத்திற்கு சுத்தமான குளிர்ந்த நீரை ஊற்றவும்; ஐஸ் அல்லது எண்ணெய் தடவ வேண்டாம்.",
        },
        "hi": {
            "title": "आग / ईंधन रिसाव और जलन",
            "step": "सुरक्षित हो तो इग्निशन बंद करें। जले हिस्से पर साफ पानी डालें; बर्फ, तेल या टूथपेस्ट न लगाएं।",
        },
    },
    "airway_or_unconscious": {
        "en": {
            "title": "Airway & Responsiveness Check",
            "step": "Tap shoulders and speak loudly. Do NOT remove a tight helmet unless vomiting or unable to breathe. Keep head and neck aligned.",
        },
        "ta": {
            "title": "மூச்சு மற்றும் சுயநினைவு சோதனை",
            "step": "தோளைத் தட்டி உரக்கப் பேசவும். வாந்தி அல்லது மூச்சுத் திணறல் இல்லாவிட்டால் ஹெல்மெட்டை அகற்ற வேண்டாம். தலை, கழுத்தை அசைக்காதீர்கள்.",
        },
        "hi": {
            "title": "सांस और होश की जांच",
            "step": "कंधे थपथपाकर जोर से बोलें। उल्टी या सांस रुकने की स्थिति न हो तो हेलमेट न उतारें। सिर और गर्दन को स्थिर रखें।",
        },
    },
    "head_or_spine_injury": {
        "en": {
            "title": "Head / Neck / Spine Stabilization",
            "step": "Do NOT lift, sit up, or twist the victim's neck. Keep them flat and still while steadying the head with rolled cloth on both sides.",
        },
        "ta": {
            "title": "தலை / கழுத்து / முதுகெலும்பு பாதுகாப்பு",
            "step": "காயமடைந்தவரை தூக்கவோ, உட்கார வைக்கவோ வேண்டாம். தலை மற்றும் கழுத்தை அசைக்காமல் துணியால் இருபுறமும் ஆதரவு கொடுக்கவும்.",
        },
        "hi": {
            "title": "सिर / गर्दन / रीढ़ की सुरक्षा",
            "step": "घायल को उठाएं या बैठाएं नहीं। सिर और गर्दन को बिल्कुल न हिलाएं और दोनों तरफ कपड़े से सहारा दें।",
        },
    },
    "hemorrhage": {
        "en": {
            "title": "Control Heavy Bleeding",
            "step": "Apply firm, steady direct pressure using a clean cloth or bandage. Do not remove soaked dressings—layer fresh cloth on top.",
        },
        "ta": {
            "title": "அதிக இரத்தப்போக்கைக் கட்டுப்படுத்தவும்",
            "step": "சுத்தமான துணி அல்லது பேண்டேஜ் கொண்டு காயத்தின் மீது நேரடியாக அழுத்தம் கொடுக்கவும். துணியை மாற்றாமல் மேல் அடுக்கு சேர்க்கவும்.",
        },
        "hi": {
            "title": "तेज़ रक्तस्राव रोकें",
            "step": "साफ कपड़े से घाव पर सीधा और लगातार दबाव डालें। भीगा कपड़ा न हटाएं, उसके ऊपर नया साफ कपड़ा रखें।",
        },
    },
    "chest_or_abdominal_trauma": {
        "en": {
            "title": "Chest / Internal Impact Care",
            "step": "Do NOT give water or food by mouth. Loosen tight belts/collars and watch for rapid shallow breathing or shock.",
        },
        "ta": {
            "title": "மார்பு / வயிற்று காயம் எச்சரிக்கை",
            "step": "காயமடைந்தவருக்கு தண்ணீர் அல்லது உணவு எதுவும் கொடுக்க வேண்டாம். இறுக்கமான பெல்ட், காலரை தளர்த்தவும்.",
        },
        "hi": {
            "title": "सीने / पेट की चोट में सावधानी",
            "step": "घायल को पानी या कुछ भी खाने को न दें। तंग बेल्ट या कॉलर ढीला करें और सांस पर ध्यान दें।",
        },
    },
    "suspected_fracture": {
        "en": {
            "title": "Suspected Bone Fracture",
            "step": "Do NOT try to straighten bent limbs. Support the injured arm or leg in the position found using folded cloth or cardboard.",
        },
        "ta": {
            "title": "எலும்பு முறிவு சந்தேகம்",
            "step": "வளைந்த கை, கால்களை நேராக்க முயற்சிக்க வேண்டாம். காயமடைந்த பகுதியை அட்டை அல்லது துணியால் அசையாமல் தாங்கவும்.",
        },
        "hi": {
            "title": "हड्डी टूटने की आशंका",
            "step": "मुड़े हुए हाथ या पैर को सीधा करने की कोशिश न करें। गत्ते या मुड़े कपड़े से उसे उसी स्थिति में सहारा दें।",
        },
    },
    "extrication_needed": {
        "en": {
            "title": "Trapped Victim Precaution",
            "step": "Do not forcefully pull trapped limbs. Keep the victim reassured and wait for rescue/ambulance crew unless fire threatens.",
        },
        "ta": {
            "title": "சிக்கிய நபருக்கான எச்சரிக்கை",
            "step": "சிக்கிய கை, கால்களை வலுக்கட்டாயமாக இழுக்க வேண்டாம். தீ அபாயம் இல்லாவிட்டால் மீட்புக் குழு வரும் வரை அமைதிப்படுத்தவும்.",
        },
        "hi": {
            "title": "फंसे हुए घायल के लिए सावधानी",
            "step": "फंसे अंगों को ज़ोर से न खींचें। आग का खतरा न हो तो बचाव दल के आने तक उन्हें शांत रखें।",
        },
    },
    "vulnerable_victim": {
        "en": {
            "title": "Child / Elderly / Pregnant Victim",
            "step": "Keep the victim warm against shock. For a pregnant victim lying flat, gently place a folded cloth under her right hip to tilt slightly left.",
        },
        "ta": {
            "title": "குழந்தை / முதியவர் / கர்ப்பிணி பாதுகாப்பு",
            "step": "குளிரிலிருந்து பாதுகாத்து அமைதிப்படுத்தவும். கர்ப்பிணி படுத்திருந்தால் வலது இடுப்பின் கீழ் மடித்த துணி வைத்து இடது பக்கம் சாய்க்கவும்.",
        },
        "hi": {
            "title": "बच्चे / बुजुर्ग / गर्भवती घायल की देखभाल",
            "step": "शरीर को गर्म रखें और घबराहट कम करें। गर्भवती महिला के दाहिने कूल्हे के नीचे मुड़ा कपड़ा रखकर हल्का बाईं ओर झुकाएं।",
        },
    },
}


def get_first_aid_steps(hazards: List[str], language: str = "en") -> Dict:
    """Return hazard-specific bystander first-aid steps with source citation & safety disclaimer."""
    lang = language if language in ("en", "ta", "hi") else "en"
    steps = [_FIRST_AID_LIBRARY["scene_safety"][lang]]
    ordered_keys = (
        "electrical_hazard",
        "fire_or_fuel_hazard",
        "airway_or_unconscious",
        "head_or_spine_injury",
        "hemorrhage",
        "chest_or_abdominal_trauma",
        "suspected_fracture",
        "extrication_needed",
        "vulnerable_victim",
    )
    for hz in ordered_keys:
        if hz in hazards:
            steps.append(_FIRST_AID_LIBRARY[hz][lang])

    return {
        "language": lang,
        "steps": steps,
        "source_note": "Adapted from Indian Red Cross & St John Ambulance bystander trauma protocols.",
        "disclaimer": "Non-diagnostic guidance for immediate safety while emergency services respond.",
    }
