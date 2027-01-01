"""Filtering and narrow writes for Unit summary batch grading."""

from grader import grade_count


def missing_review_pages(
    pages, assignments, grades, expected_students, required, *,
    include_missing_uploads=False,
):
    """Only unfinished, in-scope scans (plus optional missing placeholders)."""
    expected = set(expected_students)
    return [
        page for page in pages
        if (page >= 0 or include_missing_uploads)
        and (assignments.get(page) is None and page >= 0
             or assignments.get(page) in expected
             and grade_count(grades, assignments[page], required) < len(required))
    ]


def changed_score_rows(rows, saved_grades, staged_grades):
    """Keep only explicitly changed question values in a filtered batch."""
    return [
        row for row in rows
        if saved_grades.get(row[0], {}).get(str(row[4]))
        != staged_grades.get(row[0], {}).get(str(row[4]))
    ]
