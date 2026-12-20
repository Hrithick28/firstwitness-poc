"""Zero-dependency test runner for environments without pytest."""

from tests.test_coverage import test_golden_hour_coverage_identifies_gaps_and_improves
from tests.test_engine import (
    test_dispatcher_override_and_rate_limit,
    test_duplicate_correlation_and_hospital_reroute,
    test_out_of_corridor_ettimadai_routes_to_coimbatore_trauma,
    test_reset_password_pdf_export_and_ambulance_locator,
)
from tests.test_sms_codec import (
    test_sms_rejects_tampered_checksum,
    test_sms_roundtrip_10_flags,
    test_sms_roundtrip_under_160_chars,
)
from tests.test_triage_safety import (
    test_ai_never_downgrades_checklist_severity,
    test_expanded_trauma_capabilities_and_escalation,
    test_multilingual_first_aid_steps,
    test_uncertainty_triggers_112_fallback,
)


def main():
    tests = [
        test_sms_roundtrip_under_160_chars,
        test_sms_roundtrip_10_flags,
        test_sms_rejects_tampered_checksum,
        test_ai_never_downgrades_checklist_severity,
        test_uncertainty_triggers_112_fallback,
        test_multilingual_first_aid_steps,
        test_expanded_trauma_capabilities_and_escalation,
        test_golden_hour_coverage_identifies_gaps_and_improves,
        test_duplicate_correlation_and_hospital_reroute,
        test_dispatcher_override_and_rate_limit,
        test_out_of_corridor_ettimadai_routes_to_coimbatore_trauma,
        test_reset_password_pdf_export_and_ambulance_locator,
    ]
    for fn in tests:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"\nAll {len(tests)} unit/integration tests passed.")


if __name__ == "__main__":
    main()
