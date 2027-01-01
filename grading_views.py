"""Shared completeness and navigation rules for the grader's three views."""

from __future__ import annotations

import pandas as pd

from grader import (
    MANUAL_QUESTION, assignment_key, grade_count, lesson_number,
    question_is_mapped,
)


def unit_number(name: str) -> str | None:
    lesson = lesson_number(name)
    return lesson.split(".", 1)[0] if lesson else None


def lesson_sort_key(name: str) -> tuple[int, int, str]:
    lesson = lesson_number(name)
    if lesson:
        unit, number = lesson.split(".", 1)
        return int(unit), int(number), name.casefold()
    return 999999, 999999, name.casefold()


def required_questions(questions: pd.DataFrame, *, native_only: bool = False) -> list[str]:
    if questions.empty:
        return [MANUAL_QUESTION]
    rows = questions.to_dict("records")
    if native_only:
        rows = [row for row in rows if not question_is_mapped(row)]
    return list(dict.fromkeys(str(row["question"]) for row in rows))


def completion_lists(
    grades: dict[str, dict[str, float]],
    students: list[str],
    required: list[str],
) -> tuple[list[str], list[str]]:
    """A valid zero is graded; even one missing question leaves work to grade."""
    if not required:
        return sorted(students), []
    graded = sorted(
        student for student in students
        if grade_count(grades, student, required) == len(required)
    )
    missing = sorted(student for student in students if student not in set(graded))
    return graded, missing


def completion_status(
    grades: dict[str, dict[str, float]],
    students: list[str],
    required: list[str],
    uploaded_students: set[str],
) -> tuple[list[str], list[str], list[str]]:
    """Separate uploaded work awaiting a grade from work with no assigned page."""
    uploaded = sorted(set(students) & uploaded_students)
    graded, still_to_grade = completion_lists(grades, uploaded, required)
    missing = sorted(set(students) - uploaded_students)
    return graded, still_to_grade, missing


def indexed_pages(scans: list[dict], matches_by_scan: dict[str, list]) -> list[tuple[int, int, str | None]]:
    """Return scan/page/student entries in lesson and physical page order."""
    entries = []
    for scan_index, scan in enumerate(scans):
        for match in matches_by_scan.get(scan["id"], []):
            entries.append((scan_index, match.page_index, match.student))
    return entries


def planned_batches(
    scans: list[dict], questions: pd.DataFrame, schedule: pd.DataFrame,
    answer_keys: list[dict],
) -> list[dict]:
    """Include scheduled tickets before any student PDF has been uploaded."""
    by_key = {assignment_key(scan["name"]): scan for scan in scans}
    configured: dict[str, list[str]] = {}
    if "exit_ticket" in questions.columns:
        for name in questions["exit_ticket"].dropna().astype(str):
            if lesson_number(name):
                configured.setdefault(lesson_number(name), []).append(name)
    for item in answer_keys:
        name = str(item["name"]).removesuffix(".pdf")
        name = name.replace(" Answer Key", "")
        if lesson_number(name):
            configured.setdefault(lesson_number(name), []).append(name)
    if "lesson" in schedule.columns:
        for lesson in schedule["lesson"].dropna().astype(str):
            number = lesson_number(lesson)
            if not number:
                continue
            # A scheduled lesson with no scan or question map still gets a
            # manual-total grading page. Side-specific keys take precedence.
            names = configured.get(number) or [
                scan["name"] for scan in scans
                if lesson_number(scan["name"]) == number
            ] or [f"{number} Exit Ticket"]
            sided = [name for name in names if " side" in assignment_key(name)]
            if sided:
                names = sided
            for name in names:
                key = assignment_key(name)
                if key not in by_key:
                    by_key[key] = {
                        "id": f"planned:{key}", "name": name,
                        "files": (), "file_names": (), "virtual": True,
                    }
    return sorted(by_key.values(), key=lambda scan: lesson_sort_key(scan["name"]))
