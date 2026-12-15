"""PDF rendering of SAVED timetables (reportlab, BSD).  Pure: takes the grids produced by `views`, returns bytes.

Nothing here invents content: every cell comes from a stored timetable entry; empty slots are shown as 'Free'; break and
lunch rows come from the configured bell schedule."""
from __future__ import annotations

import io
from typing import List, Optional, Sequence

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .schemas import ScheduleGrid

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
GREEN = colors.HexColor("#166534")
LIGHT = colors.HexColor("#f0fdf4")
GREY = colors.HexColor("#f3f4f6")


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _table(grid: ScheduleGrid, days: Sequence[int], *, kind: str, width: float) -> Table:
    small = ParagraphStyle("c", fontName="Helvetica", fontSize=8.5, leading=10.5)
    bold = ParagraphStyle("b", parent=small, fontName="Helvetica-Bold")
    head = [Paragraph("<b>Period</b>", bold)] + [Paragraph(f"<b>{DAY_NAMES[d]}</b>", bold) for d in days]
    data: List[list] = [head]
    spans, shade = [], []
    for r_i, row in enumerate(grid.rows, start=1):
        timing = f"<br/><font size=7 color='#6b7280'>{row.start}-{row.end}</font>" if row.start and row.end else ""
        first = Paragraph(f"<b>{_esc(row.label)}</b>{timing}", small)
        if row.kind != "TEACHING":
            data.append([first, Paragraph(f"<i>{_esc(row.label)}</i>", small)] + [""] * (len(days) - 1))
            spans.append(("SPAN", (1, r_i), (len(days), r_i)))
            shade.append(("BACKGROUND", (0, r_i), (-1, r_i), GREY))
            continue
        cells = [first]
        for d in days:
            c = row.cells.get(str(d))
            if c is None:
                cells.append(Paragraph("<font color='#9ca3af'>Free</font>", small))
            else:
                other = c.teacher if kind == "class" else c.section
                cells.append(Paragraph(f"<b>{_esc(c.subject)}</b><br/>{_esc(other or '')}" + (" <font size=7>(double)</font>" if c.is_double else ""), small))
        data.append(cells)
    first_w = 24 * mm
    t = Table(data, colWidths=[first_w] + [(width - first_w) / max(1, len(days))] * len(days), repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#d1d5db")), ("BACKGROUND", (0, 0), (-1, 0), LIGHT),
                           ("TEXTCOLOR", (0, 0), (-1, 0), GREEN), ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                           ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3)] + spans + shade))
    return t


def render(grids: Sequence[ScheduleGrid], days: Sequence[int], *, title: str, subtitle: str, kind: str) -> bytes:
    """kind: 'class' (cells show the teacher) or 'teacher' (cells show the section)."""
    buf = io.BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=12 * mm, bottomMargin=12 * mm,
                            title=title, author="Timetable Studio")
    styles = getSampleStyleSheet()
    h = ParagraphStyle("h", parent=styles["Title"], fontName="Helvetica-Bold", fontSize=16, textColor=GREEN, alignment=0, spaceAfter=2)
    sub = ParagraphStyle("s", parent=styles["Normal"], fontSize=9, textColor=colors.HexColor("#4b5563"), spaceAfter=6)
    story: list = []
    usable = page[0] - 24 * mm
    for i, g in enumerate(grids):
        if i:
            story.append(PageBreak())
        story.append(Paragraph(_esc(f"{g.owner_name}"), h))
        story.append(Paragraph(_esc(f"{title} - {subtitle}"), sub))
        story.append(_table(g, days, kind=kind, width=usable))
        story.append(Spacer(1, 4 * mm))
        story.append(Paragraph(f"{g.total_periods} scheduled period(s) per week.", sub))
    if not grids:
        story.append(Paragraph("No data.", sub))
    doc.build(story)
    return buf.getvalue()
