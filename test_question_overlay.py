import fitz

from question_overlay import question_boxes


def test_known_crop_preserves_shared_graph():
    result = question_boxes(None, "4.5 Exit Ticket.pdf", ["1", "2"])
    assert result["1"] == result["2"]
    assert result["1"]["cropped"] is True


def test_unverified_question_uses_whole_page_instead_of_wrong_crop():
    document = fitz.open()
    document.new_page()
    result = question_boxes(document.tobytes(), "4.6 Exit Ticket.pdf", ["3"])
    assert result["3"] == {"box": [0, 0, 1, 1], "cropped": False}


def test_distinct_question_border_is_used_when_identifiable():
    document = fitz.open()
    page = document.new_page(width=612, height=792)
    page.draw_rect(fitz.Rect(40, 120, 300, 340), color=(0, 0, 0))
    page.insert_text((54, 145), "1. Solve this question")
    result = question_boxes(document.tobytes(), "4.6 Exit Ticket.pdf", ["1"])
    assert result["1"]["cropped"] is True
    assert result["1"]["box"][0] < 54 / 612
    assert result["1"]["box"][2] > 300 / 612
