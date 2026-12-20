from app.models import SceneChecklist, SeverityLevel
from app.triage import evaluate_triage, get_first_aid_steps


def test_ai_never_downgrades_checklist_severity():
    cl = SceneChecklist(unconscious_or_breathing_issue=True, heavy_bleeding=True, victim_count=2)
    res = evaluate_triage(cl, "Looks minor, just a scratch maybe")
    assert res["checklist_severity"] == SeverityLevel.CRITICAL
    assert res["final_severity"] == SeverityLevel.CRITICAL


def test_uncertainty_triggers_112_fallback():
    cl = SceneChecklist(victim_count=1)
    res = evaluate_triage(cl, "")
    assert res["fallback_112_triggered"] is True
    assert res["confidence"] < 0.55


def test_multilingual_first_aid_steps():
    for lang in ("en", "ta", "hi"):
        fa = get_first_aid_steps(
            ["hemorrhage", "airway_or_unconscious", "head_or_spine_injury", "suspected_fracture", "vulnerable_victim"],
            language=lang,
        )
        assert fa["language"] == lang
        assert len(fa["steps"]) >= 6


def test_expanded_trauma_capabilities_and_escalation():
    cl = SceneChecklist(
        head_or_spine_injury=True,
        suspected_fracture=True,
        vulnerable_victim=True,
        victim_count=1,
    )
    res = evaluate_triage(cl, "Two-wheeler high speed crash near live wire")
    assert res["final_severity"] == SeverityLevel.CRITICAL
    assert "neuro" in res["required_capabilities"]
    assert "ortho" in res["required_capabilities"]
    assert "pediatric_obg" in res["required_capabilities"]
    assert "electrical_hazard" in res["hazards"]
