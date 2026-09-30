"""The Balanga City Pest & Disease Outlook as a real PDF file (A4).

Renders the SAME dict app.outlook_report.build() returns for the printable
page, so the page and the PDF can never disagree about a number. Layout only:
no data is looked up or computed here.

Uses ReportLab's built-in Helvetica, which needs no font files on the server.
Helvetica covers Latin-1/WinAnsi (dashes, degree sign, Filipino ñ); any other
character in free text is replaced rather than drawn as a black box.
"""
from io import BytesIO
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (KeepTogether, Paragraph, SimpleDocTemplate,
                                Spacer, Table, TableStyle)

GREEN = colors.HexColor('#1f7a3a')
MUTED = colors.HexColor('#5f6b66')
RULE = colors.HexColor('#cfd8d3')
SOFT = colors.HexColor('#eef5f0')

_WINANSI_EXTRA = set('—–‘’“”•…€™°±×÷ñÑ')


def _clean(text):
    """Escape for ReportLab markup and drop characters Helvetica can't draw."""
    out = []
    for ch in str(text if text is not None else ''):
        if ord(ch) < 256 or ch in _WINANSI_EXTRA:
            out.append(ch)
        elif ch in '≥':
            out.append('>=')
        elif ch in '≤':
            out.append('<=')
        elif ch in '→':
            out.append('->')
        else:
            out.append('?')
    return escape(''.join(out))


def _styles():
    base = getSampleStyleSheet()
    s = {
        'title': ParagraphStyle('title', parent=base['Title'], fontSize=17,
                                leading=21, textColor=GREEN, spaceAfter=2),
        'sub': ParagraphStyle('sub', parent=base['Normal'], fontSize=9.5,
                              textColor=MUTED, alignment=TA_CENTER),
        'h2': ParagraphStyle('h2', parent=base['Heading2'], fontSize=13,
                             leading=16, textColor=GREEN, spaceBefore=10,
                             spaceAfter=4),
        'h3': ParagraphStyle('h3', parent=base['Heading3'], fontSize=10.5,
                             leading=13, spaceBefore=6, spaceAfter=2),
        'body': ParagraphStyle('body', parent=base['Normal'], fontSize=9.5,
                               leading=12.5),
        'small': ParagraphStyle('small', parent=base['Normal'], fontSize=8,
                                leading=10, textColor=MUTED),
        'bullet': ParagraphStyle('bullet', parent=base['Normal'], fontSize=9.5,
                                 leading=12.5, leftIndent=10, bulletIndent=2),
        'cell': ParagraphStyle('cell', parent=base['Normal'], fontSize=8.5,
                               leading=10.5),
    }
    return s


def _p(text, style):
    return Paragraph(_clean(text), style)


def _bullets(lines, s):
    return [Paragraph(_clean(line), s['bullet'], bulletText='•')
            for line in lines if line]


def _crop_block(c, report, s):
    t = report['t']
    out = [_p(c['display'], s['h2'])]

    usual = c['usual']
    heading = (t['usual'].format(when=report['month_name'])
               if report['month'] else t['usual_year'])
    out.append(_p(heading, s['h3']))
    if usual.get('available'):
        out += _bullets([x['text'] for x in usual['top']], s)
        out += _bullets([usual.get('severity_text')] + list(usual.get('seasons') or []), s)
        out.append(_p(usual['model_ref'], s['small']))
    else:
        out.append(_p(t['unavailable'].format(why=usual.get('why', '')), s['body']))

    off = c['official']
    out.append(_p(t['official'], s['h3']))
    if off.get('scope'):
        out.append(_p(off['scope'], s['small']))
    if off.get('pests'):
        for pest in off['pests']:
            line = '<b>%s</b>' % _clean(pest['pest'])
            if pest.get('threshold'):
                line += ' — %s: %s' % (_clean(t['threshold']),
                                       _clean(pest['threshold']))
            out.append(Paragraph(line, s['body']))
            out += _bullets(['%s: %s' % (r['period'], r['text'])
                             for r in pest['rows']] + [pest.get('trend')], s)
    else:
        out.append(_p(off.get('empty') or off.get('text') or '', s['body']))

    fc = c['forecast']
    out.append(_p(t['forecast'], s['h3']))
    out.append(_p(fc.get('text', ''), s['body']))
    if fc.get('seasons'):
        out += _bullets(fc['seasons']['lines'], s)
        if fc['seasons'].get('tested'):
            out.append(_p(fc['seasons']['tested'], s['small']))
    if fc.get('note'):
        out.append(_p(fc['note'], s['small']))

    pr = c['predictions']
    out.append(_p(t['predictions'], s['h3']))
    if pr.get('scope'):
        out.append(_p(pr['scope'], s['small']))
    if pr.get('rows'):
        data = [[_p(t['col_barangay'], s['cell']), _p(t['col_count'], s['cell']),
                 _p(t['col_top_pest'], s['cell']), _p(t['col_high'], s['cell'])]]
        for r in pr['rows']:
            data.append([_p(r['barangay'], s['cell']), _p(r['count'], s['cell']),
                         _p(r['top_pest'], s['cell']), _p(r['high'], s['cell'])])
        table = Table(data, colWidths=[55 * mm, 28 * mm, 60 * mm, 28 * mm],
                      repeatRows=1)
        table.setStyle(TableStyle([
            ('BACKGROUND', (0, 0), (-1, 0), SOFT),
            ('LINEBELOW', (0, 0), (-1, -1), 0.4, RULE),
            ('VALIGN', (0, 0), (-1, -1), 'TOP'),
            ('TOPPADDING', (0, 0), (-1, -1), 2),
            ('BOTTOMPADDING', (0, 0), (-1, -1), 2),
        ]))
        out.append(table)
    else:
        out.append(_p(pr.get('empty') or pr.get('text') or '', s['body']))

    act = c['actions']
    out.append(_p(t['actions'], s['h3']))
    for item in act.get('items') or []:
        head = '<b>%s</b> (%s: %s) — %s' % (
            _clean(item['pest']), _clean(t['sev_label']),
            _clean(t['sev_' + item['severity']]), _clean(item['basis']))
        out.append(Paragraph(head, s['body']))
        if item.get('advice'):
            out.append(_p(item['advice'], s['body']))
        if item.get('advice_lang') and item.get('advice'):
            out.append(_p(item['advice_lang'], s['small']))
        if item.get('threshold'):
            out.append(_p('%s: %s' % (t['threshold'], item['threshold']), s['small']))
    if act.get('general'):
        out.append(_p(act['general'], s['body']))
    return out


def render(report):
    """PDF bytes for one built report."""
    s = _styles()
    t = report['t']
    buf = BytesIO()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('Helvetica', 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(18 * mm, 10 * mm, _plain('%s — %s' % (
            t['title'], report['period_label'])))
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm,
                               '%s %d' % (_plain(t['page']), doc.page))
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm,
        topMargin=16 * mm, bottomMargin=18 * mm,
        title='%s — %s' % (t['title'], report['period_label']),
        author='PestDSS Balanga')

    story = [
        _p(t['title'], s['title']),
        _p('%s  |  %s' % (t['subtitle'], t['prepared_for']), s['sub']),
        Spacer(1, 3 * mm),
    ]
    meta = '%s: %s &nbsp;&nbsp; %s: %s' % (
        _clean(t['period']), _clean(report['period_label']),
        _clean(t['generated']), _clean(report['generated_at']))
    if report.get('generated_by'):
        meta += ' %s %s' % (_clean(t['by']), _clean(report['generated_by']))
    story.append(Paragraph(meta, s['sub']))
    story.append(Spacer(1, 4 * mm))

    glance = [_p(t['glance'], s['h3'])] + _bullets(report['glance'], s)
    if report['weather'].get('text'):
        glance += [_p(t['weather'], s['h3']), _p(report['weather']['text'], s['body'])]
    box = Table([[glance]], colWidths=[A4[0] - 36 * mm])
    box.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), SOFT),
        ('BOX', (0, 0), (-1, -1), 0.6, RULE),
        ('LEFTPADDING', (0, 0), (-1, -1), 8), ('RIGHTPADDING', (0, 0), (-1, -1), 8),
        ('TOPPADDING', (0, 0), (-1, -1), 4), ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    story.append(box)

    for c in report['crops']:
        block = _crop_block(c, report, s)
        story.append(KeepTogether(block[:4]))
        story += block[4:]

    story.append(_p(t['notes'], s['h2']))
    story += _bullets(report['notes'], s)

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


def _plain(text):
    """Canvas strings take no markup: same filtering as _clean, unescaped."""
    return ''.join(ch if (ord(ch) < 256 or ch in _WINANSI_EXTRA) else '?'
                   for ch in str(text))
