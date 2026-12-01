"""T-02 Done: "every FR in the matrix has a passing test or a recorded defect" (tasks.md
"Traceability"; T-05 for the security rows).

`COVERAGE` names, per requirement of requirements.md, the tests that verify it on the API
side; `DEFECTS` records what is not built or fails, with where it is tracked; `OTHER_TASKS`
lists the rows tasks.md assigns to another verification task. This module fails when a
requirement is in none of them, or a named test no longer exists, so the matrix stays true
as the code changes. The tests themselves run in their own modules.
"""

import re
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
REQUIREMENTS = TESTS.parents[1] / "docs" / "instructions" / "requirements.md"

COVERAGE: dict[str, list[str]] = {
    "FR-U1": [
        "db/test_t02_scenarios.py::test_s1_registration_then_the_biometric_profile_and_injuries",
        "db/test_t02_scenarios.py::test_s1_a1_invalid_registration_or_biometric_data_is_rejected_on_the_field",
        "api/test_auth.py::test_duplicate_email_is_409_on_the_email_field",
    ],
    "FR-U2": [
        "api/test_t05_security.py::test_password_guessing_is_stopped_even_for_the_right_password",
        "api/test_auth.py::test_refresh_rotates_and_reuse_revokes_the_family",
        "db/test_t05_object_access.py::test_passwords_are_stored_as_bcrypt_hashes_only",
    ],
    "FR-U3": [
        "db/test_password_reset.py::test_mailed_link_resets_the_password_once_and_ends_every_session",
        "api/test_t05_security.py::test_password_reset_does_not_reveal_whether_an_email_exists",
    ],
    "FR-U4": [
        "api/test_account.py::test_patch_me",
        "api/test_account.py::test_change_email_keeps_sessions",
        "api/test_account.py::test_change_password_ends_every_session",
    ],
    "FR-U5": [
        "db/test_t02_scenarios.py::test_s1_gdpr_the_account_can_be_deleted_with_its_data",
        "db/test_account_deletion.py::test_deleting_a_user_with_rows_in_every_table_leaves_nothing",
    ],
    "FR-U6": [
        "db/test_profile.py::test_profile_round_trip_and_tdee",
        "db/test_profile.py::test_patch_and_delete_an_injury",
        "db/test_body_metrics.py::test_the_newest_measurement_updates_the_profile_and_tdee",
    ],
    "FR-U7": [
        "db/test_profile.py::test_boundaries",
        "db/test_t02_scenarios.py::test_s1_a1_invalid_registration_or_biometric_data_is_rejected_on_the_field",
    ],
    "FR-P1": [
        "db/test_t02_scenarios.py::test_s2_training_plan_and_diet_from_the_profile",
        "db/test_training_plans.py::test_generate_stores_a_draft_with_named_exercises",
    ],
    "FR-P2": [
        "db/test_t02_requirements.py::test_fr_p2_every_goal_level_and_equipment_covers_the_required_groups",
        "db/test_t02_requirements.py::test_fr_p2_an_injury_never_lets_an_excluded_exercise_into_the_plan",
        "domain/test_training.py::test_every_required_group_is_trained_and_nothing_ineligible",
    ],
    "FR-P3": [
        "db/test_t02_scenarios.py::test_s2_w1_not_enough_exercises_suggests_another_equipment_or_goal",
        "db/test_training_plans.py::test_not_enough_exercises_is_422_with_suggestions_and_keeps_the_draft",
    ],
    "FR-P4": [
        "domain/test_nutrition.py::test_targets_match_algorithms_vectors",
        "api/test_nutrition_targets.py::test_targets_match_algorithms_vectors",
    ],
    "FR-P5": [
        "domain/test_nutrition.py::test_targets_match_algorithms_vectors",
        "db/test_t02_scenarios.py::test_s2_training_plan_and_diet_from_the_profile",
    ],
    "FR-P6": [
        "db/test_diet_plans.py::test_every_goal_diet_and_meal_count_passes_the_tolerances",
        "db/test_diet_plans.py::test_allergens_and_excluded_foods_are_never_selected",
    ],
    "FR-P7": [
        "db/test_t02_scenarios.py::test_s2_a1_a_rejected_plan_is_generated_again_with_changed_preferences",
        "db/test_training_plans.py::test_accept_activates_and_archives_the_previous_plan",
        "db/test_diet_plans.py::test_generate_replace_accept_archive",
    ],
    "FR-P8": [
        "db/test_exercise_library.py::test_list_filters_by_name_group_and_level",
        "db/test_food_library.py::test_list_filters_by_name_and_category",
    ],
    "FR-P9": [
        "db/test_reminders_and_sessions.py::test_reminders_round_trip_and_are_replaced_as_a_whole",
        "db/test_reminders_and_sessions.py::test_moving_a_session_round_trips_and_a_taken_weekday_is_409",
    ],
    "FR-P10": [
        "db/test_custom_exercise_api.py::test_create_returns_the_exercise_marked_custom_with_defaults",
        "db/test_custom_exercise_api.py::test_another_user_never_sees_or_changes_it",
        "db/test_t05_object_access.py::test_bob_gets_404_for_every_one_of_anns_rows_and_changes_nothing",
    ],
    "FR-A1": [
        "db/test_plan_edits.py::test_a_swap_keeps_sets_reps_rest_and_weight_and_swapping_back_clears_the_original",
        "db/test_plan_edits.py::test_a_swap_rejects_with_the_rule_that_fails",
    ],
    "FR-A2": [
        "db/test_workouts.py::test_invalid_workouts_are_422_and_store_nothing",
        "db/test_workouts.py::test_personal_records_and_achievement_notifications",
    ],
    "FR-A3": [
        "db/test_nutrition_log_api.py::test_create_returns_the_log_with_totals_equal_to_the_sum_of_the_items",
        "db/test_nutrition_log_api.py::test_invalid_logs_are_422_with_the_field",
    ],
    "FR-A4": [
        "db/test_t02_requirements.py::test_fr_a4_a_workout_without_a_signal_changes_nothing_in_the_plan",
        "db/test_workouts.py::test_vector",
        "domain/test_adaptation.py::test_e_rpe_8_changes_nothing",
    ],
    "FR-A5": [
        "domain/test_adaptation.py::test_a_upper_progression",
        "domain/test_adaptation.py::test_h_bodyweight_progression_adds_a_rep",
    ],
    "FR-N1": [
        "db/test_recognition_api.py::test_upload_recognises_flags_the_allergen_and_stores_the_photo",
        "api/test_t05_security.py::test_oversized_or_non_image_uploads_never_reach_the_ai",
    ],
    "FR-N2": [
        "db/test_recognition_api.py::test_upload_recognises_flags_the_allergen_and_stores_the_photo"
    ],
    "FR-N3": [
        "db/test_recognition_api.py::test_upload_recognises_flags_the_allergen_and_stores_the_photo"
    ],
    "FR-N4": [
        "db/test_recognition_api.py::test_review_then_confirm_writes_the_log_and_deletes_the_document",
        "db/test_recognition_api.py::test_another_user_gets_404_and_discard_removes_document_and_photo",
    ],
    "FR-N5": [
        "db/test_meal_suggestions.py::test_suggestions_fit_the_remaining_kcal_and_today_of_the_plan",
        "db/test_meal_suggestions.py::test_a_logged_planned_meal_and_allergens_are_not_suggested",
    ],
    "FR-R1": [
        "db/test_t02_scenarios.py::test_s3_progress_compliance_weight_tonnage_charts_prediction_and_report",
        "db/test_report_api.py::test_a_report_equals_the_analytics_of_the_same_period",
    ],
    "FR-R2": [
        "db/test_t02_scenarios.py::test_s3_progress_compliance_weight_tonnage_charts_prediction_and_report",
        "db/test_analytics_queries.py::test_summary_equals_the_hand_computed_fixture",
    ],
    "FR-R3": [
        "db/test_analytics_queries.py::test_charts",
        "db/test_analytics_queries.py::test_compliance_charts_per_iso_week",
    ],
    "FR-R4": [
        "db/test_t02_scenarios.py::test_s3_w1_irregular_data_gives_a_prediction_warning",
        "db/test_analytics_queries.py::test_goal_prediction_matches_the_domain_on_the_stored_weigh_ins",
        "domain/test_prediction.py::test_scenario_steady_loss",
    ],
    "FR-R5": [
        "db/test_t02_scenarios.py::test_s3_a1_fewer_than_7_days_of_data_is_not_enough_for_analysis",
        "db/test_report_api.py::test_fewer_than_7_days_of_history_is_insufficient_data",
    ],
    "FR-R6": ["db/test_report_api.py::test_export_holds_the_figures_of_the_report"],
    "NFR-SEC": [
        "api/test_t05_security.py::test_forged_or_expired_tokens_are_401",
        "api/test_t05_security.py::test_the_proxy_listens_only_on_https_with_hsts",
        "api/test_t05_security.py::test_no_email_or_password_reaches_the_logs",
        "db/test_t05_object_access.py::test_bob_gets_404_for_every_one_of_anns_rows_and_changes_nothing",
        "db/test_t05_object_access.py::test_search_text_is_data_never_sql",
    ],
    "NFR-REL": [
        "db/test_recognition.py::test_a_failure_inside_the_transaction_leaves_postgresql_and_the_document",
        "db/test_workouts.py::test_repeated_client_uuid_returns_the_first_answer_and_applies_nothing_twice",
    ],
}

# Not built (stretch, D22) or failing; each one names where it is tracked.
DEFECTS: dict[str, str] = {
    "FR-U8": "not built: stretch S-01 (Google and Apple sign-in, B-07)",
    "FR-R7": "not built: stretch S-03 (weekly report job and push, B-26)",
    "NFR-OFF": "not built: stretch S-02 (offline sync, B-27 and M-20)",
}

# Security findings (T-05) and load-test findings on the API, open at the time of T-02.
FINDINGS: dict[str, str] = {
    "gdpr F2": "DB error DETAIL can reach the logs (gdpr_deletion_audit.md F2)",
    "gdpr F4": "rate limiter keeps every client IP: api/test_t05_security.py xfail",
    "gdpr F5": "deleted user's access token valid up to 15 min: db/test_t05_object_access.py xfail",
    "T-05 NUL": "NUL in a custom exercise name answers 500: db/test_t05_object_access.py xfail",
    "load F1": "exhausted DB pool answers 500, not 503 (load_test.md F1, questions.md [T-02])",
    "load F2": "diet generation is CPU-heavy, p95 3.6 s at 500 users (load_test.md F2)",
    "load F3": "NFR-SCALE criterion fails (load_test.md F3, questions.md [T-04] scale-criterion)",
}

# Rows of tasks.md "Traceability" verified by another task, not by T-02 or T-05.
OTHER_TASKS = {
    "NFR-PERF": "T-04",
    "NFR-SCALE": "T-04",
    "NFR-COMP": "T-06",
    "NFR-UX": "T-06, T-07",
}


def _requirement_ids() -> list[str]:
    text = REQUIREMENTS.read_text(encoding="utf-8")
    return re.findall(r"^\| ((?:FR|NFR)-[A-Z]+\d*) \|", text, re.M)


def test_every_requirement_has_a_test_a_defect_or_another_task():
    ids = _requirement_ids()
    assert len(ids) >= 40  # the table was read

    missing = [r for r in ids if r not in COVERAGE and r not in DEFECTS and r not in OTHER_TASKS]
    unknown = [r for r in [*COVERAGE, *DEFECTS, *OTHER_TASKS] if r not in ids]

    assert missing == [] and unknown == []


@pytest.mark.parametrize("reference", sorted({ref for refs in COVERAGE.values() for ref in refs}))
def test_every_named_test_exists(reference):
    path, name = reference.split("::")
    source = (TESTS / path).read_text(encoding="utf-8")

    assert re.search(rf"^(async )?def {re.escape(name)}\(", source, re.M), reference


def test_findings_are_recorded():
    assert FINDINGS and all(FINDINGS.values())
