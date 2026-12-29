"""
CSV and branded PDF report generators for TaskFlow using Python stdlib `csv`
and ReportLab (`reportlab`). All queries strictly respect user permissions.
"""

import csv
import io
from django.http import HttpResponse
from django.utils import timezone
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle


NAVY = colors.HexColor('#172554')
INDIGO = colors.HexColor('#6366F1')
SLATE = colors.HexColor('#64748B')
LIGHT_BG = colors.HexColor('#F8FAFC')
BORDER = colors.HexColor('#E2E8F0')


def csv_response(filename, headers, rows):
    """Build a downloadable UTF-8 CSV HttpResponse."""
    response = HttpResponse(content_type='text/csv; charset=utf-8')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    writer = csv.writer(response)
    writer.writerow(headers)
    for row in rows:
        writer.writerow(row)
    return response


def build_pdf_report(filename, title, subtitle, stats_pairs, table_headers, table_rows, use_landscape=False):
    """Build a clean, branded TaskFlow PDF report using ReportLab."""
    buffer = io.BytesIO()
    page_size = landscape(A4) if use_landscape else A4
    doc = SimpleDocTemplate(
        buffer,
        pagesize=page_size,
        rightMargin=1.5 * cm,
        leftMargin=1.5 * cm,
        topMargin=1.5 * cm,
        bottomMargin=1.5 * cm,
        title=title,
    )

    styles = getSampleStyleSheet()
    brand_style = ParagraphStyle(
        'TFBrand', parent=styles['Normal'], fontName='Helvetica-Bold',
        fontSize=11, textColor=INDIGO, spaceAfter=2,
    )
    title_style = ParagraphStyle(
        'TFTitle', parent=styles['Heading1'], fontName='Helvetica-Bold',
        fontSize=20, textColor=NAVY, spaceAfter=4,
    )
    meta_style = ParagraphStyle(
        'TFMeta', parent=styles['Normal'], fontSize=9, textColor=SLATE, spaceAfter=12,
    )
    cell_style = ParagraphStyle(
        'TFCell', parent=styles['Normal'], fontSize=8.5, leading=11, textColor=colors.HexColor('#0F172A'),
    )
    header_cell_style = ParagraphStyle(
        'TFHeaderCell', parent=styles['Normal'], fontName='Helvetica-Bold',
        fontSize=8.5, textColor=colors.white,
    )

    elements = [
        Paragraph('TASKFLOW — PROJECT MANAGEMENT PLATFORM', brand_style),
        Paragraph(title, title_style),
        Paragraph(f"{subtitle}  |  Generated on {timezone.localtime().strftime('%B %d, %Y at %H:%M')}", meta_style),
    ]

    if stats_pairs:
        stat_data = [
            [Paragraph(f'<font size="7.5" color="#64748B">{label}</font><br/><b><font size="13" color="#172554">{value}</font></b>', cell_style)
             for label, value in stats_pairs]
        ]
        avail_w = page_size[0] - 3 * cm
        col_w = avail_w / len(stats_pairs)
        stat_table = Table(stat_data, colWidths=[col_w] * len(stats_pairs))
        stat_table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, -1), LIGHT_BG),
            ('BOX', (0, 0), (-1, -1), 0.75, BORDER),
            ('INNERGRID', (0, 0), (-1, -1), 0.5, BORDER),
            ('TOPPADDING', (0, 0), (-1, -1), 8),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
            ('LEFTPADDING', (0, 0), (-1, -1), 10),
            ('RIGHTPADDING', (0, 0), (-1, -1), 10),
            ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ]))
        elements.append(stat_table)
        elements.append(Spacer(1, 0.6 * cm))

    data = [[Paragraph(str(h), header_cell_style) for h in table_headers]]
    for row in table_rows:
        data.append([Paragraph(str(c) if c is not None else '', cell_style) for c in row])

    avail_w = page_size[0] - 3 * cm
    data_table = Table(data, colWidths=[avail_w / len(table_headers)] * len(table_headers), repeatRows=1)
    data_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), NAVY),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, LIGHT_BG]),
        ('GRID', (0, 0), (-1, -1), 0.4, BORDER),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
        ('LEFTPADDING', (0, 0), (-1, -1), 7),
        ('RIGHTPADDING', (0, 0), (-1, -1), 7),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    elements.append(data_table)

    doc.build(elements)
    buffer.seek(0)
    response = HttpResponse(buffer.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
