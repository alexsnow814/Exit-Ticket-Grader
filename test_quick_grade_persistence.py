from copy import deepcopy
import pytest

from quick_grade_persistence import apply_quick_grade_draft, verify_saved_scores

QUESTIONS = [{"question": "3", "possible_points": 10},
             {"question": "6", "possible_points": 12}]
ASSIGNMENTS = {0: "Synthetic A", 1: "Synthetic B"}
ENTRY = {"page": 0, "student": "Synthetic A", "question": "3",
         "score": 0, "revision": "first"}
BATCH = "synthetic"


def test_component_scores_do_not_depend_on_native_inputs():
    draft = {"batch": BATCH, "entries": {"a": ENTRY, "b": {
        "page": 1, "student": "Synthetic B", "question": "6",
        "score": 12, "revision": "second"}}}
    entered = {0: {"6": 8}, 1: {}}
    assert apply_quick_grade_draft(draft, {}, BATCH, ASSIGNMENTS, entered, QUESTIONS) == {
        0: {"3": 0, "6": 8}, 1: {"6": 12}}
    assert entered == {0: {"6": 8}, 1: {}}


def test_acknowledged_quick_score_does_not_override_manual_edits():
    draft = {"batch": BATCH, "entries": {"a": ENTRY}}
    entered = {0: {"3": 10}, 1: {}}
    assert apply_quick_grade_draft(draft, {"a": ENTRY}, BATCH, ASSIGNMENTS, entered, QUESTIONS) == entered
    changed = deepcopy(draft)
    changed["entries"]["a"]["revision"] = "new"
    assert apply_quick_grade_draft(changed, {"a": ENTRY}, BATCH, ASSIGNMENTS, entered, QUESTIONS)[0]["3"] == 0


@pytest.mark.parametrize("changes", [{"student": "Wrong Student"}, {"page": 7},
                                     {"question": "7"}, {"score": 11}, {"score": -1},
                                     {"score": None}, {"score": True}, {"score": float("nan")}])
def test_invalid_or_misassigned_draft_cannot_save(changes):
    draft = {"batch": BATCH, "entries": {"a": {**ENTRY, **changes}}}
    with pytest.raises(ValueError):
        apply_quick_grade_draft(draft, {}, BATCH, ASSIGNMENTS, {0: {}, 1: {}}, QUESTIONS)


def test_wrong_batch_rejected():
    with pytest.raises(ValueError):
        apply_quick_grade_draft({"batch": "other", "entries": {"a": ENTRY}},
                                {}, BATCH, ASSIGNMENTS, {0: {}, 1: {}}, QUESTIONS)


HEADER = ["student", "standard", "exit_ticket", "question", "possible_points", "awarded_points", "exit_ticket_date"]
SCORES = [["Synthetic A","test","4.1 Exit Ticket","3",10,0,"2026-11-20"],
          ["Synthetic A","test","4.1 Exit Ticket","6",12,12,"2026-11-20"]]


def test_readback_accepts_numeric_formatting_and_column_order():
    verify_saved_scores(HEADER, SCORES, [[str(v) for v in r] for r in SCORES])
    order = [6,5,3,0,2,1,4]
    verify_saved_scores([HEADER[i] for i in order],
                        [[r[i] for i in order] for r in SCORES],
                        [[str(r[i]) for i in order] for r in SCORES])


def test_readback_rejects_noop_or_wrong_write():
    with pytest.raises(ValueError):
        verify_saved_scores(HEADER, SCORES, [])
    wrong = deepcopy(SCORES)
    wrong[1][5] = "AE"
    with pytest.raises(ValueError):
        verify_saved_scores(HEADER, SCORES, wrong)
