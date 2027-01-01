import pandas as pd

from grading_views import (
    completion_lists,
    completion_status,
    indexed_pages,
    lesson_sort_key,
    planned_batches,
    required_questions,
    unit_number,
)


def test_partial_grade_and_zero_count_correctly():
    grades = {"A": {"1": 0.0, "2": 2.0}, "B": {"1": 0.0}}
    graded, missing = completion_lists(grades, ["A", "B", "C"], ["1", "2"])
    assert graded == ["A"]
    assert missing == ["B", "C"]


def test_uploaded_ungraded_and_no_upload_are_distinct():
    grades = {"A": {"1": 0.0}, "B": {"1": 2.0}}
    graded, still, missing = completion_status(
        grades, ["A", "B", "C"], ["1", "2"], {"A", "B"}
    )
    assert graded == []
    assert still == ["A", "B"]
    assert missing == ["C"]


def test_unit_numbers_do_not_collapse_tenths():
    assert unit_number("1.10 Exit Ticket") == "1"
    assert unit_number("2.7 Exit Ticket") == "2"
    assert lesson_sort_key("1.10 Exit Ticket") > lesson_sort_key("1.9 Exit Ticket")


def test_mapped_questions_do_not_create_new_assignment_requirements():
    questions = pd.DataFrame([
        {"exit_ticket": "1.8 Exit Ticket", "question": "11a", "save_to_exit_ticket": "1.5 Exit Ticket"},
        {"exit_ticket": "1.8 Exit Ticket", "question": "14", "save_to_exit_ticket": ""},
    ])
    assert required_questions(questions) == ["11a", "14"]
    assert required_questions(questions, native_only=True) == ["14"]


def test_indexed_pages_preserve_scan_and_page_order():
    class Match:
        def __init__(self, page_index, student):
            self.page_index = page_index
            self.student = student

    scans = [{"id": "a"}, {"id": "b"}]
    matches = {"a": [Match(0, "A"), Match(1, None)], "b": [Match(0, "B")]}
    assert indexed_pages(scans, matches) == [(0, 0, "A"), (0, 1, None), (1, 0, "B")]


def test_scheduled_tickets_appear_without_scans_and_use_side_names():
    schedule = pd.DataFrame({"lesson": ["4.1 Slope", "4.13 Graphing Inequalities"]})
    questions = pd.DataFrame(columns=["exit_ticket"])
    keys = [
        {"name": "4.13 Exit Ticket - Front Side Answer Key.pdf"},
        {"name": "4.13 Exit Ticket - Back Side Answer Key.pdf"},
    ]
    batches = planned_batches([], questions, schedule, keys)
    assert [batch["name"] for batch in batches] == [
        "4.1 Exit Ticket", "4.13 Exit Ticket - Back Side",
        "4.13 Exit Ticket - Front Side",
    ]
    assert all(batch["files"] == () for batch in batches)


def test_existing_scan_is_not_duplicated_by_schedule():
    scan = {"name": "4.1 Exit Ticket", "id": "uploaded", "files": (("pdf", "1", "20"),)}
    batches = planned_batches(
        [scan], pd.DataFrame(columns=["exit_ticket"]),
        pd.DataFrame({"lesson": ["4.1 Slope"]}), [],
    )
    assert batches == [scan]


def test_side_specific_keys_do_not_add_a_duplicate_base_ticket():
    questions = pd.DataFrame({"exit_ticket": ["3.1 Exit Ticket"]})
    schedule = pd.DataFrame({"lesson": ["3.1 Intro"]})
    keys = [
        {"name": "3.1 Exit Ticket - Front Side Answer Key.pdf"},
        {"name": "3.1 Exit Ticket - Back Side Answer Key.pdf"},
    ]
    batches = planned_batches([], questions, schedule, keys)
    assert len(batches) == 2
    assert all("Side" in batch["name"] for batch in batches)


def test_missing_review_batches_keep_only_unfinished_scanned_work():
    from missing_review import missing_review_pages
    pages = [0, 1, 2, 3, 4, -1, -2]
    assignments = {0: "Complete", 1: "Partial", 2: "New", 3: None,
                   4: "Other period", -1: "Absent", -2: "Already graded absent"}
    grades = {"Complete": {"Q1": 0, "Q2": 5},
              "Partial": {"Q1": 0}, "Already graded absent": {"Q1": 5, "Q2": 5}}
    expected = ["Complete", "Partial", "New", "Absent", "Already graded absent"]
    assert missing_review_pages(pages, assignments, grades, expected, ["Q1", "Q2"]) == [1, 2, 3]
    assert missing_review_pages(pages, assignments, grades, expected, ["Q1", "Q2"],
                                include_missing_uploads=True) == [1, 2, 3, -1]
    grades["Partial"]["Q2"] = 0
    assert missing_review_pages(pages, assignments, grades, expected, ["Q1", "Q2"]) == [2, 3]


def test_review_save_only_writes_explicit_changes():
    from missing_review import changed_score_rows
    from grader import build_score_rows
    questions = pd.DataFrame([{"exit_ticket": "4.1 Exit Ticket", "question": "Q1",
                              "standard": "Test", "possible_points": 5},
                             {"exit_ticket": "4.1 Exit Ticket", "question": "Q2",
                              "standard": "Test", "possible_points": 5,
                              "save_to_exit_ticket": "4.0 Exit Ticket"}]).fillna("")
    before = {"A": {"Q1": 3}, "B": {"Q1": 5, "Q2": 0}}
    after = {"A": {"Q1": 3, "Q2": 0}, "B": {"Q1": 5, "Q2": 0}}
    rows = build_score_rows(["A", "B", "Absent"], questions, after, "2026-12-01", {"Absent"})
    changed = changed_score_rows(rows, before, after)
    assert [(r[0], r[2], r[4], r[6]) for r in changed] == [("A", "4.0 Exit Ticket", "Q2", 0.0)]
