from __future__ import annotations

import base64
import json
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from google.oauth2.service_account import Credentials
from google.auth.transport.requests import AuthorizedSession
import gspread
from drive_batches import PDF_MIME, combine_pdfs, list_batches, list_children
from grading_views import (
    completion_lists, indexed_pages, lesson_sort_key, planned_batches,
    required_questions, unit_number,
)

from missing_review import missing_review_pages, changed_score_rows

from grader import (
    MANUAL_QUESTION,
    SCORE_COLUMNS,
    assignment_key,
    build_manual_score_rows,
    build_score_rows,
    date_for_assignment,
    find_student,
    grade_count,
    grades_for_assignment,
    identify_pages,
    lesson_number,
    mapped_score_keys,
    merge_score_rows,
    question_score_ticket,
    questions_for_assignment,
    render_page,
)
from scan_index import (
    INDEX_HEADERS, INDEX_SHEET, file_is_complete, indexed_prefix,
    parse_index, rows_for_pages,
)
from question_overlay import question_boxes
from quick_grade_persistence import apply_quick_grade_draft, verify_saved_scores

quick_grade_component = components.declare_component(
    "quick_grade_bridge", path=str(Path(__file__).with_name("quick_grade_component"))
)


SPREADSHEET_ID = "1w6iWAYavC3UWK8iuazZFm_KkYla-qAbhOWe7nPfMzSo"
NON_TEST_PRACTICE_LESSONS = frozenset({"2.10"})
SKIPPED_SCAN_PAGE = "__SKIP__"


def is_gradable_ticket(name: str) -> bool:
    """Keep practice-only lessons out of every grading view."""
    return lesson_number(name) not in NON_TEST_PRACTICE_LESSONS


INCOMING_FOLDER_ID = "1Bf3kacbRX7UP5xmR8mahiTU2fTFa9mh6"
ANSWER_KEY_FOLDER_ID = "1kpaqfrxtGRsk0yBmpy31MGWwyOqaaWx6"
SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive.readonly",
]

# Verified from the handwriting on otherwise unlabeled Extra pages. These
# entries remain useful until a teacher saves their page assignments to the
# persistent scan index; they do not infer identity from page position alone
# when a different PDF version is uploaded.
VERIFIED_UNLABELED_PAGES = {
    ("16AsBwKMjMBiBzXoPRH1miCLuwxD7LwXQ", "2026-09-13T22:59:22.562Z", 16): "Ivanna Santos",
    ("16AsBwKMjMBiBzXoPRH1miCLuwxD7LwXQ", "2026-09-13T22:59:22.562Z", 38): "Melany Munera",
    ("10LA1xMIKMKB0-poEB_Zk2wQj5FhIBxnM", "2026-09-13T22:59:27.099Z", 32): "Ivanna Santos",
    ("1Po7f8BWMcxBLYvDgbHBofuzGRCzr01G7", "2026-09-13T22:59:33.938Z", 4): "Ivanna Santos",
    ("1d85uAUFNbJ-eCvq7kqMjFiOzYFzJ8qtR", "2026-09-17T18:37:41.486Z", 20): "Eduardo Bento Pereira",
    ("1d85uAUFNbJ-eCvq7kqMjFiOzYFzJ8qtR", "2026-09-17T18:37:41.486Z", 22): "Livia Bento Pereira",
}


def completion_status(grades, students, required, uploaded_students):
    """Count uploaded but ungraded pages separately from missing uploads."""
    uploaded = sorted(set(students) & uploaded_students)
    graded, still_to_grade = completion_lists(grades, uploaded, required)
    missing = sorted(set(students) - uploaded_students)
    return graded, still_to_grade, missing


def placeholder_index(student: str, all_students: list[str]) -> int:
    """Stable, non-PDF page index for a student who has no uploaded page."""
    return -all_students.index(student) - 1


def is_uploaded_page(index: int) -> bool:
    return index >= 0


def reconcile_placeholder_pages(
    page_students: dict[int, str | None], expected_students: list[str],
    all_students: list[str],
) -> dict[int, str | None]:
    """Give one virtual page only to students without a real assigned page."""
    actual = {
        index: student for index, student in page_students.items()
        if is_uploaded_page(index)
    }
    uploaded = {student for student in actual.values() if student}
    actual.update({
        placeholder_index(student, all_students): student
        for student in expected_students if student not in uploaded
    })
    return actual


def show_missing_work_page() -> None:
    st.markdown(
        '<div class="missing-work-page">This student’s work has not been uploaded yet.</div>',
        unsafe_allow_html=True,
    )


st.set_page_config(page_title="Exit Ticket Grader", page_icon="📝", layout="wide")

st.markdown(
    """
    <style>
    .hold-zoom {
        width: 100%;
        overflow: visible;
        position: relative;
        z-index: 1;
        border: 1px solid rgba(128, 128, 128, 0.25);
        border-radius: 0.45rem;
        background: white;
        cursor: zoom-in;
        touch-action: manipulation;
        -webkit-touch-callout: none;
        user-select: none;
    }
    .hold-zoom img {
        display: block;
        width: 100%;
        height: auto;
        transition: transform 120ms ease-out;
        transform-origin: center center;
        -webkit-user-drag: none;
    }
    .hold-zoom:active img,
    .hold-zoom img:active {
        transform: scale(1.5);
        transform-origin: top left;
        box-shadow: 0 0.5rem 1.5rem rgba(0, 0, 0, 0.3);
    }
    .hold-zoom:active {
        z-index: 1000;
    }
    .hold-zoom-hint {
        margin-top: 0.2rem;
        color: rgba(128, 128, 128, 0.9);
        font-size: 0.72rem;
        text-align: center;
    }
    [class*="st-key-answer_key_preview_"] img {
        cursor: zoom-in;
        border: 1px solid rgba(128, 128, 128, 0.25);
        border-radius: 0.45rem;
        background: white;
        touch-action: manipulation;
        transition: transform 120ms ease-out;
    }
    [class*="st-key-answer_key_preview_"]:has(img:active) {
        position: relative;
        z-index: 1000;
    }
    [class*="st-key-answer_key_preview_"] img:active {
        transform: scale(1.5);
        transform-origin: top left;
        box-shadow: 0 0.5rem 1.5rem rgba(0, 0, 0, 0.3);
    }
    .missing-work-page {
        min-height: 28rem;
        display: flex;
        align-items: center;
        justify-content: center;
        text-align: center;
        border: 1px solid rgba(128, 128, 128, 0.3);
        border-radius: 0.45rem;
        background: white;
        color: #4b5563;
        font-size: 1.1rem;
        padding: 2rem;
    }
    @media (max-width: 640px) {
        .block-container {
            padding-left: 0.65rem;
            padding-right: 0.65rem;
        }
        [class*="st-key-grading_workspace"],
        [class*="st-key-grading_workspace"] div[data-testid="stVerticalBlock"],
        [class*="st-key-grading_workspace"] div[data-testid="stColumn"] {
            overflow: visible !important;
        }
        [class*="st-key-grading_workspace"] div[data-testid="stHorizontalBlock"] {
            display: flex !important;
            flex-direction: row !important;
            flex-wrap: nowrap !important;
            align-items: flex-start !important;
            gap: 0.35rem !important;
        }
        [class*="st-key-grading_workspace"] div[data-testid="stColumn"]:nth-child(1) {
            flex: 2 1 0 !important;
            width: 66.6667% !important;
            min-width: 0 !important;
            position: relative !important;
            z-index: 2 !important;
        }
        [class*="st-key-grading_workspace"] div[data-testid="stColumn"]:nth-child(2) {
            flex: 1 1 0 !important;
            width: 33.3333% !important;
            min-width: 0 !important;
            position: relative !important;
            z-index: 1 !important;
        }
        div[data-testid="stNumberInput"] label p {
            font-size: 0.82rem;
        }
        [class*="st-key-grading_workspace"] div[data-testid="stNumberInput"] input {
            min-width: 0 !important;
            padding-left: 0.35rem !important;
            padding-right: 0.35rem !important;
        }
        [class*="st-key-grading_workspace"] button[data-testid="stNumberInputStepDown"],
        [class*="st-key-grading_workspace"] button[data-testid="stNumberInputStepUp"] {
            display: none !important;
        }
        .st-key-save_status_row div[data-testid="stColumn"] {
            flex: 1 1 0 !important;
            width: 50% !important;
            min-width: 0 !important;
        }
        .st-key-save_status_row p {
            font-size: 0.72rem;
        }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def google_clients():
    credentials = Credentials.from_service_account_info(
        st.secrets["gcp_service_account"], scopes=SCOPES
    )
    sheets = gspread.authorize(credentials).open_by_key(SPREADSHEET_ID)
    drive = AuthorizedSession(credentials)
    return sheets, drive


def list_pdfs(folder_id: str):
    """Return the current PDF inventory directly from Drive.

    This deliberately is not cached. New scans are commonly uploaded while the
    grader is already open, and a cached folder listing can leave the dropdown
    showing an older inventory even after a Streamlit rerun.
    """
    _, drive = google_clients()
    return [item for item in list_children(drive, folder_id) if item['mimeType'] == PDF_MIME]


@st.cache_data(ttl=300, max_entries=2, show_spinner=False)
def download_file(file_id: str, revision: str = "", size: str = "") -> bytes:
    return fetch_file(file_id)


def fetch_file(file_id: str) -> bytes:
    _, drive = google_clients()
    response = drive.get(
        f"https://www.googleapis.com/drive/v3/files/{file_id}",
        params={"alt": "media"},
    )
    response.raise_for_status()
    return response.content


@st.cache_data(max_entries=2, show_spinner="Loading PDFs in this exit-ticket folder…")
def download_batch(files: tuple[tuple[str, str, str], ...]) -> bytes:
    return combine_pdfs([download_file(file_id, revision, size) for file_id, revision, size in files])


@st.cache_data(ttl=60)
def load_sheet(name: str) -> pd.DataFrame:
    sheets, _ = google_clients()
    worksheet = sheets.worksheet(name)
    if name == "exit_ticket_dates":
        # Lesson identifiers such as 1.10 must remain text. get_all_records()
        # reads that displayed value as the number 1.1, which prevents the
        # uploaded 1.10 PDF from matching its scheduled date.
        values = worksheet.get_all_values(value_render_option="FORMATTED_VALUE")
        if not values:
            return pd.DataFrame()
        return pd.DataFrame(values[1:], columns=values[0])
    return pd.DataFrame(worksheet.get_all_records())


OCR_PAGES_PER_RUN = 4


@st.cache_data(show_spinner=False)
def file_page_count(file_id: str, revision: str, size: str) -> int:
    return pdf_page_count(download_file(file_id, revision, size))


@st.cache_data(show_spinner=False)
def identify_file_chunk(file_id: str, revision: str, size: str,
                        start_page: int, stop_page: int,
                        students: tuple[str, ...]):
    """OCR a small page range so a large PDF cannot monopolize one run."""
    return identify_pages(
        download_file(file_id, revision, size), list(students), start_page, stop_page
    )


def scan_index_worksheet():
    """Create the app's index tab with its existing Sheets credentials."""
    sheets, _ = google_clients()
    created = False
    try:
        worksheet = sheets.worksheet(INDEX_SHEET)
    except gspread.exceptions.WorksheetNotFound:
        try:
            worksheet = sheets.add_worksheet(
                title=INDEX_SHEET, rows=1000, cols=len(INDEX_HEADERS)
            )
            created = True
        except gspread.exceptions.APIError:
            # Another session may have created the tab at the same moment.
            worksheet = sheets.worksheet(INDEX_SHEET)
    if created:
        worksheet.update(
            range_name="A1:I1", values=[INDEX_HEADERS], value_input_option="RAW"
        )
        worksheet.freeze(rows=1)
    else:
        if worksheet.col_count < len(INDEX_HEADERS):
            worksheet.resize(cols=len(INDEX_HEADERS))
        if worksheet.acell("I1").value != INDEX_HEADERS[8]:
            worksheet.update(range_name="I1", values=[[INDEX_HEADERS[8]]], value_input_option="RAW")
    return worksheet


@st.cache_data(ttl=60, show_spinner=False)
def load_persistent_scan_index():
    """One sheet read replaces replaying all OCR chunks in a new session."""
    return parse_index(scan_index_worksheet().get_all_values())


def save_index_chunk(ticket_name, pdf_name, version, page_count, matches):
    """Write several OCR chunks in one Sheets request to stay under quota."""
    worksheet = scan_index_worksheet()
    worksheet.append_rows(
        rows_for_pages(ticket_name, pdf_name, version, page_count, matches),
        value_input_option="RAW",
    )
    load_persistent_scan_index.clear()


def save_page_assignments(scan: dict, page_students: dict[int, str | None]) -> None:
    """Persist only explicitly corrected names, including intentional skips."""
    worksheet = scan_index_worksheet()
    values = worksheet.get_all_values()
    parsed = parse_index(values)
    changes = []
    offset = 0
    for version in scan["files"]:
        pages = indexed_prefix(parsed, version)
        if not pages:
            continue
        for page in pages:
            global_page = offset + page.page_index
            if global_page not in page_students:
                continue
            assigned = page_students[global_page] or SKIPPED_SCAN_PAGE
            if assigned == page.assigned_student:
                continue
            for row_number, row in reversed(list(enumerate(values[1:], start=2))):
                if (len(row) > 5 and tuple(row[2:5]) == version
                        and row[5] == str(page.page_index + 1)):
                    changes.append({"range": f"I{row_number}", "values": [[assigned]]})
                    break
        offset += len(pages)
    if changes:
        worksheet.batch_update(changes, value_input_option="RAW")
        load_persistent_scan_index.clear()


def indexed_batch_matches(scan: dict, students: tuple[str, ...], file_index=None):
    from grader import PageMatch

    matches = []
    offset = 0
    if file_index is None:
        file_index = st.session_state.get("file_name_index", {})
    for (file_id, revision, size), pdf_name in zip(scan["files"], scan["file_names"]):
        version = (file_id, revision, size)
        file_matches = file_index[version]
        for match in file_matches:
            text = getattr(match, "header_text", None)
            if text is None:
                text = match.ocr_text
            assigned = getattr(match, "assigned_student", "")
            verified = VERIFIED_UNLABELED_PAGES.get(
                (file_id, revision, match.page_index + 1), ""
            )
            if not verified and pdf_name.startswith("Wilson "):
                verified = next(
                    (name for name in students if name.startswith("Wilson ") and name.endswith("Chacon Garcia")), ""
                )
            student, confidence = (
                (None, 100) if assigned == SKIPPED_SCAN_PAGE
                else (assigned, 100) if assigned in students
                else (verified, 100) if verified in students
                else find_student(text, list(students))
            )
            matches.append(PageMatch(
                offset + match.page_index, student, confidence, text,
            ))
        offset += len(file_matches)
    return matches


def prepare_scan_index(scans_to_prepare: list[dict], students: tuple[str, ...]):
    """Use the sheet index; backfill at most four missing pages per rerun."""
    virtual = {scan["id"]: [] for scan in scans_to_prepare if not scan["files"]}
    scans_to_prepare = [scan for scan in scans_to_prepare if scan["files"]]
    if not scans_to_prepare:
        st.session_state.setdefault("scan_name_index", {}).update(virtual)
        return virtual
    try:
        persistent = load_persistent_scan_index()
    except (gspread.exceptions.APIError, gspread.exceptions.WorksheetNotFound, ValueError) as exc:
        st.warning(f"The scan index is unavailable; using temporary scan memory. Detail: {exc}")
        persistent = None
    if persistent is not None:
        indexed = {}
        pending = st.session_state.setdefault("unwritten_scan_pages", {})
        for scan_number, scan in enumerate(scans_to_prepare, start=1):
            for version, pdf_name in zip(scan["files"], scan["file_names"]):
                if file_is_complete(persistent, version):
                    pending.pop(version, None)
                    continue
                file_id, revision, size = version
                stored = indexed_prefix(persistent, version)
                unwritten = [
                    match for match in pending.get(version, [])
                    if match.page_index >= len(stored)
                ]
                completed = [*stored, *unwritten]
                total_pages = stored[0].page_count if stored else file_page_count(
                    file_id, revision, size
                )
                stop_page = min(total_pages, len(completed) + OCR_PAGES_PER_RUN)
                st.progress(
                    len(completed) / total_pages,
                    text=(f"Reading {scan['name']}: pages {len(completed) + 1}–"
                          f"{stop_page} of {total_pages} "
                          f"(folder {scan_number} of {len(scans_to_prepare)})"),
                )
                with st.spinner("Reading student names from these pages…"):
                    next_pages = identify_file_chunk(
                        file_id, revision, size, len(completed), stop_page,
                        students,
                    )
                    pending[version] = [*unwritten, *next_pages]
                    st.session_state.unwritten_scan_pages = pending
                    if len(pending[version]) >= 16 or stop_page == total_pages:
                        save_index_chunk(
                            scan["name"], pdf_name, version, total_pages,
                            pending[version],
                        )
                        pending.pop(version, None)
                        st.session_state.unwritten_scan_pages = pending
                st.rerun()
            file_index = {
                version: indexed_prefix(persistent, version)
                for version in scan["files"]
            }
            indexed[scan["id"]] = indexed_batch_matches(
                scan, students, file_index
            )
        indexed.update(virtual)
        st.session_state.scan_name_index = indexed
        return indexed

    # A Sheets setup/access problem must not make existing grading unusable.
    indexed = st.session_state.setdefault("scan_name_index", {})
    file_index = st.session_state.setdefault("file_name_index", {})
    for scan_number, scan in enumerate(scans_to_prepare, start=1):
        if scan["id"] in indexed:
            continue
        for version in scan["files"]:
            file_id, revision, size = version
            total_pages = file_page_count(file_id, revision, size)
            completed = file_index.get(version, [])
            if len(completed) < total_pages:
                stop_page = min(total_pages, len(completed) + OCR_PAGES_PER_RUN)
                st.progress(
                    len(completed) / total_pages,
                    text=(f"Reading {scan['name']}: pages {len(completed) + 1}–"
                          f"{stop_page} of {total_pages} "
                          f"(folder {scan_number} of {len(scans_to_prepare)})"),
                )
                with st.spinner("Reading student names from these pages…"):
                    next_pages = identify_file_chunk(
                        file_id, revision, size, len(completed), stop_page,
                        students,
                    )
                    file_index[version] = [*completed, *next_pages]
                    st.session_state.file_name_index = file_index
                st.rerun()
        indexed[scan["id"]] = indexed_batch_matches(scan, students)
        st.session_state.scan_name_index = indexed
        if scan_number < len(scans_to_prepare):
            st.rerun()
    result = {scan["id"]: indexed[scan["id"]] for scan in scans_to_prepare}
    result.update(virtual)
    indexed.update(virtual)
    return result


def save_rows(
    rows: list[list[object]],
    update_existing_only: set[tuple[str, str, str]] | None = None,
):
    sheets, _ = google_clients()
    worksheet = sheets.worksheet("exit_ticket_scores")
    current = worksheet.get_all_values()
    header = current[0] if current else SCORE_COLUMNS
    data = [row + [""] * (len(header) - len(row)) for row in current[1:]] if current else []
    header_map = {name: index for index, name in enumerate(header)}
    if not set(SCORE_COLUMNS).issubset(header_map):
        raise ValueError("exit_ticket_scores has unexpected column headings")

    before = [row.copy() for row in data]
    data = merge_score_rows(header, data, rows, update_existing_only)

    def same_cells(left, right):
        for old, new in zip(left, right):
            if str(old) == str(new):
                continue
            try:
                if float(old) == float(new):
                    continue
            except (TypeError, ValueError):
                pass
            return False
        return True

    changes = [
        {
            "range": f"A{index + 2}:{gspread.utils.rowcol_to_a1(index + 2, len(header))}",
            "values": [row],
        }
        for index, row in enumerate(data[:len(before)])
        if not same_cells(before[index], row)
    ]
    if changes:
        worksheet.batch_update(changes, value_input_option="USER_ENTERED")
    if len(data) > len(before):
        worksheet.append_rows(data[len(before):], value_input_option="USER_ENTERED")
    if changes or len(data) > len(before):
        load_sheet.clear()
    # A successful API response isn't enough: confirm the actual stored
    # question values before marking the work as saved.
    actual = worksheet.get_all_values()
    if not actual or actual[0] != header:
        raise ValueError("The score sheet changed during the save. Please retry.")
    expected = [
        [dict(zip(SCORE_COLUMNS, row)).get(column, "") for column in header]
        for row in rows
    ]
    verify_saved_scores(header, expected, actual[1:])


def pdf_page_count(pdf_bytes: bytes) -> int:
    import fitz

    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    count = document.page_count
    document.close()
    return count


@st.cache_data(max_entries=128, show_spinner=False)
def cached_render_page(pdf_bytes: bytes, page_index: int) -> bytes:
    """Avoid rerendering a page when the teacher revisits it or submits Save."""
    return render_page(pdf_bytes, page_index)


def show_zoomable_page(png_bytes: bytes):
    """Show a page that enlarges only while it is pressed or clicked."""
    encoded = base64.b64encode(png_bytes).decode("ascii")
    st.markdown(
        f"""
        <div class="hold-zoom" title="Press and hold to magnify"
             ontouchstart="">
            <img src="data:image/png;base64,{encoded}"
                 alt="PDF page" draggable="false">
        </div>
        <div class="hold-zoom-hint">Press and hold the page to magnify</div>
        """,
        unsafe_allow_html=True,
    )


def show_student_document(
    scan_bytes: bytes | None, page_index: int,
    key_bytes: bytes | None, key_page_count: int,
) -> None:
    uploaded = scan_bytes is not None and is_uploaded_page(page_index)

    def show_work():
        if uploaded:
            show_zoomable_page(cached_render_page(scan_bytes, page_index))
        else:
            show_missing_work_page()

    if not key_bytes or not key_page_count:
        show_work()
        return

    work_tab, key_tab = st.tabs(
        ["Student work", "Answer key"],
        default="Student work" if uploaded else "Answer key",
    )
    with work_tab:
        show_work()
    with key_tab:
        key_index = min(page_index, key_page_count - 1) if uploaded else 0
        # Streamlit serves identical key images from a shared media URL instead
        # of embedding the same full-size PNG in every student's card.
        with st.container(key=f"answer_key_preview_{page_index}"):
            st.image(cached_render_page(key_bytes, key_index), width="stretch")
            st.markdown(
                '<div class="hold-zoom-hint">Press and hold the page to magnify</div>',
                unsafe_allow_html=True,
            )


def enable_mobile_grade_inputs():
    """Make grade fields replace-on-type and request a decimal phone keypad."""
    components.html(
        """
        <script>
        const doc = window.parent.document;

        function enhanceGradeInputs() {
          const inputs = doc.querySelectorAll(
            '[class*="st-key-grading_workspace"] div[data-testid="stNumberInput"] input'
          );

          inputs.forEach((input) => {
            input.setAttribute('inputmode', 'decimal');
            input.inputMode = 'decimal';
            input.setAttribute('enterkeyhint', 'done');

            if (input.dataset.gradeInputEnhanced === 'true') return;
            input.dataset.gradeInputEnhanced = 'true';

            const selectCurrentValue = () => {
              window.setTimeout(() => {
                input.focus();
                input.select();
              }, 0);
            };

            input.addEventListener('focus', selectCurrentValue);
            input.addEventListener('touchstart', () => {
              input.setAttribute('inputmode', 'decimal');
              input.inputMode = 'decimal';
            }, {passive: true});
            input.addEventListener('pointerup', (event) => {
              event.preventDefault();
              selectCurrentValue();
            });
          });
        }

        enhanceGradeInputs();
        const observer = new MutationObserver(enhanceGradeInputs);
        observer.observe(doc.body, {childList: true, subtree: true});
        </script>
        """,
        height=0,
    )


def resolve_duplicate_pages_before_grading(
    scan, scan_bytes, roster_scope, expected_students, all_students
):
    """Require correction before exposing grade inputs that could be ambiguous."""
    current = st.session_state.page_students
    expected = set(expected_students)

    def duplicate_groups(assignments):
        groups = {}
        for index, student in assignments.items():
            if is_uploaded_page(index) and student in expected:
                groups.setdefault(student, []).append(index)
        return {student: sorted(pages) for student, pages in groups.items()
                if len(pages) > 1}

    duplicates = duplicate_groups(current)
    if not duplicates:
        return

    st.error(
        "Resolve duplicate student names before grading. Two or more scanned "
        "pages were matched to the same student. This prevents grades from "
        "being rejected after you enter them."
    )
    proposed = dict(current)
    options = ["— Unmatched / skip —", *expected_students]
    with st.form(
        key=f"resolve_duplicate_pages_{scan['id']}_{roster_scope}",
        clear_on_submit=False, enter_to_submit=False,
    ):
        for student, pages in sorted(duplicates.items()):
            st.markdown(f"**{student}: scanned pages " +
                        ", ".join(str(page + 1) for page in pages) + "**")
            for page in pages:
                st.caption(f"Scanned page {page + 1}")
                if scan_bytes is not None:
                    show_zoomable_page(cached_render_page(scan_bytes, page))
                selected = st.selectbox(
                    "Student on this page", options,
                    index=options.index(student),
                    key=f"resolve_duplicate_{scan['id']}_{roster_scope}_{page}",
                )
                proposed[page] = None if selected == options[0] else selected
        submitted = st.form_submit_button(
            "Save corrected names and continue grading", type="primary"
        )
    if submitted:
        remaining = duplicate_groups(proposed)
        if remaining:
            st.error("Still assigned to multiple pages: " + ", ".join(sorted(remaining)))
        else:
            try:
                save_page_assignments(scan, {
                    page: name for page, name in proposed.items()
                    if current.get(page) != name and is_uploaded_page(page)
                })
            except Exception as exc:
                st.error("The corrected names could not be saved. Try again.")
                st.caption(f"Connection detail: {exc}")
            else:
                overrides = st.session_state.setdefault("page_assignment_overrides", {})
                for page, name in proposed.items():
                    if current.get(page) != name:
                        overrides[(scan["id"], page)] = name
                corrected = reconcile_placeholder_pages(
                    proposed, expected_students, all_students
                )
                st.session_state.page_students = corrected
                st.session_state.visible_page_indices = [
                    page for page in sorted(corrected)
                    if is_uploaded_page(page)
                    and (roster_scope == "All students"
                         or corrected[page] is None or corrected[page] in expected)
                ] + [
                    placeholder_index(student, all_students)
                    for student in expected_students
                    if placeholder_index(student, all_students) in corrected
                ]
                st.session_state.page_position = 0
                st.rerun()
    st.stop()


def initialize_batch(
    scan,
    roster_scope,
    all_students,
    expected_students,
    questions,
    manual_grading,
    existing_scores,
):
    matches = st.session_state["scan_name_index"].get(scan["id"], [])
    st.session_state.batch_key = (scan["id"], roster_scope)
    st.session_state.page_position = 0
    st.session_state.page_students = {
        match.page_index: match.student for match in matches
    }
    overrides = st.session_state.get("page_assignment_overrides", {})
    for page_index in st.session_state.page_students:
        key = (scan["id"], page_index)
        if key in overrides:
            st.session_state.page_students[page_index] = overrides[key]
    st.session_state.page_students = reconcile_placeholder_pages(
        st.session_state.page_students, expected_students, all_students,
    )
    uploaded_students = {
        student for index, student in st.session_state.page_students.items()
        if is_uploaded_page(index) and student
    }
    st.session_state.page_confidence = {
        match.page_index: match.confidence for match in matches
    }
    saved_grades = grades_for_assignment(
        existing_scores, scan["name"], None if manual_grading else questions
    )
    st.session_state.grades = {
        student: dict(student_grades)
        for student, student_grades in saved_grades.items()
    }
    st.session_state.saved_grades = {
        student: dict(student_grades)
        for student, student_grades in saved_grades.items()
    }
    st.session_state.matches = matches
    st.session_state.questions = questions.to_dict("records")
    st.session_state.manual_grading = manual_grading
    st.session_state.manual_possible_points = 5.0
    st.session_state.expected_students = expected_students
    if roster_scope == "All students":
        st.session_state.visible_page_indices = [
            match.page_index for match in matches
        ]
    else:
        expected_set = set(expected_students)
        st.session_state.visible_page_indices = [
            match.page_index
            for match in matches
            # Unmatched pages may be Extra copies assigned during grading.
            if match.student is None or match.student in expected_set
        ]
    st.session_state.visible_page_indices.extend(
        placeholder_index(student, all_students)
        for student in expected_students if student not in uploaded_students
    )


BATCH_STATE_FIELDS = (
    "page_position", "page_students", "page_confidence", "grades",
    "saved_grades", "matches", "questions", "manual_grading",
    "manual_possible_points", "expected_students", "visible_page_indices",
)


def activate_batch(scan, roster_scope, all_students, expected_students,
                   questions, manual_grading, scores_df):
    target = (scan["id"], roster_scope)
    states = st.session_state.setdefault("batch_states", {})
    previous = st.session_state.get("batch_key")
    if previous and previous != target:
        states[previous] = {
            field: st.session_state.get(field) for field in BATCH_STATE_FIELDS
        }
    if previous == target:
        return
    if target in states:
        for field, value in states[target].items():
            st.session_state[field] = value
        st.session_state.batch_key = target
        return
    initialize_batch(
        scan, roster_scope, all_students, expected_students, questions,
        manual_grading, scores_df,
    )


st.title("📝 Exit Ticket Grader")
st.caption(
    "Grade scheduled exit tickets before or after scans arrive. In exit-ticket view, scroll through students and save the batch at once."
)

try:
    students_df = load_sheet("students")
    questions_df = load_sheet("exit_ticket_questions")
    exit_ticket_dates_df = load_sheet("exit_ticket_dates")
    scores_df = load_sheet("exit_ticket_scores")
    _, drive = google_clients()
    uploaded_batches = [
        scan for scan in list_batches(drive, INCOMING_FOLDER_ID)
        if is_gradable_ticket(scan["name"])
    ]
    answer_keys = [
        key for key in list_pdfs(ANSWER_KEY_FOLDER_ID)
        if is_gradable_ticket(key["name"])
    ]
    scans = [
        scan for scan in planned_batches(
            uploaded_batches, questions_df, exit_ticket_dates_df, answer_keys,
        ) if is_gradable_ticket(scan["name"])
    ]
except Exception as exc:
    st.error("Google Drive or the grading spreadsheet could not be reached.")
    st.caption(f"Connection detail: {exc}")
    st.stop()

if students_df.empty or not {"student", "period"}.issubset(students_df.columns):
    st.error("The students tab needs student and period columns.")
    st.stop()
if not scans:
    st.info("No scheduled exit tickets or uploaded PDFs were found.")
    st.stop()
if not {"lesson", "exit_ticket_date"}.issubset(exit_ticket_dates_df.columns):
    st.error("The exit_ticket_dates tab needs lesson and exit_ticket_date columns.")
    st.stop()

view_mode = st.radio(
    "View", ["By exit ticket", "By student", "Unit summary"],
    horizontal=True,
)
periods = sorted(students_df["period"].dropna().unique(), key=str)
scope_options = ["All students", *[f"Period {period}" for period in periods]]
roster_scope = st.selectbox(
    "Students to review",
    scope_options,
    help="This controls whose work appears and who receives AE when a ticket is saved.",
)
all_students = sorted(students_df["student"].dropna().astype(str).unique())
if roster_scope == "All students":
    expected_students = all_students
else:
    selected_period = roster_scope.removeprefix("Period ")
    expected_students = sorted(
        students_df.loc[
            students_df["period"].astype(str) == selected_period, "student"
        ].dropna().astype(str).unique()
    )

# Ticket view prepares only the selected folder. Student and unit views build
# their wider index in small page chunks, avoiding a long, resource-heavy run.
matches_by_scan = {}
all_pages = []
states = st.session_state.setdefault("batch_states", {})
def page_student(scan_index, page_index, detected):
    override_key = (scans[scan_index]["id"], page_index)
    overrides = st.session_state.get("page_assignment_overrides", {})
    if override_key in overrides:
        return overrides[override_key]
    if st.session_state.get("batch_key") == (scans[scan_index]["id"], roster_scope):
        return st.session_state.page_students.get(page_index)
    state = states.get((scans[scan_index]["id"], roster_scope))
    if state:
        return state["page_students"].get(page_index)
    return detected

scan_choice = None
navigation_key = None
navigation_pages = None
unit_review = view_mode == "Unit summary"
if view_mode == "By exit ticket":
    scan_choice = st.selectbox(
        "Exit ticket", range(len(scans)),
        format_func=lambda index: scans[index]["name"],
    )
    try:
        matches_by_scan = prepare_scan_index([scans[scan_choice]], tuple(all_students))
    except Exception as exc:
        st.error("Could not read names in this exit-ticket folder. Nothing was saved.")
        st.caption(str(exc))
        st.stop()
elif view_mode == "By student":
    student_choice = st.selectbox("Student", expected_students)
    try:
        matches_by_scan = prepare_scan_index(scans, tuple(all_students))
    except Exception as exc:
        st.error("Could not prepare the student-work index. Nothing was saved.")
        st.caption(str(exc))
        st.stop()
    all_pages = indexed_pages(scans, matches_by_scan)
    navigation_pages = [
        (scan_index, page_index)
        for scan_index, page_index, detected in all_pages
        if page_student(scan_index, page_index, detected) == student_choice
    ]
    navigation_pages.extend(
        (index, placeholder_index(student_choice, all_students))
        for index, scan in enumerate(scans)
        if not any(
            page_student(index, match.page_index, match.student) == student_choice
            for match in matches_by_scan.get(scan["id"], [])
        )
    )
    navigation_key = f"student_position_{roster_scope}_{student_choice}"
    if not navigation_pages:
        st.info("No scheduled exit tickets are available for this student yet.")
        st.stop()
else:
    units = sorted(
        {unit_number(item["name"]) for item in scans if unit_number(item["name"])},
        key=int,
    )
    if not units:
        st.info("No numbered exit tickets were found.")
        st.stop()
    selected_unit = st.selectbox("Unit", units, format_func=lambda unit: f"Unit {unit}")
    unit_indices = [
        index for index, item in enumerate(scans)
        if unit_number(item["name"]) == selected_unit
    ]
    summary_tickets = [(index, scans[index]["name"]) for index in unit_indices]
    summary_tickets.sort(key=lambda item: lesson_sort_key(item[1]))
    st.subheader(f"Unit {selected_unit} grading summary")
    unmatched_by_scan = {}
    summary_rows = []
    try:
        matches_by_scan = prepare_scan_index(
            [scans[index] for index in unit_indices], tuple(all_students)
        )
    except Exception as exc:
        st.error("Could not prepare the student-work index.")
        st.caption(str(exc))
        st.stop()
    summary_still = []
    summary_missing = []
    for index, ticket_name in summary_tickets:
        ticket_questions = questions_for_assignment(questions_df, ticket_name)
        manual_ticket = ticket_questions.empty
        required = required_questions(
            pd.DataFrame() if manual_ticket else ticket_questions,
        )
        saved = grades_for_assignment(
            scores_df, ticket_name, None if manual_ticket else ticket_questions
        )
        uploaded = (
            {page_student(index, match.page_index, match.student)
             for match in matches_by_scan.get(scans[index]["id"], [])}
            if index is not None else set()
        )
        graded, still, missing = completion_status(
            saved, expected_students, required, uploaded
        )
        summary_still.append(still)
        summary_missing.append(missing)
        unmatched_by_scan[index] = sum(
            page_student(index, match.page_index, match.student) is None
            for match in matches_by_scan.get(scans[index]["id"], [])
        )
        summary_rows.append({
            "Exit ticket": ticket_name,
            "Graded students": len(graded),
            "Still to grade": len(still),
            "Missing (no upload)": len(missing),
            "Scans": "Available" if scans[index]["files"] else "Not uploaded",
        })
    st.dataframe(pd.DataFrame(summary_rows), hide_index=True, use_container_width=True)
    for row, still, missing in zip(summary_rows, summary_still, summary_missing):
        if still:
            with st.expander(f"{row['Exit ticket']}: {len(still)} still to grade"):
                st.write(", ".join(still))
        if missing:
            with st.expander(f"{row['Exit ticket']}: {len(missing)} missing uploads"):
                st.write(", ".join(missing))
    # Keep the lesson selected after a save, including when its count reaches zero.
    # Front/back tickets remain distinct because each has its own form and key.
    row_by_index = dict(zip((index for index, _ in summary_tickets), summary_rows))
    def lesson_label(index):
        row = row_by_index[index]
        label = (f"{row['Exit ticket']} · {row['Still to grade']} to grade"
                 f" · {row['Missing (no upload)']} no upload")
        if unmatched_by_scan[index]:
            label += f" · {unmatched_by_scan[index]} unmatched"
        return label

    ready = [index for index, _ in summary_tickets
             if row_by_index[index]["Still to grade"] or unmatched_by_scan[index]]
    selection_options = [index for index, _ in summary_tickets]
    scan_choice = st.selectbox(
        "Lesson / exit ticket", selection_options,
        index=selection_options.index(ready[0]) if ready else 0,
        format_func=lesson_label, key=f"unit_lesson_{roster_scope}_{selected_unit}",
    )
    include_missing_uploads = st.checkbox(
        "Include students without uploaded work", value=False,
        key=f"unit_include_missing_{roster_scope}_{selected_unit}",
        help="Scanned work is shown by default. Turn this on to review missing-upload placeholders too.",
    )
    if st.session_state.pop("unit_batch_saved", False):
        st.success("All edited grades in the selected lesson were saved and verified.")
    st.caption("Review only this lesson's unfinished work, then save all grades together.")

if navigation_pages is not None:
    navigation_position = min(st.session_state.get(navigation_key, 0), len(navigation_pages) - 1)
    scan_choice, navigation_page_index = navigation_pages[navigation_position]
scan = scans[scan_choice]
scan_name = scan["name"]
questions = questions_for_assignment(questions_df, scan_name)
exit_ticket_date = date_for_assignment(exit_ticket_dates_df, scan_name)
if exit_ticket_date is None:
    st.error(f"No scheduled date was found for {scan_name} in exit_ticket_dates.")
    st.stop()
st.caption(
    f"{scan_name} · {pd.Timestamp(exit_ticket_date):%B %-d, %Y} · "
    + (f"{len(scan['files'])} PDF file(s)" if scan["files"] else "No student PDF uploaded yet")
)
answer_key = next(
    (item for item in answer_keys if assignment_key(item["name"]) == assignment_key(scan_name)),
    None,
)

if questions.empty:
    st.warning(
        f"No questions match {scan_name} in exit_ticket_questions. "
        "This scan will use manual-total grading."
    )
if answer_key is None:
    st.warning(
        "No matching answer key was found. Grading fields remain available."
    )

activate_batch(
    scan, roster_scope, all_students, expected_students, questions,
    questions.empty, scores_df,
)
scan_bytes = None
if scan["files"]:
    try:
        scan_bytes = download_batch(scan["files"])
    except Exception as exc:
        st.error("Could not read this exit-ticket folder. Nothing was saved.")
        st.caption(str(exc))
        st.stop()

resolve_duplicate_pages_before_grading(
    scan, scan_bytes, roster_scope, expected_students, all_students,
)
matches = st.session_state.matches
visible_page_indices = st.session_state.visible_page_indices
if unit_review:
    required = required_questions(questions)
    visible_page_indices = missing_review_pages(
        visible_page_indices, st.session_state.page_students,
        st.session_state.grades, expected_students, required,
        include_missing_uploads=include_missing_uploads,
    )
    if not visible_page_indices:
        st.success("No scanned work awaiting grades for this lesson." if not include_missing_uploads
                   else "No unfinished work for this lesson.")
        st.stop()
if not visible_page_indices:
    st.warning(
        f"No pages were found for {roster_scope}. Choose All students to review "
        "pages matched to a different period."
    )
    st.stop()
if view_mode == "By exit ticket" or unit_review:
    page_count = len(visible_page_indices)
    expected_students = st.session_state.expected_students
    expected_set = set(expected_students)
    options = ["— Unmatched / skip —", *expected_students]
    required_ids = (
        [MANUAL_QUESTION] if st.session_state.manual_grading else
        [str(question["question"]) for question in st.session_state.questions]
    )
    current_assignments = st.session_state.page_students
    proposed_assignments = dict(current_assignments)
    entered_by_page = {}
    status_slots = {}
    total_scan_pages = pdf_page_count(scan_bytes) if scan_bytes else 0
    key_bytes = download_file(answer_key["id"]) if answer_key else None
    key_page_count = pdf_page_count(key_bytes) if key_bytes else 0
    st.caption(
        f"{page_count} page(s) in this review batch. Both Save buttons commit all entries together."
        if unit_review else
        f"{page_count} student page(s) in this view, including work not uploaded yet. Both Save buttons commit all entries together."
    )
    with st.form(
        key=f"batch_grade_form_{scan['id']}_{roster_scope}",
        clear_on_submit=False,
        enter_to_submit=False,
        border=False,
    ):
        save_top = st.form_submit_button(
            "Save all grades", type="primary", key=f"save_top_{scan['id']}"
        )
        if st.session_state.manual_grading:
            possible = st.number_input(
                "Total possible points",
                min_value=0.5,
                value=float(st.session_state.manual_possible_points),
                step=0.5,
                format="%.2f",
                key=f"batch_manual_possible_{scan['id']}",
                help="Used for every student's manual-total score in this batch.",
            )
        else:
            possible = None
        for position, item_page_index in enumerate(visible_page_indices, start=1):
            if position > 1:
                st.divider()
            current_student = current_assignments.get(item_page_index)
            confidence = st.session_state.page_confidence.get(item_page_index, 0)
            st.subheader(f"{position}. {current_student or 'Unmatched / Extra'}")
            if is_uploaded_page(item_page_index):
                st.caption(f"Scanned page {item_page_index + 1} of {total_scan_pages}")
                selected = st.selectbox(
                    "Student on this page",
                    options,
                    index=options.index(current_student) if current_student in options else 0,
                    key=f"student_page_{item_page_index}_{scan['id']}",
                )
                proposed_assignments[item_page_index] = (
                    None if selected.startswith("—") else selected
                )
                if current_student is None:
                    st.caption("If this is an Extra copy, assign a student and save once before grading this page.")
                else:
                    st.caption(f"Automatic name-match confidence: {confidence}%")
            else:
                st.caption("Missing upload · grades entered here override the automatic AE for those questions.")

            with st.container(key=f"grading_workspace_{item_page_index}"):
                work_column, grade_column = st.columns(
                    [2, 1], gap="small", vertical_alignment="top"
                )
                with work_column:
                    show_student_document(
                        scan_bytes, item_page_index, key_bytes, key_page_count
                    )
                    status_slots[item_page_index] = st.empty()

                with grade_column:
                    student_grades = dict(st.session_state.grades.get(current_student, {}))
                    if current_student:
                        if st.session_state.manual_grading:
                            saved_grade = student_grades.get(MANUAL_QUESTION)
                            entered = st.number_input(
                                f"Manual grade (/{st.session_state.manual_possible_points:g})",
                                min_value=0.0,
                                max_value=max(
                                    float(st.session_state.manual_possible_points),
                                    float(saved_grade or 0),
                                ),
                                value=float(saved_grade) if saved_grade is not None else None,
                                step=0.5,
                                format="%.2f",
                                placeholder="Ungraded",
                                key=f"manual_grade_{scan['id']}_{item_page_index}_{current_student}",
                            )
                            if entered is None:
                                student_grades.pop(MANUAL_QUESTION, None)
                            else:
                                student_grades[MANUAL_QUESTION] = entered
                        else:
                            for question in st.session_state.questions:
                                question_id = str(question["question"])
                                question_possible = float(question["possible_points"])
                                entered = st.number_input(
                                    f"{question_id} (/{question_possible:g})",
                                    min_value=0.0,
                                    max_value=question_possible,
                                    value=(
                                        float(student_grades[question_id])
                                        if question_id in student_grades else None
                                    ),
                                    step=0.5,
                                    format="%.2f",
                                    placeholder="Ungraded",
                                    key=f"grade_{scan['id']}_{item_page_index}_{current_student}_{question_id}",
                                )
                                if entered is None:
                                    student_grades.pop(question_id, None)
                                else:
                                    student_grades[question_id] = entered
                    else:
                        st.info("Assign a student and save once to grade this page.")
                    entered_by_page[item_page_index] = student_grades
        quick_draft = None
        quick_batch = json.dumps([scan["id"], roster_scope, view_mode])
        quick_acknowledged = st.session_state.setdefault("quick_grade_acknowledged", {})
        acknowledged = quick_acknowledged.get(quick_batch, {})
        if not st.session_state.manual_grading and st.session_state.questions:
            question_ids = [str(question["question"]) for question in st.session_state.questions]
            boxes = question_boxes(key_bytes or scan_bytes, scan_name, question_ids)
            payload = {
                "batch": quick_batch,
                "answerKey": (
                    "data:image/png;base64," + base64.b64encode(
                        cached_render_page(key_bytes, 0)
                    ).decode("ascii") if key_bytes and key_page_count else None
                ),
                "questions": [
                    {
                        "id": question_id,
                        "possible": float(question["possible_points"]),
                        **boxes[question_id],
                    }
                    for question_id, question in zip(question_ids, st.session_state.questions)
                ],
                "rows": [
                    {
                        "page": index,
                        "name": current_assignments.get(index) or "Unmatched / Extra",
                        "uploaded": is_uploaded_page(index),
                    }
                    for index in visible_page_indices
                ],
            }
            quick_draft = quick_grade_component(
                payload=payload, acknowledged=acknowledged, default=None,
                key=f"quick_grade_{scan['id']}_{roster_scope}_{view_mode}",
            )
        save_bottom = st.form_submit_button(
            "Save all grades", type="primary", key=f"save_bottom_{scan['id']}"
        )

    enable_mobile_grade_inputs()
    if save_top or save_bottom:
        try:
            entered_by_page = apply_quick_grade_draft(
                quick_draft, acknowledged, quick_batch, current_assignments,
                entered_by_page, st.session_state.questions,
            )
        except ValueError as exc:
            st.error(str(exc))
            st.stop()
        assigned_expected = [
            student for index, student in proposed_assignments.items()
            if is_uploaded_page(index) and student in expected_set
        ]
        duplicates = sorted({
            student for student in assigned_expected
            if assigned_expected.count(student) > 1
        })
        changed_pages = [
            index for index in visible_page_indices
            if is_uploaded_page(index)
            and proposed_assignments[index] != current_assignments.get(index)
        ]
        if duplicates:
            st.error("A student is assigned to multiple pages: " + ", ".join(duplicates))
        elif any(
            current_assignments.get(index)
            and entered_by_page[index] != st.session_state.grades.get(current_assignments[index], {})
            for index in changed_pages
        ):
            st.error("A reassigned page also has unsaved grades. Save those grades or clear them before changing its student.")
        elif st.session_state.manual_grading and any(
            grades.get(MANUAL_QUESTION, 0) > possible
            for grades in entered_by_page.values()
        ):
            st.error("A manual grade exceeds the new total possible points. Adjust it before saving.")
        else:
            staged_grades = {
                student: dict(grades)
                for student, grades in st.session_state.grades.items()
            }
            for index in visible_page_indices:
                # A newly assigned page's inputs were rendered for its old
                # student. Its scores become editable on the next render.
                if index not in changed_pages and current_assignments.get(index):
                    staged_grades[current_assignments[index]] = entered_by_page[index]
            uploaded_students = {
                student for index, student in proposed_assignments.items()
                if is_uploaded_page(index) and student
            }
            missing_uploads = expected_set - uploaded_students
            if st.session_state.manual_grading:
                score_rows = build_manual_score_rows(
                    expected_students, scan_name, possible, staged_grades,
                    exit_ticket_date, missing_uploads,
                )
                existing_only = set()
            else:
                batch_questions = pd.DataFrame(st.session_state.questions)
                score_ticket_dates = {}
                for question in st.session_state.questions:
                    score_ticket = question_score_ticket(question)
                    score_date = date_for_assignment(
                        exit_ticket_dates_df, f"{score_ticket}.pdf"
                    )
                    if score_date:
                        score_ticket_dates[assignment_key(score_ticket)] = score_date
                score_rows = build_score_rows(
                    expected_students, batch_questions, staged_grades,
                    exit_ticket_date, missing_uploads,
                )
                for score_row in score_rows:
                    score_row[3] = score_ticket_dates.get(
                        assignment_key(score_row[2]), score_row[3]
                    )
                existing_only = mapped_score_keys(expected_students, batch_questions)
            try:
                if changed_pages:
                    save_page_assignments(scan, {
                        page: proposed_assignments[page] for page in changed_pages
                    })
                if unit_review:
                    # A partial review must not change AE, blank, or previously
                    # graded values elsewhere in the ticket. Only explicitly
                    # edited question scores are committed.
                    score_rows = changed_score_rows(
                        score_rows, st.session_state.saved_grades, staged_grades
                    )
                if score_rows:
                    save_rows(score_rows, existing_only)
            except Exception as exc:
                st.error("The batch could not be fully saved. Your entries remain on screen; please try Save again.")
                st.caption(f"Connection detail: {exc}")
            else:
                st.session_state.page_students = reconcile_placeholder_pages(
                    proposed_assignments, expected_students, all_students,
                )
                st.session_state.visible_page_indices = [
                    index for index in st.session_state.visible_page_indices if is_uploaded_page(index)
                ] + [
                    placeholder_index(student, all_students)
                    for student in expected_students
                    if placeholder_index(student, all_students)
                    in st.session_state.page_students
                ]
                for index in changed_pages:
                    st.session_state.setdefault("page_assignment_overrides", {})[
                        (scan["id"], index)
                    ] = proposed_assignments[index]
                st.session_state.grades = staged_grades
                st.session_state.saved_grades = {
                    student: dict(grades) for student, grades in staged_grades.items()
                }
                if possible is not None:
                    st.session_state.manual_possible_points = possible
                if quick_draft:
                    quick_acknowledged[quick_batch] = dict(quick_draft.get("entries", {}))
                st.success("All grades in this exit ticket were saved and verified in the spreadsheet.")
                if unit_review:
                    st.session_state.unit_batch_saved = True
                    st.rerun()
                if changed_pages:
                    st.rerun()

    assigned_students = {
        student for index, student in st.session_state.page_students.items()
        if is_uploaded_page(index) and student
    }
    graded_students, ungraded_students, missing_students = completion_status(
        st.session_state.grades, expected_students, required_ids, assigned_students
    )
    for index, slot in status_slots.items():
        student = st.session_state.page_students.get(index)
        saved_count = grade_count(st.session_state.saved_grades, student, required_ids)
        if student and saved_count == len(required_ids):
            slot.markdown("✅ **Grades saved**")
        elif student and saved_count:
            slot.markdown(f"⚠️ **Partially saved**  \n{saved_count}/{len(required_ids)} grades saved")
        elif student:
            slot.markdown("**Grades not saved**")
        else:
            slot.markdown("**No saved grades**")
    st.caption("Edits are saved only when you press Save all grades. Changing views or refreshing before saving discards them.")
    st.divider()
    st.subheader("Batch summary")
    summary_a, summary_b, summary_c, summary_d = st.columns(4)
    summary_a.metric("Students in view", page_count)
    summary_b.metric("Graded students", len(graded_students))
    summary_c.metric("Still to grade", len(ungraded_students))
    summary_d.metric("Missing students", len(missing_students))
    if ungraded_students:
        with st.expander(f"Still to grade: {len(ungraded_students)} students"):
            st.write(", ".join(ungraded_students))
    if missing_students:
        with st.expander("Students without uploaded work (blank grades receive AE)"):
            st.write("\n".join(f"• {student}" for student in missing_students))
    st.stop()
if navigation_pages is None:
    page_count = len(visible_page_indices)
    page_position = min(st.session_state.get("page_position", 0), page_count - 1)
    page_index = visible_page_indices[page_position]
else:
    page_count = len(navigation_pages)
    page_position = navigation_position
    page_index = navigation_page_index
assigned_students = {
    value for index, value in st.session_state.page_students.items()
    if is_uploaded_page(index) and value
}
expected_students = st.session_state.expected_students
missing_students = [student for student in expected_students if student not in assigned_students]
expected_set = set(expected_students)
assigned_expected_students = [
    value
    for index, value in st.session_state.page_students.items()
    if is_uploaded_page(index) and value in expected_set
]
duplicates = sorted(
    student
    for student in set(assigned_expected_students)
    if assigned_expected_students.count(student) > 1
)

st.progress(
    (page_position + 1) / page_count,
    text=f"{view_mode}: page {page_position + 1} of {page_count}",
)
confidence = st.session_state.page_confidence.get(page_index, 0)
options = ["— Unmatched / skip —", *expected_students]
current_student = st.session_state.page_students.get(page_index)
selected_student = current_student
with st.form(
    key=f"grade_form_{scan['id']}_{page_index}",
    clear_on_submit=False,
    enter_to_submit=False,
    border=False,
):
    previous, next_page = st.columns(2)
    go_previous = previous.form_submit_button(
        "← Previous", disabled=page_position == 0, use_container_width=True
    )
    go_next = next_page.form_submit_button(
        "Next →", disabled=page_position == page_count - 1, use_container_width=True
    )

    if is_uploaded_page(page_index):
        selected = st.selectbox(
            "Student on this page",
            options,
            index=options.index(current_student) if current_student in options else 0,
            key=f"student_page_{page_index}_{scan['id']}",
        )
        selected_student = None if selected.startswith("—") else selected
        if current_student is None:
            st.caption(
                "No student name was detected. If this is an Extra copy, choose the "
                "student who completed it, then press Save before grading."
            )
        else:
            st.caption(f"Automatic name-match confidence: {confidence}%")
    else:
        selected_student = current_student
        st.caption("Missing upload · entered grades override the automatic AE.")

    with st.container(key="grading_workspace"):
        work_column, grade_column = st.columns(
            [2, 1], gap="small", vertical_alignment="top"
        )

        with work_column:
            key_bytes = download_file(answer_key["id"]) if answer_key else None
            key_page_count = pdf_page_count(key_bytes) if key_bytes else 0
            show_student_document(scan_bytes, page_index, key_bytes, key_page_count)
            with st.container(key="save_status_row"):
                save_area, status_area = st.columns([1, 1])
                save_progress = save_area.form_submit_button(
                    "Save",
                    type="primary",
                    use_container_width=True,
                    disabled=bool(duplicates),
                )
                student_status = status_area.empty()

        with grade_column:
            # The inputs shown on this render belong to the page's *current*
            # student. A changed assignment is applied on submit and then
            # rerendered before any grades can be entered for the new student.
            student_grades = dict(st.session_state.grades.get(current_student, {}))
            if st.session_state.manual_grading:
                possible = st.number_input(
                    "Total possible points",
                    min_value=0.5,
                    value=float(st.session_state.manual_possible_points),
                    step=0.5,
                    format="%.2f",
                    key=f"manual_possible_{scan['id']}",
                    help="Used for every student's manual-total score in this batch.",
                )
                st.session_state.manual_possible_points = possible
                saved_grade = student_grades.get(MANUAL_QUESTION)
                current_grade = (
                    min(float(saved_grade), possible)
                    if saved_grade is not None
                    else None
                )
                if current_student:
                    entered_grade = st.number_input(
                        f"Manual grade (/{possible:g})",
                        min_value=0.0,
                        max_value=possible,
                        value=current_grade,
                        step=0.5,
                        format="%.2f",
                        placeholder="Ungraded",
                        key=f"manual_grade_{scan['id']}_{current_student}",
                    )
                    if entered_grade is None:
                        student_grades.pop(MANUAL_QUESTION, None)
                    else:
                        student_grades[MANUAL_QUESTION] = entered_grade
                else:
                    st.info("Select a student and press Save to assign this page before grading.")
            else:
                if current_student:
                    for question in st.session_state.questions:
                        question_id = str(question["question"])
                        possible = float(question["possible_points"])
                        entered_grade = st.number_input(
                            f"{question_id} (/{possible:g})",
                            min_value=0.0,
                            max_value=possible,
                            value=(
                                float(student_grades[question_id])
                                if question_id in student_grades
                                else None
                            ),
                            step=0.5,
                            format="%.2f",
                            placeholder="Ungraded",
                            key=f"grade_{scan['id']}_{current_student}_{question_id}",
                        )
                        if entered_grade is None:
                            student_grades.pop(question_id, None)
                        else:
                            student_grades[question_id] = entered_grade
                else:
                    st.info("Select a student and press Save to assign this page before grading.")

st.caption("Grade edits are not saved until you press Save, Previous, or Next. "
           "Changing the view or refreshing the browser discards unsubmitted edits.")

required_ids = (
    [MANUAL_QUESTION]
    if st.session_state.manual_grading
    else [str(question["question"]) for question in st.session_state.questions]
)


def required_for_student(student: str | None) -> list[str]:
    return required_ids


graded_students, ungraded_students, missing_students = completion_status(
    st.session_state.grades, expected_students, required_ids,
    assigned_students,
)

enable_mobile_grade_inputs()

submitted = save_progress or go_previous or go_next
save_succeeded = False
if submitted and selected_student != current_student:
    # The grade inputs were rendered for the *old* page assignment. Never
    # attach those values to the newly selected student on the same submit.
    if current_student and student_grades != st.session_state.grades.get(current_student, {}):
        st.error("Save or discard the current grades before reassigning this page.")
    else:
        st.session_state.page_students[page_index] = selected_student
        st.session_state.setdefault("page_assignment_overrides", {})[
            (scan["id"], page_index)
        ] = selected_student
        try:
            save_page_assignments(scan, {page_index: selected_student})
        except Exception as exc:
            st.error("The new page assignment could not be saved. Please try again.")
            st.caption(f"Connection detail: {exc}")
            st.session_state.page_students[page_index] = current_student
            st.session_state.page_assignment_overrides[(scan["id"], page_index)] = current_student
        else:
            st.session_state.page_students = reconcile_placeholder_pages(
                st.session_state.page_students, expected_students, all_students,
            )
            save_succeeded = True
            if go_previous:
                if navigation_key is None:
                    st.session_state.page_position = page_position - 1
                else:
                    st.session_state[navigation_key] = page_position - 1
            elif go_next:
                if navigation_key is None:
                    st.session_state.page_position = page_position + 1
                else:
                    st.session_state[navigation_key] = page_position + 1
            st.rerun()
elif submitted:
    if duplicates and student_grades != st.session_state.grades.get(current_student, {}):
        st.error("This student is assigned to multiple pages. Correct the assignments before saving grades.")
    elif current_student is None:
        # Unmatched Extra pages have no score row to save. Navigation still
        # works so the teacher can identify them later.
        save_succeeded = True
    else:
        all_grades = dict(st.session_state.grades)
        all_grades[current_student] = student_grades
        st.session_state.grades = all_grades
        try:
            # Save only this student's edited grades. Missing-upload AE rows
            # still reconcile in the same write, but other uploaded students'
            # unfinished inputs are never committed by this button.
            absent_without_work = set(missing_students)
            students_to_write = list(dict.fromkeys([current_student, *missing_students]))
            if st.session_state.manual_grading:
                score_rows = build_manual_score_rows(
                    students_to_write,
                    scan_name,
                    st.session_state.manual_possible_points,
                    st.session_state.grades,
                    exit_ticket_date,
                    absent_without_work,
                )
                existing_only = set()
            else:
                batch_questions = pd.DataFrame(st.session_state.questions)
                score_ticket_dates = {}
                for question in st.session_state.questions:
                    score_ticket = question_score_ticket(question)
                    score_date = date_for_assignment(
                        exit_ticket_dates_df, f"{score_ticket}.pdf"
                    )
                    if score_date:
                        score_ticket_dates[assignment_key(score_ticket)] = score_date
                score_rows = build_score_rows(
                    students_to_write,
                    batch_questions,
                    st.session_state.grades,
                    exit_ticket_date,
                    absent_without_work,
                )
                # Retain the canonical date for scores mapped to an earlier
                # ticket, including when Streamlit has hot-reloaded grader.py.
                for score_row in score_rows:
                    score_row[3] = score_ticket_dates.get(
                        assignment_key(score_row[2]), score_row[3]
                    )
                existing_only = mapped_score_keys(students_to_write, batch_questions)
            save_rows(score_rows, existing_only)
        except Exception as exc:
            st.error("Scores could not be saved. Your grades remain on screen; navigation was stopped.")
            st.caption(f"Connection detail: {exc}")
        else:
            saved_grades = dict(st.session_state.saved_grades)
            saved_grades[current_student] = dict(student_grades)
            st.session_state.saved_grades = saved_grades
            save_succeeded = True
            graded_students, ungraded_students, missing_students = completion_status(
                st.session_state.grades, expected_students, required_ids,
                assigned_students,
            )
            if save_progress:
                st.success("This student's grades were saved.")

selected_required_questions = required_for_student(selected_student)
saved_grade_count = grade_count(
    st.session_state.saved_grades,
    selected_student,
    selected_required_questions,
)
if selected_student and saved_grade_count == len(selected_required_questions):
    student_status.markdown("✅ **Grades saved**")
elif selected_student and saved_grade_count:
    student_status.markdown(
        f"⚠️ **Partially saved**  \n"
        f"{saved_grade_count}/{len(selected_required_questions)} grades saved"
    )
elif selected_student:
    student_status.markdown("**Grades not saved**")
else:
    student_status.markdown("**No saved grades**")

# A navigation submit changes pages only after its score write succeeds.
if go_previous and save_succeeded:
    if navigation_key is None:
        st.session_state.page_position = page_position - 1
    else:
        st.session_state[navigation_key] = page_position - 1
    st.rerun()
if go_next and save_succeeded:
    if navigation_key is None:
        st.session_state.page_position = page_position + 1
    else:
        # A fully graded page drops out of the unit's still-to-grade queue.
        # Its successor then moves into the current position.
        page_completed = (
            navigation_key.startswith("unit_position_")
            and current_student is not None
            and grade_count(st.session_state.grades, current_student, required_ids)
            == len(required_ids)
        )
        st.session_state[navigation_key] = page_position if page_completed else page_position + 1
    st.rerun()

st.divider()
st.subheader("Batch summary")
summary_a, summary_b, summary_c, summary_d = st.columns(4)
summary_a.metric("Pages in view", page_count)
summary_b.metric("Graded students", len(graded_students))
summary_c.metric("Still to grade", len(ungraded_students))
summary_d.metric("Missing students", len(missing_students))
if ungraded_students:
    with st.expander(f"Still to grade: {len(ungraded_students)} students"):
        st.write(", ".join(ungraded_students))
if duplicates:
    st.error("Assigned to multiple pages: " + ", ".join(duplicates))
if missing_students:
    with st.expander("Students without uploaded work (blank grades receive AE)"):
        st.write("\n".join(f"• {student}" for student in missing_students))

