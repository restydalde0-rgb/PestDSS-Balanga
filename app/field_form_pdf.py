"""Printable blank Field Observation Form (A4 PDF), one per crop.

What a technician carries to the field. Every box on it maps to a field on the
Field Observations page, in the same order, so typing a filled form in is a
straight copy. The crop's own pest / disease list and growth stages are printed
as tick boxes, with the Agriculture Office's action thresholds beside the pests
that have one.

Deliberately NO box for the farmer's or landowner's name or RSBSA number (see
app/field_observations.py): the place is the barangay plus the Farm Map parcel
number.
"""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

GREEN = colors.HexColor('#1f7a3a')
RULE = colors.HexColor('#9aa39f')
SOFT = colors.HexColor('#eef5f0')


def _styles():
    base = getSampleStyleSheet()
    return {
        'title': ParagraphStyle('t', parent=base['Title'], fontSize=15, leading=18,
                                textColor=GREEN, spaceAfter=0),
        'sub': ParagraphStyle('s', parent=base['Normal'], fontSize=8.5, leading=11,
                              textColor=colors.HexColor('#5f6b66'), alignment=1),
        'label': ParagraphStyle('l', parent=base['Normal'], fontSize=8.5, leading=10.5,
                                fontName='Helvetica-Bold'),
        'cell': ParagraphStyle('c', parent=base['Normal'], fontSize=8.5, leading=11),
        'small': ParagraphStyle('sm', parent=base['Normal'], fontSize=7.5, leading=9.5,
                                textColor=colors.HexColor('#3f4a45')),
    }


def _p(text, style):
    return Paragraph(escape(str(text)), style)


def _ticks(items, s, per_row=3, note=None):
    """A grid of '[  ] item' tick boxes."""
    cells = []
    for item in items:
        label = '[&nbsp;&nbsp;&nbsp;] ' + escape(item)
        if note and note.get(item):
            label += ' <font size="6.5" color="#5f6b66">(act at %s)</font>' % escape(note[item])
        cells.append(Paragraph(label, s['cell']))
    rows = [cells[i:i + per_row] for i in range(0, len(cells), per_row)]
    for r in rows:
        r += [''] * (per_row - len(r))
    return rows


def _field_table(rows, widths, s, heights=None):
    t = Table(rows, colWidths=widths, rowHeights=heights)
    t.setStyle(TableStyle([
        ('GRID', (0, 0), (-1, -1), 0.5, RULE),
        ('BACKGROUND', (0, 0), (0, -1), SOFT),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5), ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
    ]))
    return t


def render(opts):
    """PDF bytes of the blank form for one crop (opts = field_observations.options)."""
    s = _styles()
    buf = BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm,
                            topMargin=12 * mm, bottomMargin=12 * mm,
                            title='Field Observation Form — %s' % opts['crop'],
                            author='PestDSS Balanga')
    W = A4[0] - 30 * mm
    L = 42 * mm
    crop = opts['crop']
    story = [
        _p('Pest & Disease Field Observation Form — %s' % crop, s['title']),
        _p('City of Balanga, Bataan  |  PestDSS Balanga  |  One form per sighting. '
           'Type it in later under Reports > Field Observations.', s['sub']),
        Spacer(1, 4 * mm),
    ]

    story.append(_field_table([
        [_p('1. Date observed', s['label']), _p('_____ / _____ / ________   (month / day / year)', s['cell'])],
        [_p('2. Barangay', s['label']), ''],
        [_p('3. Farm Map parcel no.', s['label']),
         _p('#__________   (optional: the parcel number shown on the Farm Map. '
            'Do not write the farmer\'s name or RSBSA number.)', s['small'])],
    ], [L, W - L], s))
    story.append(Spacer(1, 3 * mm))

    story.append(_p('4. Growth stage (tick one)', s['label']))
    story.append(Spacer(1, 1 * mm))
    t = Table(_ticks(opts['stages'], s, per_row=4), colWidths=[W / 4] * 4)
    t.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.5, RULE),
                           ('TOPPADDING', (0, 0), (-1, -1), 4),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]))
    story += [t, Spacer(1, 3 * mm)]

    story.append(_p('5. Pest or disease seen (tick one)', s['label']))
    story.append(Spacer(1, 1 * mm))
    t = Table(_ticks(opts['pests'], s, per_row=2, note=opts.get('thresholds')),
              colWidths=[W / 2] * 2)
    t.setStyle(TableStyle([('BOX', (0, 0), (-1, -1), 0.5, RULE),
                           ('TOPPADDING', (0, 0), (-1, -1), 4),
                           ('BOTTOMPADDING', (0, 0), (-1, -1), 4)]))
    story += [t, Spacer(1, 3 * mm)]

    story.append(_field_table([
        [_p('6. Severity (tick one)', s['label']),
         Paragraph('[&nbsp;&nbsp;&nbsp;] <b>Low</b> — a few plants, below the action threshold<br/>'
                   '[&nbsp;&nbsp;&nbsp;] <b>Moderate</b> — spreading, near the threshold<br/>'
                   '[&nbsp;&nbsp;&nbsp;] <b>High</b> — at or above the threshold, or widespread damage',
                   s['cell'])],
        [_p('7. Count (optional)', s['label']),
         _p('__________  per  ____________________   (e.g. 3 insects per sq.m, 6 larvae per plant)', s['cell'])],
        [_p('8. Area affected', s['label']), _p('__________ hectares (optional)', s['cell'])],
    ], [L, W - L], s))
    story.append(Spacer(1, 3 * mm))

    story.append(_p('9. Weather this month (optional — leave blank to use the system\'s '
                    'historical monthly weather)', s['label']))
    story.append(Spacer(1, 1 * mm))
    wt = Table([[_p('Avg temp (°C)', s['small']), _p('Max temp (°C)', s['small']),
                 _p('Min temp (°C)', s['small']), _p('Humidity (%)', s['small']),
                 _p('Rainfall, month total (mm)', s['small'])],
                ['', '', '', '', '']], colWidths=[W / 5] * 5, rowHeights=[None, 9 * mm])
    wt.setStyle(TableStyle([('GRID', (0, 0), (-1, -1), 0.5, RULE),
                            ('BACKGROUND', (0, 0), (-1, 0), SOFT)]))
    story += [wt, Spacer(1, 3 * mm)]

    story.append(_field_table([
        [_p('10. Action taken', s['label']), ''],
        [_p('11. Notes', s['label']), ''],
        [_p('12. Observed by', s['label']), _p('Name: ______________________________   '
                                               'Signature: ________________', s['cell'])],
    ], [L, W - L], s, heights=[16 * mm, 16 * mm, None]))     # room to write

    story.append(Spacer(1, 3 * mm))
    story.append(_p('Personal details of farmers are not collected on this form (Data Privacy '
                    'Act, RA 10173). Action thresholds are from the City Agriculture Office\'s '
                    'outbreak records where one exists.', s['small']))
    doc.build(story)
    return buf.getvalue()
