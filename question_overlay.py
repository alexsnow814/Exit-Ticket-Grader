"""Question-region hints for the quick, unsaved batch-grading overlay.

The original student PDF remains the source image. Coordinates are normalized
against the reference PDF so the same region works at different render sizes.
When a region cannot be identified safely, show the full page rather than a
possibly wrong question.
"""

from __future__ import annotations

import re


# Measured on the original exit-ticket pages. These also cover questions whose
# printed label differs from the grading-sheet label (Regular/Honors).
KNOWN_BOXES = {
    ("2.22", "1"): (38, 113, 309, 265),
    ("2.22", "2"): (306, 113, 578, 265),
    ("2.22", "3"): (38, 264, 309, 412),
    ("2.22", "4"): (306, 264, 578, 412),
    ("2.22", "Regular 5"): (38, 411, 309, 631),
    ("2.23", "Regular 8"): (36, 140, 309, 357),
    ("2.23", "Honors 6"): (305, 140, 577, 357),
    ("2.24", "Regular 6"): (36, 115, 309, 337),
    ("2.24", "Regular 7"): (304, 115, 577, 337),
    ("2.25", "16"): (54, 92, 558, 475),
    ("2.25", "17"): (54, 452, 558, 778),
    ("2.26", "9"): (47, 120, 309, 252),
    ("2.26", "10"): (303, 120, 565, 252),
    ("2.26", "11"): (47, 249, 309, 394),
    ("2.26", "12"): (303, 249, 565, 394),
    ("2.26", "13"): (47, 391, 309, 604),
    ("2.26", "Regular 14"): (303, 391, 565, 604),
    ("2.26", "Regular 15"): (47, 600, 309, 784),
    ("2.26", "Honors 15"): (303, 600, 565, 784),
    ("2.27", "Regular Communication Task"): (65, 90, 605, 782),
    ("2.27", "Honors Communication Task"): (65, 90, 605, 782),
    ("2.28", "H1"): (39, 75, 573, 380),
    ("2.28", "H2"): (39, 378, 573, 778),
    # The graph is shared by both numbered questions on this ticket.
    ("4.5", "1"): (36, 100, 576, 570),
    ("4.5", "2"): (36, 100, 576, 570),
}


def _normalized(box, width, height):
    return [
        round(max(0, min(1, value / dimension)), 5)
        for value, dimension in zip(box, (width, height, width, height))
    ]


def question_boxes(pdf_bytes: bytes | None, ticket_name: str, question_ids: list[str]):
    """Return normalized boxes plus whether each box is a verified crop."""
    import fitz

    lesson = re.match(r"\s*(\d+\.\d+)", ticket_name)
    lesson = lesson.group(1) if lesson else ""
    page = None
    document = None
    if pdf_bytes:
        document = fitz.open(stream=pdf_bytes, filetype="pdf")
        page = document[0] if len(document) else None
    width = page.rect.width if page else 612
    height = page.rect.height if page else 792
    boxes = {}
    try:
        words = page.get_text("words") if page else []
        drawings = page.get_drawings() if page else []
        candidates = []
        for drawing in drawings:
            rect = drawing["rect"]
            if 100 < rect.width < width * .96 and 60 < rect.height < height * .85:
                candidates.append(rect)

        for question_id in question_ids:
            known = KNOWN_BOXES.get((lesson, question_id))
            if known:
                boxes[question_id] = {"box": _normalized(known, 612, 792), "cropped": True}
                continue
            label = re.sub(r"^(?:Regular|Honors)\s+", "", question_id).strip()
            label_words = [
                word for word in words
                if word[4].strip().rstrip(".):") == label
                and 45 < word[1] < height - 25
            ]
            if not label_words:
                boxes[question_id] = {"box": [0, 0, 1, 1], "cropped": False}
                continue
            marker = label_words[0]
            enclosing = [
                rect for rect in candidates
                if rect.contains(fitz.Point(marker[0], marker[1]))
            ]
            if enclosing:
                rect = min(enclosing, key=lambda item: item.width * item.height)
                box = (rect.x0 - 4, rect.y0 - 4, rect.x1 + 4, rect.y1 + 4)
                boxes[question_id] = {"box": _normalized(box, width, height), "cropped": True}
            else:
                # A numbered label without a distinct border is insufficient
                # to infer the extent of the question and its shared diagram.
                boxes[question_id] = {"box": [0, 0, 1, 1], "cropped": False}
    finally:
        if document:
            document.close()
    return boxes
