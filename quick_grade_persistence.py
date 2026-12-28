from __future__ import annotations

from numbers import Real

def apply_quick_grade_draft(
    draft: object,
    acknowledged: dict,
    batch: str,
    assignments: dict[int, str | None],
    entered: dict[int, dict[str, float]],
    questions: list[dict],
) -> dict[int, dict[str, float]]:
    """Merge explicitly submitted component scores into the native form values.

    The component sends the page, assigned student, question, and numeric score;
    no DOM/widget synchronization is needed for persistence. Replayed scores
    from an earlier successful submit must not overwrite subsequent manual edits.
    """
    from math import isfinite

    result = {page: dict(grades) for page, grades in entered.items()}
    if not draft:
        return result
    if not isinstance(draft, dict) or draft.get("batch") != batch:
        raise ValueError("Quick grades belong to another batch; no grades were saved.")
    entries = draft.get("entries", {})
    if not isinstance(entries, dict):
        raise ValueError("Invalid quick grade data.")
    possible = {str(q["question"]): float(q["possible_points"]) for q in questions}
    for key, item in entries.items():
        if not isinstance(item, dict):
            raise ValueError("Invalid quick grade entry.")
        revision = item.get("revision")
        if not revision or not isinstance(revision, str):
            raise ValueError("Quick grade is missing its edit identifier.")
        if acknowledged.get(key, {}).get("revision") == revision:
            continue
        page, student, question, points = (
            item.get("page"), item.get("student"), item.get("question"), item.get("score")
        )
        if (type(page) is not int or page not in result or not student
            or assignments.get(page) != student or question not in possible):
            raise ValueError("A quick grade no longer matches its student or question. Review the page before saving.")
        if (not isinstance(points, Real) or isinstance(points, bool)
            or not isfinite(points) or points < 0 or points > possible[question]):
            raise ValueError("A quick grade is outside the allowed range.")
        result[page][question] = float(points)
    return result


def verify_saved_scores(header: list[str], expected: list[list[object]], readback: list[list[object]]) -> None:
    """Reject a successful-looking write if the actual worksheet disagrees."""
    positions = {name: i for i, name in enumerate(header)}
    keys = ("student", "exit_ticket", "question")
    def cell(row, name):
        i = positions[name]
        return row[i] if i < len(row) else ""
    def identity(row):
        return tuple(str(cell(row, col)) for col in keys)
    actual = {identity(row): cell(row, "awarded_points") for row in readback}
    def equal(a, b):
        if str(a) == str(b):
            return True
        try:
            return float(a) == float(b)
        except (TypeError, ValueError):
            return False
    missing_or_wrong = sum(
        identity(row) not in actual or not equal(cell(row, "awarded_points"), actual[identity(row)])
        for row in expected
    )
    if missing_or_wrong:
        raise ValueError(f"Spreadsheet read-back could not confirm {missing_or_wrong} score row(s). Your entries remain available; retry Save.")
