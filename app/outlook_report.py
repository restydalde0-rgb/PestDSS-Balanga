"""Balanga City Pest & Disease Outlook -- a localized report for one month or
one year.

WHAT IT IS
A post-defense revision ("localized report", "report generated download",
"paper printed"). One report gathers, for a chosen period, everything the
system knows about pest and disease pressure in Balanga City, per crop:

  * what usually happens in that month (from the crop's observation table),
  * the City Agriculture Office's official outbreak records for the season,
  * the live forecast for the period,
  * the monthly climate averages for Balanga (NASA POWER, 1991-2020),
  * the predictions saved for the period, broken down by barangay,
  * recommended actions for the pests most likely to matter,
  * plain data notes: what is real, what is generated, what the forecast is.

"Localized" means Balanga-specific data, by barangay where the data allows,
in English or Filipino.

HONESTY RULES THIS MODULE KEEPS
  * The crop observation tables are overwhelmingly GENERATED (agronomy rules
    over real NASA POWER weather); only a handful of rows are real field
    records. Everything drawn from them is labelled "model reference data" and
    the real-row count is stated.
  * Those tables and the official records are city-wide. Only the saved
    predictions carry a barangay, so only that section is per barangay, and
    the report says so instead of implying more.
  * The forecast projects the monthly NUMBER OF RECORDED OBSERVATIONS, not
    outbreaks, and is stated as such.
  * Absent data is said to be absent. Nothing is filled in.

READ-ONLY. It reads datasets, the registry and predictions; it writes nothing.
build() never raises for a data problem: a section that cannot be built says
why and the rest of the report still renders.
"""
import os
from datetime import datetime

CROPS = (('Rice', 'rice'), ('Mango', 'mango'), ('Eggplant', 'eggplant'))
LANGS = ('en', 'fil')
PERIODS = ('month', 'year')

SEVERITIES = ('Low', 'Moderate', 'High')
_SEV_FROM_CODE = {0: 'Low', 1: 'Moderate', 2: 'High'}

MONTHS = {
    'en': ['January', 'February', 'March', 'April', 'May', 'June', 'July',
           'August', 'September', 'October', 'November', 'December'],
    'fil': ['Enero', 'Pebrero', 'Marso', 'Abril', 'Mayo', 'Hunyo', 'Hulyo',
            'Agosto', 'Setyembre', 'Oktubre', 'Nobyembre', 'Disyembre'],
}
#: Crop names as a Filipino reader would say them; the dataset name follows
#: in brackets so the report still matches the rest of the system.
CROP_NAMES = {
    'en': {'Rice': 'Rice', 'Mango': 'Mango', 'Eggplant': 'Eggplant'},
    'fil': {'Rice': 'Palay (Rice)', 'Mango': 'Mangga (Mango)',
            'Eggplant': 'Talong (Eggplant)'},
}

_MONTH_ABBR = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep',
               'Oct', 'Nov', 'Dec']

#: Every sentence the report prints, in both languages. Pest names, barangay
#: names and the per-pest advice paragraphs (app/prediction_analysis) stay in
#: English -- the advice exists only in English, and the report says so.
TEXT = {
    'en': {
        'title': 'Balanga City Pest & Disease Outlook',
        'subtitle': 'City of Balanga, Bataan',
        'prepared_for': 'Prepared for the City Agriculture Office of Balanga',
        'period': 'Period',
        'generated': 'Generated',
        'by': 'by',
        'glance': 'At a glance',
        'crop_section': '{crop}',
        'usual': 'What usually happens in {when}',
        'usual_year': 'What usually happens during the year',
        'usual_line': '{pest} — seen in {share}% of {when_short} records',
        'usual_line_year': '{pest} — {share}% of all records',
        'severity_mix': 'Usual severity: {low}% low, {mod}% moderate, {high}% high',
        'model_ref': ('Model reference data: {n} records, of which {real} are '
                      'real field records; the rest are generated from agronomy '
                      'rules over real NASA POWER weather.'),
        'season_top': '{season}: most often {pest}',
        'official': 'Official outbreak records (City Agriculture Office)',
        'official_scope_month': 'Records from the same season ({season}).',
        'official_scope_year': 'Records for {year}.',
        'official_none_month': 'No official record for this crop in the {season}.',
        'official_none_year': ('No official record for this crop in {year}. '
                               'Latest on record: {latest}.'),
        'official_none_at_all': 'No official records for this crop.',
        'threshold': 'Action threshold',
        'area': '{area} ha affected',
        'trend_up': 'Rising: {last} ha in the latest season vs {prev} ha before.',
        'trend_down': 'Falling: {last} ha in the latest season vs {prev} ha before.',
        'trend_flat': 'Unchanged from the season before ({last} ha).',
        'forecast': 'Forecast',
        'forecast_month': ('About {point} recorded observations expected in '
                           '{when} (80% range: {lo}–{hi}).'),
        'forecast_year': ('About {point} recorded observations expected across '
                          '{n} month(s) of {year} covered by the forecast.'),
        'forecast_outside': ('{when} is outside the live forecast\'s window '
                             '({start} to {end}).'),
        'forecast_none': 'No live forecast for this crop.',
        'forecast_season': '{season}: about {point} (80% range: {lo}–{hi}).',
        'forecast_season_wet': 'Wet season (June–November)',
        'forecast_season_dry': 'Dry season months (January–May and December)',
        'forecast_season_test': ('Tested on {n} past seasons, season totals were '
                                 'off by about {mae} records ({pct}%) on average, '
                                 'and the real total fell inside the 80% range in '
                                 '{held} of them.'),
        'forecast_note': ('The forecast projects how many observations are '
                          'likely to be recorded, not whether an outbreak will '
                          'happen. Method: {method}.'),
        'weather': 'Usual weather (NASA POWER averages for Balanga, 1991–2020)',
        'weather_month': ('{when}: about {rain} mm of rain, {tmin}–{tmax} °C '
                          '(mean {tmean} °C).'),
        'weather_year': ('About {rain} mm of rain across the year. Wettest: '
                         '{wet}. Driest: {dry}.'),
        'season_wet': 'Wet Season (June–November)',
        'season_dry': 'Dry Season (December–May)',
        'wet_short': 'Wet Season',
        'dry_short': 'Dry Season',
        'predictions': 'Predictions saved for this period, by barangay',
        'predictions_scope_month': ('Predictions for {month} saved during '
                                    '{year}.'),
        'predictions_scope_year': 'Predictions saved during {year}.',
        'predictions_none': 'No predictions were saved for this period.',
        'col_barangay': 'Barangay',
        'col_count': 'Predictions',
        'col_top_pest': 'Most predicted',
        'col_high': 'High severity',
        'actions': 'Recommended actions',
        'action_basis_pred': 'based on the most predicted pest this period',
        'action_basis_usual': 'based on the pest most often seen in this period',
        'advice_lang': '',
        'monitor': ('Scout fields weekly during this period and confirm any '
                    'prediction against actual symptoms before treatment.'),
        'glance_watch': 'Pests to watch for {crop}: {pests}.',
        'glance_preds': '{n} prediction(s) saved for this period, {high} high severity.',
        'glance_no_preds': 'No predictions saved for this period yet.',
        'glance_official': 'Official records: {pest} affected {area} ha in {period}.',
        'unavailable': 'Not available: {why}',
        'dataset_removed': 'the {crop} dataset has been removed from the system.',
        'not_in_dataset': ('{crops}: not in the current dataset, so this report '
                           'does not cover {them}.'),
        'them_one': 'it', 'them_many': 'them',
        'notes': 'About this report',
        'note_ref': ('"What usually happens" comes from model reference data that '
                     'is mostly generated, not from field records; use it as a '
                     'guide to typical conditions only.'),
        'note_city': ('The observation data, official records and forecast cover '
                      'the whole city. Only the saved predictions are recorded '
                      'per barangay.'),
        'note_forecast': ('Forecasts project the number of recorded observations, '
                          'not outbreaks, and have not been validated against '
                          'field outcomes.'),
        'note_decision': ('This report supports decisions; it does not replace '
                          'field inspection or the Agriculture Office\'s advice.'),
        'print': 'Print',
        'download_pdf': 'Download PDF',
        'page': 'Page',
        'sev_label': 'expected severity',
        'sev_Low': 'Low', 'sev_Moderate': 'Moderate', 'sev_High': 'High',
        'back': 'Change period',
    },
    'fil': {
        'title': 'Pananaw sa Peste at Sakit ng Pananim sa Lungsod ng Balanga',
        'subtitle': 'Lungsod ng Balanga, Bataan',
        'prepared_for': 'Inihanda para sa Tanggapan ng Agrikultura ng Lungsod ng Balanga',
        'period': 'Panahon',
        'generated': 'Ginawa noong',
        'by': 'ni',
        'glance': 'Buod',
        'crop_section': '{crop}',
        'usual': 'Karaniwang nangyayari tuwing {when}',
        'usual_year': 'Karaniwang nangyayari sa loob ng taon',
        'usual_line': '{pest} — nakita sa {share}% ng mga tala tuwing {when_short}',
        'usual_line_year': '{pest} — {share}% ng lahat ng tala',
        'severity_mix': ('Karaniwang tindi: {low}% mababa, {mod}% katamtaman, '
                         '{high}% mataas'),
        'model_ref': ('Datos na sanggunian ng modelo: {n} na tala, {real} dito '
                      'ang totoong tala mula sa bukid; ang iba ay binuo mula sa '
                      'mga tuntuning agronomiya at totoong datos ng panahon ng '
                      'NASA POWER.'),
        'season_top': '{season}: kadalasang {pest}',
        'official': 'Opisyal na tala ng outbreak (Tanggapan ng Agrikultura ng Lungsod)',
        'official_scope_month': 'Mga tala mula sa parehong panahon ({season}).',
        'official_scope_year': 'Mga tala para sa {year}.',
        'official_none_month': 'Walang opisyal na tala para sa pananim na ito sa {season}.',
        'official_none_year': ('Walang opisyal na tala para sa pananim na ito sa '
                               '{year}. Pinakabagong tala: {latest}.'),
        'official_none_at_all': 'Walang opisyal na tala para sa pananim na ito.',
        'threshold': 'Hangganan bago kumilos',
        'area': '{area} ektarya ang apektado',
        'trend_up': ('Tumataas: {last} ektarya sa pinakabagong panahon kumpara '
                     'sa {prev} ektarya dati.'),
        'trend_down': ('Bumababa: {last} ektarya sa pinakabagong panahon kumpara '
                       'sa {prev} ektarya dati.'),
        'trend_flat': 'Walang pagbabago mula sa nakaraang panahon ({last} ektarya).',
        'forecast': 'Forecast',
        'forecast_month': ('Mga {point} na obserbasyon ang inaasahang maitala sa '
                           '{when} (saklaw na 80%: {lo}–{hi}).'),
        'forecast_year': ('Mga {point} na obserbasyon ang inaasahang maitala sa '
                          '{n} buwan ng {year} na saklaw ng forecast.'),
        'forecast_outside': ('Ang {when} ay labas sa saklaw ng kasalukuyang '
                             'forecast ({start} hanggang {end}).'),
        'forecast_none': 'Walang live na forecast para sa pananim na ito.',
        'forecast_season': '{season}: mga {point} (saklaw na 80%: {lo}–{hi}).',
        'forecast_season_wet': 'Tag-ulan (Hunyo–Nobyembre)',
        'forecast_season_dry': 'Mga buwan ng tag-araw (Enero–Mayo at Disyembre)',
        'forecast_season_test': ('Sinubok sa {n} nakaraang panahon: lumayo ang '
                                 'kabuuan bawat panahon nang mga {mae} tala ({pct}%) '
                                 'sa karaniwan, at pumasok ang tunay na kabuuan sa '
                                 'saklaw na 80% sa {held} sa mga ito.'),
        'forecast_note': ('Tinataya ng forecast kung ilang obserbasyon ang '
                          'maaaring maitala, hindi kung magkakaroon ng outbreak. '
                          'Paraan: {method}.'),
        'weather': 'Karaniwang panahon (katamtaman ng NASA POWER para sa Balanga, 1991–2020)',
        'weather_month': ('{when}: mga {rain} mm ng ulan, {tmin}–{tmax} °C '
                          '(karaniwang {tmean} °C).'),
        'weather_year': ('Mga {rain} mm ng ulan sa buong taon. Pinakamaulan: '
                         '{wet}. Pinakatuyo: {dry}.'),
        'season_wet': 'Tag-ulan (Hunyo–Nobyembre)',
        'season_dry': 'Tag-araw (Disyembre–Mayo)',
        'wet_short': 'Tag-ulan',
        'dry_short': 'Tag-araw',
        'predictions': 'Mga prediksyong naitala para sa panahong ito, bawat barangay',
        'predictions_scope_month': ('Mga prediksyon para sa {month} na naitala '
                                    'noong {year}.'),
        'predictions_scope_year': 'Mga prediksyong naitala noong {year}.',
        'predictions_none': 'Walang prediksyong naitala para sa panahong ito.',
        'col_barangay': 'Barangay',
        'col_count': 'Prediksyon',
        'col_top_pest': 'Pinakamadalas',
        'col_high': 'Mataas ang tindi',
        'actions': 'Mga inirerekomendang hakbang',
        'action_basis_pred': 'batay sa pinakamadalas na hinulaang peste sa panahong ito',
        'action_basis_usual': 'batay sa pesteng pinakamadalas makita sa panahong ito',
        'advice_lang': '(Ang detalyadong payo ay nasa Ingles.)',
        'monitor': ('Suriin ang mga bukid linggo-linggo sa panahong ito at '
                    'kumpirmahin ang anumang prediksyon batay sa aktuwal na '
                    'sintomas bago gumamit ng lunas.'),
        'glance_watch': 'Mga pesteng dapat bantayan sa {crop}: {pests}.',
        'glance_preds': ('{n} prediksyon ang naitala para sa panahong ito, {high} '
                         'ang mataas ang tindi.'),
        'glance_no_preds': 'Wala pang prediksyong naitala para sa panahong ito.',
        'glance_official': ('Opisyal na tala: {pest} ay nakaapekto sa {area} '
                            'ektarya noong {period}.'),
        'unavailable': 'Hindi makuha: {why}',
        'dataset_removed': 'inalis na sa sistema ang dataset ng {crop}.',
        'not_in_dataset': ('{crops}: wala sa kasalukuyang dataset, kaya hindi '
                           '{them} saklaw ng ulat na ito.'),
        'them_one': 'ito', 'them_many': 'ito',
        'notes': 'Tungkol sa ulat na ito',
        'note_ref': ('Ang "karaniwang nangyayari" ay mula sa datos na sanggunian '
                     'ng modelo na kadalasang binuo, hindi mula sa tala ng bukid; '
                     'gamitin lamang ito bilang gabay sa karaniwang kalagayan.'),
        'note_city': ('Ang datos ng obserbasyon, opisyal na tala at forecast ay '
                      'para sa buong lungsod. Ang mga naitalang prediksyon lamang '
                      'ang nakatala bawat barangay.'),
        'note_forecast': ('Tinataya ng forecast ang bilang ng maitatalang '
                          'obserbasyon, hindi outbreak, at hindi pa ito napapatunayan '
                          'laban sa aktuwal na nangyari sa bukid.'),
        'note_decision': ('Tumutulong ang ulat na ito sa pagpapasya; hindi nito '
                          'pinapalitan ang pagsusuri sa bukid o ang payo ng '
                          'Tanggapan ng Agrikultura.'),
        'print': 'I-print',
        'download_pdf': 'I-download ang PDF',
        'page': 'Pahina',
        'sev_label': 'inaasahang tindi',
        'sev_Low': 'Mababa', 'sev_Moderate': 'Katamtaman', 'sev_High': 'Mataas',
        'back': 'Palitan ang panahon',
    },
}


class ReportRequestError(ValueError):
    """A report request that cannot be built (bad period, year or language)."""


# ── Request ───────────────────────────────────────────────────────────────────

def parse_request(args):
    """(period, year, month, lang) from query arguments, or ReportRequestError.

    month is None for a yearly report. Years are bounded to a sane window so a
    hand-edited URL cannot ask for year 0 or 99999.
    """
    period = (args.get('period') or 'month').strip().lower()
    if period not in PERIODS:
        raise ReportRequestError('Choose a month or a year.')
    lang = (args.get('lang') or 'en').strip().lower()
    if lang not in LANGS:
        raise ReportRequestError('Choose English or Filipino.')
    try:
        year = int(args.get('year') or datetime.now().year)
    except (TypeError, ValueError):
        raise ReportRequestError('The year must be a number.')
    if not 2000 <= year <= 2100:
        raise ReportRequestError('The year must be between 2000 and 2100.')
    month = None
    if period == 'month':
        try:
            month = int(args.get('month') or datetime.now().month)
        except (TypeError, ValueError):
            raise ReportRequestError('The month must be a number from 1 to 12.')
        if not 1 <= month <= 12:
            raise ReportRequestError('The month must be a number from 1 to 12.')
    return period, year, month, lang


def year_choices():
    """Years worth offering: the data's span, the forecast's span, this year."""
    years = {datetime.now().year}
    try:
        import pandas as pd
        from app import datasets as ds
        for _crop, key in CROPS:
            path = ds.DATASETS[key]['path']
            if os.path.isfile(path):
                years.update(int(y) for y in pd.read_csv(path, usecols=['Year'])[
                    'Year'].dropna().unique())
    except Exception:                                           # noqa: BLE001
        pass
    for crop, _key in CROPS:
        fc = _active_forecast(crop)
        for label in (fc or {}).get('labels') or []:
            try:
                years.add(int(str(label).split()[-1]))
            except ValueError:
                continue
    return sorted(years, reverse=True)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _t(lang, key, **kw):
    return TEXT[lang][key].format(**kw) if kw else TEXT[lang][key]


def _season_of_month(month):
    return 'Wet' if 6 <= month <= 11 else 'Dry'


def _season_label(lang, season, short=False):
    key = ('wet' if season == 'Wet' else 'dry') + ('_short' if short else '')
    return _t(lang, key if short else 'season_' + key.split('_')[0])


def _fmt_num(value, dp=1):
    if value is None:
        return '—'
    text = ('%.' + str(dp) + 'f') % value
    return text.rstrip('0').rstrip('.') if '.' in text else text


def _pct(part, whole):
    return int(round(100.0 * part / whole)) if whole else 0


# ── Sections ──────────────────────────────────────────────────────────────────

def _usual(crop, key, month, lang):
    """What usually happens: top pests and severity mix from the crop's table."""
    import pandas as pd
    from app import datasets as ds
    path = ds.DATASETS[key]['path']
    if not os.path.isfile(path):
        return {'available': False,
                'why': _t(lang, 'dataset_removed', crop=crop)}
    df = pd.read_csv(path)
    if month is not None:
        df = df[df['Month'] == month]
    if df.empty or 'Pest' not in df:
        return {'available': False, 'why': 'no records for this period.'}
    counts = df['Pest'].value_counts()
    total = int(counts.sum())
    def line(pest, share):
        if month is None:
            return _t(lang, 'usual_line_year', pest=pest, share=share)
        return _t(lang, 'usual_line', pest=pest, share=share,
                  when_short=MONTHS[lang][month - 1])
    top = [{'pest': str(p), 'share': _pct(int(n), total),
            'text': line(p, _pct(int(n), total))}
           for p, n in counts.head(3).items()]
    sev = df['severity'].map(lambda v: _SEV_FROM_CODE.get(int(v))
                             if pd.notna(v) else None).value_counts()
    mix = {s: _pct(int(sev.get(s, 0)), int(sev.sum())) for s in SEVERITIES}
    real = int(df['is_real'].fillna(0).astype(int).sum()) if 'is_real' in df else 0
    out = {'available': True, 'top': top,
           'severity_mix': mix,
           'severity_text': _t(lang, 'severity_mix', low=mix['Low'],
                               mod=mix['Moderate'], high=mix['High']),
           'n_records': total, 'n_real': real,
           'model_ref': _t(lang, 'model_ref', n=total, real=real)}
    if month is None:
        seasons = []
        for season in ('Wet', 'Dry'):
            part = df[df['Month'].apply(_season_of_month) == season]
            if not part.empty:
                seasons.append(_t(lang, 'season_top',
                                  season=_season_label(lang, season, short=True),
                                  pest=part['Pest'].value_counts().index[0]))
        out['seasons'] = seasons
    return out


def _official(crop, year, month, lang):
    """The City Agriculture Office's outbreak records that match the period."""
    from app import routes
    records = routes.outbreak_records_with_periods(routes.OUTBREAK_RECORDS)
    mine = [r for r in records.values() if r['crop'] == crop]
    if not mine:
        return {'available': True, 'pests': [],
                'empty': _t(lang, 'official_none_at_all')}
    season = _season_of_month(month) if month is not None else None
    pests, latest = [], None
    for rec in mine:
        rows = rec['records']
        for r in rows:
            if r.get('year') and (latest is None or r['year'] > latest[0]):
                latest = (r['year'], r['period'])
        if month is not None:
            picked = [r for r in rows if r.get('season') == season]
        else:
            picked = [r for r in rows if r.get('year') == year]
        if not picked:
            continue
        trend = None
        if month is not None and len(picked) >= 2:
            last, prev = picked[-1]['area_has'], picked[-2]['area_has']
            key = ('trend_up' if last > prev else
                   'trend_down' if last < prev else 'trend_flat')
            trend = _t(lang, key, last=_fmt_num(last), prev=_fmt_num(prev))
        pests.append({
            'pest': rec['pest'],
            'threshold': rec.get('population_threshold'),
            'rows': [{'period': r['period'], 'area_has': r['area_has'],
                      'year': r.get('year'),
                      'text': _t(lang, 'area', area=_fmt_num(r['area_has']))}
                     for r in picked],
            'trend': trend,
        })
    if month is not None:
        scope = _t(lang, 'official_scope_month',
                   season=_season_label(lang, season))
        empty = _t(lang, 'official_none_month',
                   season=_season_label(lang, season))
    else:
        scope = _t(lang, 'official_scope_year', year=year)
        empty = _t(lang, 'official_none_year', year=year,
                   latest=latest[1] if latest else '—')
    return {'available': True, 'pests': pests, 'scope': scope,
            'empty': None if pests else empty}


def _active_forecast(crop):
    """The live forecast's output document for a crop, or None."""
    try:
        from app import forecast_ops as fops
        version = fops.active_version('forecast_%s' % crop.lower())
        if not version:
            return None
        payload = fops.read_artifact_json(version, 'forecast_output.json') or {}
        fc = dict(payload.get('forecast') or {})
        fc['method_label'] = (payload.get('method_label')
                              or version.get('champion_method'))
        fc['version_label'] = version.get('version_label')
        fc['_backtest'] = fops.read_artifact_json(version, 'backtest_results.json') or {}
        return fc
    except Exception:                                           # noqa: BLE001
        return None


def _forecast(crop, year, month, lang):
    fc = _active_forecast(crop)
    labels = (fc or {}).get('labels') or []
    if not fc or not labels:
        return {'available': False, 'text': _t(lang, 'forecast_none')}
    point = fc.get('point') or []
    lo = fc.get('lo80') or []
    hi = fc.get('hi80') or []
    note = _t(lang, 'forecast_note', method=fc.get('method_label') or '—')
    when = (('%s %d' % (MONTHS[lang][month - 1], year)) if month is not None
            else str(year))
    window = {'start': labels[0], 'end': labels[-1]}
    if month is not None:
        label = '%s %d' % (_MONTH_ABBR[month - 1], year)
        if label not in labels:
            return {'available': False, 'note': note,
                    'text': _t(lang, 'forecast_outside', when=when, **window)}
        i = labels.index(label)
        return {'available': True, 'note': note, 'version': fc['version_label'],
                'point': point[i], 'lo': lo[i] if i < len(lo) else None,
                'hi': hi[i] if i < len(hi) else None,
                'text': _t(lang, 'forecast_month', when=when,
                           point=_fmt_num(point[i], 0),
                           lo=_fmt_num(lo[i] if i < len(lo) else None, 0),
                           hi=_fmt_num(hi[i] if i < len(hi) else None, 0))}
    idx = [i for i, l in enumerate(labels) if str(l).endswith(' %d' % year)]
    if not idx:
        return {'available': False, 'note': note,
                'text': _t(lang, 'forecast_outside', when=when, **window)}
    total = sum(point[i] for i in idx if i < len(point))
    return {'available': True, 'note': note, 'version': fc['version_label'],
            'point': total, 'months': len(idx),
            'text': _t(lang, 'forecast_year', point=_fmt_num(total, 0),
                       n=len(idx), year=year),
            'seasons': _forecast_seasons(fc, year, lang)}


def _forecast_seasons(fc, year, lang):
    """Wet / Dry totals for a year report, with the tested season error.

    Only seasons whose six months all lie in the forecast are listed
    (forecast_quality.season_forecasts); a report must not present part of a
    season as the whole.
    """
    try:
        from app import forecast_quality as fq
        rows = fq.season_forecasts(fc, years={year})
        test = fq.season_test(fc.get('_backtest') or {}, fc.get('candidate'))
    except Exception:                                           # noqa: BLE001
        return None
    if not rows:
        return None
    lines = []
    for r in rows:
        name = _t(lang, 'forecast_season_' + r['season'].lower())
        lines.append(_t(lang, 'forecast_season', season=name,
                        point=_fmt_num(r['point'], 0),
                        lo=_fmt_num(r.get('lo80'), 0), hi=_fmt_num(r.get('hi80'), 0)))
    tested = None
    if test and test.get('pct') is not None and test.get('held') is not None:
        tested = _t(lang, 'forecast_season_test', n=test['n'],
                    mae=_fmt_num(test['mae'], 0), pct=test['pct'],
                    held=test['held'])
    return {'lines': lines, 'tested': tested}


def _weather(month, lang):
    """Balanga's monthly climate averages (NASA POWER, 1991-2020) -- the same table the
    Predict page's advisory reads."""
    from app import routes
    normals = routes.CLIMATE_NORMALS
    if month is not None:
        d = normals.get(month) or {}
        if not d:
            return {'available': False, 'text': ''}
        return {'available': True, 'season': _season_of_month(month),
                'text': _t(lang, 'weather_month', when=MONTHS[lang][month - 1],
                           rain=_fmt_num(d['rainfall'], 0),
                           tmin=_fmt_num(d['min_temp']),
                           tmax=_fmt_num(d['max_temp']),
                           tmean=_fmt_num(d['mean_temp']))}
    by_rain = sorted(normals.items(), key=lambda kv: kv[1]['rainfall'])
    return {'available': True,
            'text': _t(lang, 'weather_year',
                       rain=_fmt_num(sum(d['rainfall'] for d in normals.values()), 0),
                       wet=', '.join(MONTHS[lang][m - 1] for m, _ in by_rain[-2:][::-1]),
                       dry=', '.join(MONTHS[lang][m - 1] for m, _ in by_rain[:2]))}


def _predictions(crop, year, month, lang):
    """Saved predictions for the period, by barangay -- the per-barangay part.

    A prediction stores the MONTH it is for, not the year, so "July 2026" means
    predictions for July saved during 2026, and the report says exactly that.
    """
    from app.db import get_db
    sql = ("SELECT barangay, predicted_pest, severity FROM predictions "
           "WHERE crop_type = ? AND strftime('%Y', created_at) = ?")
    params = [crop, str(year)]
    if month is not None:
        sql += " AND month = ?"
        params.append(month)
    conn = get_db()
    try:
        rows = [dict(r) for r in conn.execute(sql, params)]
    finally:
        conn.close()
    scope = (_t(lang, 'predictions_scope_month', month=MONTHS[lang][month - 1],
                year=year) if month is not None
             else _t(lang, 'predictions_scope_year', year=year))
    if not rows:
        return {'available': True, 'total': 0, 'high': 0, 'rows': [],
                'scope': scope, 'empty': _t(lang, 'predictions_none'),
                'top_pest': None}
    by_bgy = {}
    for r in rows:
        b = by_bgy.setdefault(r['barangay'] or '—', {'count': 0, 'high': 0,
                                                     'pests': {}})
        b['count'] += 1
        b['high'] += 1 if r['severity'] == 'High' else 0
        pest = r['predicted_pest'] or '—'
        b['pests'][pest] = b['pests'].get(pest, 0) + 1
    table = sorted(({'barangay': name, 'count': b['count'], 'high': b['high'],
                     'top_pest': max(b['pests'].items(), key=lambda kv: kv[1])[0]}
                    for name, b in by_bgy.items()),
                   key=lambda r: (-r['high'], -r['count'], r['barangay']))
    overall = {}
    for r in rows:
        overall[r['predicted_pest']] = overall.get(r['predicted_pest'], 0) + 1
    top_pest = max(overall.items(), key=lambda kv: kv[1])[0]
    top_sev = {}
    for r in rows:
        if r['predicted_pest'] == top_pest:
            top_sev[r['severity']] = top_sev.get(r['severity'], 0) + 1
    return {'available': True, 'total': len(rows),
            'high': sum(1 for r in rows if r['severity'] == 'High'),
            'rows': table, 'scope': scope, 'empty': None,
            'top_pest': top_pest,
            'top_pest_severity': max(top_sev.items(), key=lambda kv: kv[1])[0]}


def _actions(crop, preds, usual, official, lang):
    """Advice for the pest that matters most this period, with its official
    action threshold when the Agriculture Office has one."""
    if preds.get('top_pest'):
        pest, severity = preds['top_pest'], preds.get('top_pest_severity') or 'Moderate'
        basis = _t(lang, 'action_basis_pred')
    elif usual.get('available') and usual.get('top'):
        pest = usual['top'][0]['pest']
        mix = usual.get('severity_mix') or {}
        severity = max(SEVERITIES, key=lambda s: mix.get(s, 0))
        basis = _t(lang, 'action_basis_usual')
    else:
        return {'available': True, 'items': [], 'general': _t(lang, 'monitor')}
    advice = ''
    try:
        from app import prediction_analysis as pa
        advice = pa._advice({'crop_type': crop, 'predicted_pest': pest,
                             'severity': severity}) or ''
    except Exception:                                           # noqa: BLE001
        advice = ''
    threshold = next((p['threshold'] for p in official.get('pests') or []
                      if p['pest'] == pest and p.get('threshold')), None)
    if threshold is None:
        from app import routes
        threshold = next((r.get('population_threshold')
                          for r in routes.OUTBREAK_RECORDS.values()
                          if r['crop'] == crop and r['pest'] == pest), None)
    return {'available': True, 'general': _t(lang, 'monitor'),
            'items': [{'pest': pest, 'severity': severity, 'basis': basis,
                       'advice': advice, 'advice_lang': _t(lang, 'advice_lang'),
                       'threshold': threshold}]}


def _safely(fn, lang, *args):
    try:
        return fn(*args, lang)
    except Exception as exc:                                    # noqa: BLE001
        return {'available': False, 'why': str(exc),
                'text': _t(lang, 'unavailable', why=exc)}


# ── The report ────────────────────────────────────────────────────────────────

def build(period, year, month=None, lang='en', generated_by=None):
    """The whole report as a dict the page template and the PDF both render."""
    if lang not in LANGS:
        raise ReportRequestError('Choose English or Filipino.')
    month = month if period == 'month' else None
    period_label = (('%s %d' % (MONTHS[lang][month - 1], year))
                    if month is not None else str(year))
    from app import datasets as ds
    crops, glance, absent = [], [], []
    for crop, key in CROPS:
        # One dataset: a crop it has no rows for has no active model or
        # forecast, so the report covers only the crops in the dataset.
        if not os.path.isfile(ds.DATASETS[key]['path']):
            absent.append(CROP_NAMES[lang][crop])
            continue
        usual = _safely(_usual, lang, crop, key, month)
        official = _safely(_official, lang, crop, year, month)
        forecast = _safely(_forecast, lang, crop, year, month)
        preds = _safely(_predictions, lang, crop, year, month)
        actions = _safely(_actions, lang, crop, preds, usual, official)
        crops.append({'crop': crop, 'key': key,
                      'display': CROP_NAMES[lang][crop], 'usual': usual,
                      'official': official, 'forecast': forecast,
                      'predictions': preds, 'actions': actions})

        watch = []
        if preds.get('top_pest'):
            watch.append(preds['top_pest'])
        for t in (usual.get('top') or [])[:2]:
            if t['pest'] not in watch:
                watch.append(t['pest'])
        if watch:
            glance.append(_t(lang, 'glance_watch', crop=CROP_NAMES[lang][crop],
                             pests=', '.join(watch[:3])))
    if absent:
        glance.append(_t(lang, 'not_in_dataset', crops=', '.join(absent),
                         them=_t(lang, 'them_one' if len(absent) == 1 else 'them_many')))
    total = sum(c['predictions'].get('total') or 0 for c in crops)
    high = sum(c['predictions'].get('high') or 0 for c in crops)
    glance.append(_t(lang, 'glance_preds', n=total, high=high) if total
                  else _t(lang, 'glance_no_preds'))
    for c in crops:
        for p in (c['official'].get('pests') or [])[:1]:
            # The chosen year's record when there is one, else the latest.
            same_year = [r for r in p['rows'] if r.get('year') == year]
            last = (same_year or p['rows'])[-1]
            glance.append(_t(lang, 'glance_official', pest=p['pest'],
                             area=_fmt_num(last['area_has']),
                             period=last['period']))
    return {
        'lang': lang, 'period': period, 'year': year, 'month': month,
        'period_label': period_label,
        'month_name': MONTHS[lang][month - 1] if month is not None else None,
        'season': _season_of_month(month) if month is not None else None,
        'weather': _safely(_weather, lang, month),
        'glance': glance, 'crops': crops, 'absent': absent,
        'notes': [_t(lang, k) for k in ('note_ref', 'note_city',
                                        'note_forecast', 'note_decision')],
        'generated_at': datetime.now().strftime('%Y-%m-%d %H:%M'),
        'generated_by': generated_by,
        't': TEXT[lang],
        'filename': 'Balanga_Pest_Outlook_%s_%s.pdf' % (
            ('%d-%02d' % (year, month)) if month is not None else str(year),
            lang),
    }
