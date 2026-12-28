"""Packs `extract-docs-text` and `extract-docs-vision`: extract fields from real files.

Files are generated here: PDF (ReportLab), Excel (openpyxl), PowerPoint (python-pptx), Word (python-docx), and
image-only documents (a scanned delivery note, a bar chart, a dashboard screenshot) rendered from PDF to PNG.
Office files also get a rendered PDF, used for the vision pack (the document as a person sees it on screen).

text pack:   8 file templates x 5 = 40 tasks, the harness converts each file to text.
vision pack: the same 40 as page images + 3 image-only templates x 5 = 55 tasks, for models with vision.

Expected values are computed here. Files carry fixed metadata (PDF dates 2000-01-01, Office dates 2026-01-01, zip
entries 1980-01-01, author local-verdict), so a rebuild on one machine writes the same bytes. `build.py --check`
compares tasks only; tasks carry the sha256 of each file's converted text, which pins the file content.
`build.py --rewrite-docs` writes every document again, even when its content is unchanged.
"""

import hashlib
import json
import re
import shutil
import tempfile
import zipfile
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from common import PACKS, money, rng

TEXT, VISION = "extract-docs-text", "extract-docs-vision"
PER = 5
COMPANIES = [
    "Tarnbeck Logistics OÜ",
    "Brightwater Analytics AB",
    "Velmora Labs SIA",
    "Halden Freight AS",
    "Ombrelund GmbH",
    "Quillmore Data Oy",
    "Ostrava Foods s.r.o.",
    "Ashby Timber Ltd",
]
PEOPLE = ["Marta Ilves", "Jonas Berg", "Priya Nair", "Kalev Tamm", "Sofia Lind", "Tomas Novak", "Elin Strand"]
REGIONS = ["North", "South", "East", "West"]
PRODUCTS = ["Starter", "Growth", "Business"]
DEPARTMENTS = ["Engineering", "Marketing", "Sales", "Support", "Finance"]

INSTR = (
    "Extract the requested values from the attached file. Reply with one JSON object only, with exactly these keys: "
    "{keys}. Dates as YYYY-MM-DD, amounts as plain numbers without currency symbols or thousands separators."
)


def d(r, start=date(2026, 1, 5), span=320) -> date:
    return start + timedelta(days=r.randrange(span))


# ---------------------------------------------------------------- writers
def pdf_doc(path: Path, title: str, blocks: list, landscape_page: bool = False) -> None:
    """blocks: ("p", text) | ("h", text) | ("table", rows) | ("bars", [(label, value)]) | ("tiles", [(label, value)])."""
    from reportlab import rl_config
    from reportlab.graphics.charts.barcharts import VerticalBarChart
    from reportlab.graphics.shapes import Drawing, String
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    rl_config.invariant = 1
    styles = getSampleStyleSheet()
    story = [Paragraph(title, styles["Title"])]
    for kind, content in blocks:
        if kind == "p":
            story.append(Paragraph(content, styles["BodyText"]))
        elif kind == "h":
            story.append(Paragraph(content, styles["Heading2"]))
        elif kind == "table":
            t = Table(content, hAlign="LEFT")
            t.setStyle(
                TableStyle(
                    [
                        ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                        ("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ]
                )
            )
            story.append(t)
        elif kind == "bars":
            drawing = Drawing(440, 260)
            chart = VerticalBarChart()
            chart.x, chart.y, chart.width, chart.height = 50, 40, 360, 180
            chart.data = [[v for _, v in content]]
            chart.categoryAxis.categoryNames = [label for label, _ in content]
            chart.valueAxis.valueMin = 0
            chart.barLabelFormat = "%d"
            chart.barLabels.nudge = 8
            drawing.add(chart)
            story.append(drawing)
        elif kind == "tiles":
            drawing = Drawing(480, 120)
            for i, (label, value) in enumerate(content):
                x = 10 + i * 118
                from reportlab.graphics.shapes import Rect

                drawing.add(Rect(x, 10, 108, 100, fillColor=colors.whitesmoke, strokeColor=colors.grey))
                drawing.add(String(x + 8, 80, label, fontSize=10))
                drawing.add(String(x + 8, 35, value, fontSize=22))
            story.append(drawing)
        story.append(Spacer(1, 10))
    size = landscape(A4) if landscape_page else A4
    SimpleDocTemplate(str(path), pagesize=size, title=title, author="local-verdict", creator="local-verdict").build(
        story
    )


def png_from_pdf(pdf: Path, png: Path) -> None:
    import pypdfium2 as pdfium
    from PIL import ImageOps

    image = pdfium.PdfDocument(str(pdf))[0].render(scale=1.6).to_pil().convert("RGB")
    box = ImageOps.invert(image).getbbox()  # crop the empty page around the content, keep a margin
    if box:
        margin = 24
        image = image.crop(
            (
                max(0, box[0] - margin),
                max(0, box[1] - margin),
                min(image.width, box[2] + margin),
                min(image.height, box[3] + margin),
            )
        )
    image.save(png, format="PNG", optimize=True)
    pdf.unlink()


OFFICE_DATE = "2026-01-01T00:00:00Z"
ZIP_TIME = (1980, 1, 1, 0, 0, 0)


def normalize_office(path: Path) -> None:
    """Fixed metadata in an Office file: the libraries stamp the save time (openpyxl rewrites `modified` on save),
    their template authors and application names, and the current time on every zip entry."""
    with zipfile.ZipFile(path) as z:
        entries = [(info, z.read(info.filename)) for info in z.infolist()]
    with zipfile.ZipFile(path, "w") as z:
        for info, data in entries:
            if info.filename == "docProps/core.xml":
                xml = data.decode("utf-8")
                xml = re.sub(r"(<dcterms:(created|modified)\b[^>]*>)[^<]*", rf"\g<1>{OFFICE_DATE}", xml)
                xml = re.sub(r"<dc:creator/>", "<dc:creator></dc:creator>", xml)
                xml = re.sub(r"(<dc:creator\b[^>]*>)[^<]*(?=</dc:creator>)", r"\g<1>local-verdict", xml)
                xml = re.sub(r"<cp:lastModifiedBy>[^<]*</cp:lastModifiedBy>", "<cp:lastModifiedBy/>", xml)
                xml = re.sub(r"<cp:lastPrinted>[^<]*</cp:lastPrinted>", "", xml)
                data = xml.encode("utf-8")
            elif info.filename == "docProps/app.xml":
                xml = re.sub(
                    r"<Application>[^<]*</Application>", "<Application>local-verdict</Application>", data.decode()
                )
                data = xml.encode("utf-8")
            fixed = zipfile.ZipInfo(info.filename, date_time=ZIP_TIME)
            fixed.compress_type = zipfile.ZIP_DEFLATED
            fixed.create_system = 0
            fixed.external_attr = 0
            z.writestr(fixed, data)


def xlsx_doc(path: Path, sheets: dict[str, list[list]]) -> None:
    from datetime import datetime

    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    wb.properties.created = wb.properties.modified = datetime(2026, 1, 1)
    wb.save(str(path))
    normalize_office(path)


def pptx_doc(path: Path, slides: list[tuple[str, list[str], list[list[str]] | None]]) -> None:
    from datetime import datetime

    from pptx import Presentation
    from pptx.util import Inches, Pt

    prs = Presentation()
    for title, bullets, table in slides:
        slide = prs.slides.add_slide(prs.slide_layouts[5])  # title only
        slide.shapes.title.text = title
        top = Inches(1.6)
        if bullets:
            box = slide.shapes.add_textbox(Inches(0.6), top, Inches(8.8), Inches(1.5)).text_frame
            box.text = bullets[0]
            for b in bullets[1:]:
                box.add_paragraph().text = b
            for p in box.paragraphs:
                p.font.size = Pt(18)
            top = Inches(3.4)
        if table:
            shape = slide.shapes.add_table(
                len(table), len(table[0]), Inches(0.6), top, Inches(8.8), Inches(0.4 * len(table))
            )
            for i, row in enumerate(table):
                for j, value in enumerate(row):
                    shape.table.cell(i, j).text = str(value)
    prs.core_properties.created = prs.core_properties.modified = datetime(2026, 1, 1)
    prs.save(str(path))
    normalize_office(path)


def docx_doc(path: Path, title: str, paragraphs: list[str], table: list[list[str]] | None = None) -> None:
    from datetime import datetime

    from docx import Document

    doc = Document()
    doc.add_heading(title, level=1)
    for p in paragraphs:
        doc.add_paragraph(p)
    if table:
        t = doc.add_table(rows=len(table), cols=len(table[0]))
        t.style = "Table Grid"
        for i, row in enumerate(table):
            for j, value in enumerate(row):
                t.cell(i, j).text = str(value)
    doc.core_properties.created = doc.core_properties.modified = datetime(2026, 1, 1)
    doc.save(str(path))
    normalize_office(path)


# ---------------------------------------------------------------- templates: (spec, files) builders
# Each returns (template, prompt_question, truth dict, writer callable(dir) -> {"file": name, "render": name|None})


def invoice(r, tid):
    supplier, buyer = r.sample(COMPANIES, 2)
    number = f"INV-{r.randint(2026001, 2026999)}"
    issued = d(r)
    due = issued + timedelta(days=r.choice([14, 21, 30]))
    lines = [
        (n, r.randint(1, 12), money(r.uniform(20, 480)))
        for n in r.sample(
            ["Consulting hours", "Cloud hosting", "Support plan", "Data migration", "Training session", "Licence"], 3
        )
    ]
    net = sum(q * p for _, q, p in lines)
    rate = r.choice([20, 21, 22, 24])
    vat = money(net * rate / 100)
    total = net + vat
    truth = {
        "invoice_number": number,
        "supplier": supplier,
        "due_date": due.isoformat(),
        "total": float(total),
        "vat_rate": rate,
    }

    def write(folder: Path):
        rows = [["Item", "Qty", "Unit price", "Amount"]] + [
            [n, str(q), f"{p:.2f}", f"{q * p:.2f}"] for n, q, p in lines
        ]
        rows += [
            ["", "", "Net", f"{net:.2f}"],
            ["", "", f"VAT {rate}%", f"{vat:.2f}"],
            ["", "", "Total EUR", f"{total:.2f}"],
        ]
        pdf_doc(
            folder / f"{tid}.pdf",
            f"Invoice {number}",
            [
                ("p", f"<b>{supplier}</b><br/>Sample Street 12, Tallinn"),
                ("p", f"Bill to: {buyer}"),
                ("p", f"Issue date: {issued:%d.%m.%Y} &nbsp;&nbsp; Due date: {due:%d.%m.%Y}"),
                ("table", rows),
                ("p", "Please pay to IBAN EE38 2200 2210 2014 5685 and quote the invoice number."),
            ],
        )
        return {"file": f"{tid}.pdf"}

    question = (
        "invoice_number and supplier as printed; due_date; total = the amount to pay including VAT; vat_rate = the VAT "
        "percentage as a number (24 means 24%)"
    )
    return "invoice_pdf", truth, write, question


def statement(r, tid):
    opening = money(r.uniform(1500, 9000))
    rows, balance, debits = [], opening, []
    day = d(r, span=200)
    for _ in range(r.randint(8, 12)):
        amount = money(r.uniform(-900, 1200))
        day += timedelta(days=r.randint(1, 3))
        balance += amount
        rows.append(
            [
                day.strftime("%d.%m.%Y"),
                r.choice(
                    ["Salary", "Refund", "Incoming transfer"] if amount > 0 else ["Card payment", "Fee", "Transfer"]
                ),
                f"{amount:.2f}",
                f"{balance:.2f}",
            ]
        )
        if amount < 0:
            debits.append((amount, day))
    largest = min(debits, key=lambda x: x[0]) if debits else (Decimal("0"), day)
    assert sum(1 for d in debits if d[0] == largest[0]) <= 1, f"{tid}: two debits tie for the largest"
    truth = {
        "opening_balance": float(opening),
        "closing_balance": float(balance),
        "largest_debit": float(-largest[0]),
        "largest_debit_date": largest[1].isoformat(),
    }

    def write(folder: Path):
        pdf_doc(
            folder / f"{tid}.pdf",
            "Account statement",
            [
                ("p", f"Account EE47 1000 0010 2014 {r.randint(1000, 9999)} &nbsp; Currency EUR"),
                ("p", f"Opening balance: {opening:.2f}"),
                ("table", [["Date", "Description", "Amount", "Balance"]] + rows),
                ("p", "Closing balance: see last row."),
            ],
        )
        return {"file": f"{tid}.pdf"}

    question = (
        "opening_balance and closing_balance of the account; largest_debit = the largest outgoing payment as a "
        "positive number; largest_debit_date = the date of that payment"
    )
    return "statement_pdf", truth, write, question


def sales_xlsx(r, tid):
    data = {(reg, q, p): r.randint(8, 95) * 1000 for reg in REGIONS for q in ("Q1", "Q2", "Q3", "Q4") for p in PRODUCTS}
    reg, prod, q = r.choice(REGIONS), r.choice(PRODUCTS), r.choice(["Q2", "Q3"])

    def region_total(x):
        return sum(v for (rg, qq, _), v in data.items() if rg == x and qq == q)

    best = max(REGIONS, key=region_total)
    if sorted(map(region_total, REGIONS))[-2] == region_total(best):  # a tie for the highest: make the answer unique
        data[(best, q, PRODUCTS[0])] += 1000
    truth = {
        "revenue": data[(reg, q, prod)],
        "product_total": sum(v for (_, _, p), v in data.items() if p == prod),
        "best_region": best,
    }

    def write(folder: Path):
        rows = [["Region", "Quarter", "Product", "Revenue EUR"]] + [[a, b, c, v] for (a, b, c), v in data.items()]
        xlsx_doc(
            folder / f"{tid}.xlsx", {"Sales": rows, "Notes": [["Figures are preliminary."], ["Source: CRM export"]]}
        )
        render = [
            ("table", [[str(x) for x in row] for row in rows[:25]]),
            ("table", [[str(x) for x in row] for row in rows[:1] + rows[25:]]),
        ]
        pdf_doc(folder / f"{tid}-render.pdf", f"{tid}.xlsx - sheet Sales", render)
        return {"file": f"{tid}.xlsx", "render": f"{tid}-render.pdf"}

    question = (
        f"revenue = revenue of product {prod} in region {reg} in {q}; product_total = total revenue of product "
        f"{prod} over all regions and quarters; best_region = the region with the highest total revenue in {q}"
    )
    return "sales_xlsx", truth, write, question


def budget_xlsx(r, tid):
    plan = {dep: r.randint(40, 220) * 1000 for dep in DEPARTMENTS}
    actual = {dep: int(plan[dep] * r.uniform(0.82, 1.22)) // 100 * 100 for dep in DEPARTMENTS}
    over = max(DEPARTMENTS, key=lambda x: actual[x] - plan[x])
    if sorted(actual[x] - plan[x] for x in DEPARTMENTS)[-2] == actual[over] - plan[over]:  # a tie: make it unique
        actual[over] += 100
    dep = r.choice(DEPARTMENTS)
    truth = {"overspend_department": over, "overspend_amount": actual[over] - plan[over], "actual": actual[dep]}

    def write(folder: Path):
        xlsx_doc(
            folder / f"{tid}.xlsx",
            {
                "Plan": [["Department", "Plan EUR"]] + [[k, v] for k, v in plan.items()],
                "Actual": [["Department", "Actual EUR"]] + [[k, v] for k, v in actual.items()],
            },
        )
        pdf_doc(
            folder / f"{tid}-render.pdf",
            f"{tid}.xlsx",
            [
                ("h", "Sheet: Plan"),
                ("table", [["Department", "Plan EUR"]] + [[k, str(v)] for k, v in plan.items()]),
                ("h", "Sheet: Actual"),
                ("table", [["Department", "Actual EUR"]] + [[k, str(v)] for k, v in actual.items()]),
            ],
        )
        return {"file": f"{tid}.xlsx", "render": f"{tid}-render.pdf"}

    question = (
        f"overspend_department = the department whose actual is furthest above plan; overspend_amount = by how much "
        f"(actual minus plan); actual = actual spend of {dep}"
    )
    return "budget_xlsx", truth, write, question


def kpi_deck(r, tid):
    mrr, churn, nps = r.randint(180, 900) * 1000, round(r.uniform(1.2, 5.8), 1), r.randint(18, 64)
    owner, initiative = (
        r.choice(PEOPLE),
        r.choice(["Self-serve onboarding", "EU data residency", "Usage-based pricing"]),
    )
    due = d(r)
    truth = {
        "mrr": mrr,
        "churn_percent": churn,
        "nps": nps,
        "initiative_owner": owner,
        "initiative_due": due.isoformat(),
    }

    def write(folder: Path):
        slides = [
            ("Quarterly business review", ["Prepared for the leadership team"], None),
            (
                "Key metrics",
                [],
                [
                    ["Metric", "Value"],
                    ["MRR (EUR)", f"{mrr:,}".replace(",", " ")],
                    ["Monthly churn", f"{churn}%"],
                    ["NPS", str(nps)],
                ],
            ),
            (
                "Initiatives",
                [],
                [
                    ["Initiative", "Owner", "Due"],
                    [initiative, owner, due.strftime("%d.%m.%Y")],
                    ["Partner portal", r.choice(PEOPLE), d(r).strftime("%d.%m.%Y")],
                ],
            ),
            ("Risks", ["Hiring is behind plan", "One large customer up for renewal"], None),
        ]
        pptx_doc(folder / f"{tid}.pptx", slides)
        blocks = []
        for title, bullets, table in slides:
            blocks += [("h", title)] + [("p", b) for b in bullets] + ([("table", table)] if table else [])
        pdf_doc(folder / f"{tid}-render.pdf", f"{tid}.pptx", blocks, landscape_page=True)
        return {"file": f"{tid}.pptx", "render": f"{tid}-render.pdf"}

    question = (
        f"mrr, churn_percent and nps from the key metrics; initiative_owner and initiative_due for the initiative "
        f'"{initiative}"'
    )
    return "kpi_deck_pptx", truth, write, question


def roadmap_deck(r, tid):
    items = r.sample(
        ["SSO login", "Mobile app", "Audit log", "Webhooks v2", "Usage reports", "German UI", "API rate limits"], 4
    )
    quarters = ["Q1", "Q2", "Q3", "Q4"]
    leads = r.sample(PEOPLE, 4)
    q = r.choice(quarters)
    i = quarters.index(q)
    truth = {"feature": items[i], "lead": leads[i], "features_total": 4}

    def write(folder: Path):
        slides = [
            ("2026 product roadmap", ["Draft for discussion"], None),
            ("Timeline", [f"{qq}: {it} (lead: {ld})" for qq, it, ld in zip(quarters, items, leads, strict=True)], None),
            ("Out of scope", ["On-premise version", "Offline mode"], None),
        ]
        pptx_doc(folder / f"{tid}.pptx", slides)
        blocks = []
        for title, bullets, _ in slides:
            blocks += [("h", title)] + [("p", b) for b in bullets]
        pdf_doc(folder / f"{tid}-render.pdf", f"{tid}.pptx", blocks, landscape_page=True)
        return {"file": f"{tid}.pptx", "render": f"{tid}-render.pdf"}

    question = f"feature = what ships in {q}; lead = who leads it; features_total = number of features on the timeline"
    return "roadmap_pptx", truth, write, question


def contract(r, tid):
    provider, client = r.sample(COMPANIES, 2)
    start = d(r)
    fee, notice = r.choice([1200, 2400, 3900, 5600]), r.choice([30, 60, 90])
    law = r.choice(["Estonia", "Finland", "Sweden", "Latvia"])
    truth = {
        "provider": provider,
        "client": client,
        "effective_date": start.isoformat(),
        "monthly_fee": fee,
        "notice_days": notice,
        "governing_law": law,
    }
    fee_text = f"{fee:,}".replace(",", " ")
    clauses = [
        f"This agreement is made between {provider} (the Provider) and {client} (the Client).",
        f"1. Term. The agreement takes effect on {start:%d %B %Y} and continues until terminated.",
        f"2. Fees. The Client pays a monthly fee of EUR {fee_text} plus VAT, invoiced in advance.",
        f"3. Termination. Either party may terminate with {notice} days' written notice.",
        "4. Confidentiality. Both parties keep the other party's information confidential.",
        f"5. Governing law. This agreement is governed by the laws of {law}.",
    ]

    def write(folder: Path):
        docx_doc(folder / f"{tid}.docx", "Services Agreement", clauses)
        pdf_doc(folder / f"{tid}-render.pdf", "Services Agreement", [("p", c) for c in clauses])
        return {"file": f"{tid}.docx", "render": f"{tid}-render.pdf"}

    return "contract_docx", truth, write


def minutes(r, tid):
    attendees = r.sample(PEOPLE, r.randint(3, 6))
    decision = r.choice(["move the release to Thursday", "drop the legacy export", "hire a contractor for QA"])
    owner = r.choice(attendees)
    due = d(r)
    truth = {"attendees": len(attendees), "decision": decision, "action_owner": owner, "action_due": due.isoformat()}

    def write(folder: Path):
        table = [
            ["Action", "Owner", "Due"],
            ["Prepare the rollout checklist", owner, due.strftime("%d.%m.%Y")],
            ["Update the status page", r.choice(attendees), d(r).strftime("%d.%m.%Y")],
        ]
        paras = [
            f"Attendees: {', '.join(attendees)}.",
            "Agenda: release status, QA capacity, customer feedback.",
            f"Decision: the team agreed to {decision}.",
            "Actions:",
        ]
        docx_doc(folder / f"{tid}.docx", "Weekly meeting minutes", paras, table)
        pdf_doc(folder / f"{tid}-render.pdf", "Weekly meeting minutes", [("p", p) for p in paras] + [("table", table)])
        return {"file": f"{tid}.docx", "render": f"{tid}-render.pdf"}

    question = (
        "attendees = number of attendees; decision = the decision, as written after 'the team agreed to'; "
        "action_owner and action_due for 'Prepare the rollout checklist'"
    )
    return "minutes_docx", truth, write, question


def delivery_note(r, tid):
    number, sender, receiver = f"DN-{r.randint(10000, 99999)}", *r.sample(COMPANIES, 2)
    parcels, weight = r.randint(1, 14), round(r.uniform(2, 380), 1)
    shipped = d(r)
    truth = {
        "note_number": number,
        "receiver": receiver,
        "parcels": parcels,
        "weight_kg": weight,
        "ship_date": shipped.isoformat(),
    }

    def write(folder: Path):
        pdf_doc(
            folder / f"{tid}.pdf",
            "DELIVERY NOTE",
            [
                (
                    "table",
                    [
                        ["Note no.", number],
                        ["Sender", sender],
                        ["Receiver", receiver],
                        ["Ship date", f"{shipped:%d.%m.%Y}"],
                        ["Parcels", str(parcels)],
                        ["Total weight", f"{weight} kg"],
                    ],
                ),
                ("p", "Signature of driver: ____________________"),
            ],
        )
        png_from_pdf(folder / f"{tid}.pdf", folder / f"{tid}.png")
        return {"file": f"{tid}.png"}

    return "delivery_note_png", truth, write


def bar_chart(r, tid):
    labels = r.sample(["Tallinn", "Riga", "Vilnius", "Helsinki", "Stockholm", "Oslo"], 5)
    values = r.sample(range(12, 98), 5)
    top = labels[values.index(max(values))]
    truth = {"top_city": top, "top_value": max(values), "total": sum(values)}

    def write(folder: Path):
        pdf_doc(
            folder / f"{tid}.pdf", "Orders per city (thousands)", [("bars", list(zip(labels, values, strict=True)))]
        )
        png_from_pdf(folder / f"{tid}.pdf", folder / f"{tid}.png")
        return {"file": f"{tid}.png"}

    question = "top_city = city with the most orders; top_value = its value; total = sum of all bars"
    return "bar_chart_png", truth, write, question


def dashboard(r, tid):
    uptime, p95, errors, users = (
        round(r.uniform(97.0, 99.99), 2),
        r.randint(80, 900),
        r.randint(0, 60),
        r.randint(800, 9000),
    )
    truth = {"uptime_percent": uptime, "p95_ms": p95, "errors_per_min": errors, "active_users": users}

    def write(folder: Path):
        pdf_doc(
            folder / f"{tid}.pdf",
            "Service health - last 24h",
            [
                (
                    "tiles",
                    [
                        ("Uptime", f"{uptime}%"),
                        ("p95 latency", f"{p95} ms"),
                        ("Errors/min", str(errors)),
                        ("Active users", str(users)),
                    ],
                )
            ],
        )
        png_from_pdf(folder / f"{tid}.pdf", folder / f"{tid}.png")
        return {"file": f"{tid}.png"}

    return "dashboard_png", truth, write


TEXT_TEMPLATES = [invoice, statement, sales_xlsx, budget_xlsx, kpi_deck, roadmap_deck, contract, minutes]
IMAGE_TEMPLATES = [delivery_note, bar_chart, dashboard]


EXT = {
    "invoice_pdf": "pdf",
    "statement_pdf": "pdf",
    "sales_xlsx": "xlsx",
    "budget_xlsx": "xlsx",
    "kpi_deck_pptx": "pptx",
    "roadmap_pptx": "pptx",
    "contract_docx": "docx",
    "minutes_docx": "docx",
    "delivery_note_png": "png",
    "bar_chart_png": "png",
    "dashboard_png": "png",
}


def same_document(old: Path, new: Path) -> bool:
    """Same content as a model sees it. A file is replaced only when that changes: its bytes are part of the pack
    fingerprint, so a needless rewrite would hide every earlier result of the pack."""
    from PIL import Image

    from local_verdict.documents import to_data_uris, to_text

    if not old.is_file():
        return False
    if old.read_bytes() == new.read_bytes():
        return True
    if new.suffix in (".xlsx", ".pptx", ".docx"):
        return to_text(old) == to_text(new)
    if new.suffix == ".pdf":
        return to_text(old) == to_text(new) and to_data_uris(old) == to_data_uris(new)
    if new.suffix == ".png":
        with Image.open(old) as a, Image.open(new) as b:
            return a.size == b.size and a.convert("RGB").tobytes() == b.convert("RGB").tobytes()
    return False


def place(new: Path, dest: Path, force: bool = False) -> None:
    """Copy a freshly generated file into a pack if its content changed, or always with force."""
    if force or not same_document(dest, new):
        shutil.copyfile(new, dest)


def build(write_files: bool = False, force: bool = False) -> tuple[list[dict], list[dict]]:
    """Returns (text tasks, vision tasks). With write_files, (re)writes the files into both packs first;
    force rewrites every file, not only changed ones.

    Tasks carry the sha256 of each file's converted text, so a changed file shows up in `build.py --check`.
    """
    from local_verdict.documents import to_text

    folders = {p: PACKS / p / "files" for p in (TEXT, VISION)}
    text_tasks, vision_tasks = [], []
    for ti, template_fn in enumerate(TEXT_TEMPLATES + IMAGE_TEMPLATES):
        for k in range(PER):
            idx = ti * PER + k + 1
            tid = f"doc-{idx:03d}"
            template, truth, write, *question = template_fn(rng("extract-docs", idx), tid)
            ext = EXT[template]
            image_only = ext == "png"
            name = f"{tid}.{ext}"
            render = f"{tid}-render.pdf" if ext in ("xlsx", "pptx", "docx") else name
            if write_files:  # one write, so both packs show the very same document
                for folder in folders.values():
                    folder.mkdir(parents=True, exist_ok=True)
                with tempfile.TemporaryDirectory() as stage:
                    write(Path(stage))
                    if not image_only:
                        place(Path(stage) / name, folders[TEXT] / name, force)
                    place(Path(stage) / render, folders[VISION] / render, force)
            prompt = INSTR.format(keys=", ".join(truth)) + (
                f"\nWhat each key means: {question[0]}." if question else ""
            )
            first = next(iter(truth))
            value = truth[first]
            wrong = value + 1 if isinstance(value, int | float) and not isinstance(value, bool) else f"{value} x"
            meta = {"template": template, "format": ext}
            if not image_only:
                meta["text_sha"] = hashlib.sha256(to_text(folders[TEXT] / name).encode()).hexdigest()[:16]
            else:
                meta["image_sha"] = hashlib.sha256((folders[VISION] / name).read_bytes()).hexdigest()[:16]
            base = {
                "id": tid,
                "input": prompt,
                "target": json.dumps(truth, ensure_ascii=False),
                "cheats": [json.dumps({**truth, first: wrong}, ensure_ascii=False), "{}"],
                "metadata": meta,
            }
            if not image_only:
                text_tasks.append({**base, "files": [f"files/{name}"]})
            vision_tasks.append({**base, "files": [f"files/{render}"]})
    return text_tasks, vision_tasks


if __name__ == "__main__":
    from common import write_pack

    text, vision = build(write_files=True)
    print(write_pack(TEXT, text), write_pack(VISION, vision))
