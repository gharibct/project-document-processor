"""Structure-aware parser tests: real parsers against small generated documents
(no mocking needed here - openpyxl/python-docx/PyMuPDF are lightweight).
"""

from __future__ import annotations

import docx
import fitz
import openpyxl

from services.rag.parsing.docx_parser import parse_docx
from services.rag.parsing.excel_parser import parse_excel
from services.rag.parsing.pdf_parser import parse_pdf
from services.rag.parsing.text_parser import parse_text


def test_excel_arbitrary_cell_positions_and_regions(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Order Acknowledgement"
    ws["A3"] = "Customer"
    ws["B3"] = "PDO"
    ws["A14"] = "Contract No."
    ws["B14"] = "CSMSPO00711"
    path = tmp_path / "order.xlsx"
    wb.save(path)

    regions, doc_type = parse_excel(path, "doc1")

    assert len(regions) == 2  # two separate row-regions, gap in between
    assert regions[0].cell_range == "A3:B3"
    assert "A3 = 'Customer'" in regions[0].text
    assert "B14 = 'CSMSPO00711'" in regions[1].text
    assert doc_type == "contract"


def test_excel_merged_cells_resolve_to_single_labeled_value(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws["A5"] = "Digital Field Optimization"
    ws.merge_cells("A5:C5")
    path = tmp_path / "merged.xlsx"
    wb.save(path)

    regions, _ = parse_excel(path, "doc1")

    assert len(regions) == 1
    assert "(merged A5:C5)" in regions[0].text
    # Only the top-left cell should appear, not duplicated for B5/C5.
    assert regions[0].text.count("Digital Field Optimization") == 1


def test_excel_large_lookup_table_is_split_not_dropped(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    for row in range(1, 101):  # 100 populated rows, one contiguous region
        ws.cell(row=row, column=1, value=f"key{row}")
        ws.cell(row=row, column=2, value=f"value{row}")
    path = tmp_path / "lookup.xlsx"
    wb.save(path)

    regions, _ = parse_excel(path, "doc1")

    assert len(regions) > 1  # split into sub-regions, not one giant blob or dropped
    all_text = "\n".join(r.text for r in regions)
    assert "key1" in all_text
    assert "key100" in all_text


def test_docx_preserves_heading_paragraph_table_order(tmp_path):
    document = docx.Document()
    document.add_heading("Commercial Information", level=1)
    document.add_paragraph("The contract was awarded on 1 Feb 2026.")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "Contract No."
    table.cell(0, 1).text = "CSMSPO00711"
    document.add_paragraph("End of section.")
    path = tmp_path / "charter.docx"
    document.save(path)

    regions, _ = parse_docx(path, "doc1")

    assert len(regions) == 1
    text = regions[0].text
    # Paragraph before table, table before the trailing paragraph - true order preserved.
    assert text.index("awarded on 1 Feb 2026") < text.index("CSMSPO00711")
    assert text.index("CSMSPO00711") < text.index("End of section")


def test_docx_splits_regions_by_heading(tmp_path):
    document = docx.Document()
    document.add_heading("Section One", level=1)
    document.add_paragraph("First section text.")
    document.add_heading("Section Two", level=1)
    document.add_paragraph("Second section text.")
    path = tmp_path / "sections.docx"
    document.save(path)

    regions, _ = parse_docx(path, "doc1")

    assert [r.heading for r in regions] == ["Section One", "Section Two"]


def test_pdf_produces_one_region_per_page(tmp_path):
    doc = fitz.open()
    page1 = doc.new_page()
    page1.insert_text((72, 72), "Page one content")
    page2 = doc.new_page()
    page2.insert_text((72, 72), "Page two content")
    path = tmp_path / "doc.pdf"
    doc.save(path)
    doc.close()

    regions, _ = parse_pdf(path, "doc1")

    assert [r.page_number for r in regions] == [1, 2]
    assert regions[0].extraction_method == "native"


def test_transcript_detection_groups_by_speaker(tmp_path):
    path = tmp_path / "meeting.txt"
    path.write_text(
        "[00:00:01] Alice: Let's start.\n"
        "[00:00:05] Alice: First topic.\n"
        "[00:00:10] Bob: Understood.\n"
    )

    regions, doc_type = parse_text(path, "doc1")

    assert doc_type == "transcript"
    assert [r.heading for r in regions] == ["Alice", "Bob"]
    assert regions[0].timestamp_range == "00:00:01-00:00:05"


def test_plain_text_splits_by_heading_and_ignores_separators(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text(
        "===================\n"
        "SECTION ONE\n"
        "===================\n"
        "Body text for section one.\n"
        "\n"
        "SECTION TWO\n"
        "Body text for section two.\n"
    )

    regions, _ = parse_text(path, "doc1")

    headings = [r.heading for r in regions]
    assert "SECTION ONE" in headings
    assert "SECTION TWO" in headings
    assert not any("====" in r.text for r in regions)
