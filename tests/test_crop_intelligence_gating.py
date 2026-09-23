"""Crop Intelligence — per-crop hiding when an observation dataset is absent.

WHAT THIS PINS
--------------
Two independent gates per crop on /crop-intelligence:

  (a) Analysis-derived content — the DSS answer strip and the whole
      "Documented Occurrence Intelligence" column (share bars, provenance
      label, occurrence heatmap). Computed from the dataset file, so once the
      file is gone there is nothing to show. Governed directly by
      ``observation[crop]['available']`` and OMITTED FROM THE RESPONSE BODY,
      not hidden with CSS. The ``ci-records-data`` / ``ci-provenance-data``
      JSON islands are filtered the same way.

  (b) The official government records block and that crop's "What to monitor"
      guide — governed by ``routes.gov_record_visibility``. A crop whose
      dataset is absent gets the block inside a collapsed Bootstrap panel
      (``#<slug>GovRef``, never persisted by ui_common.js) with a "Show
      reference data" toggle. Change 7 (admin suppression) will extend the
      resolver's INTERNALS only; the contract tests below fix the shape it may
      not change.

Every assertion reads the rendered response. The browser half (the toggle
actually opening, and NOT re-opening after a reload) lives in
test_ui_collapse_no_persist_browser.py.

SANDBOXING
----------
A crop is made absent by pointing BOTH of its path lookups at a file that does
not exist inside tmp_path — ``datasets.DATASETS[key]['path']`` (the presence
probe) and ``analytics.CROP_TRAINING_CSV[crop]`` (the record builder) — and by
clearing the analytics caches under every loaded module alias. No real CSV,
state file, model or database row is read for writing, touched or removed.
"""
import html as html_lib
import inspect
import json
import pathlib
import re
import sys
from html.parser import HTMLParser

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]

# (display name, slug used in element ids, managed dataset key)
CROPS = [('Rice', 'rice', 'rice'),
         ('Mango', 'mango', 'mango'),
         ('Eggplant', 'eggplant', 'eggplant')]
GOV_KEYS = {'Rice': {'rice_stem_borer', 'rice_bug'},
            'Mango': {'mango_hoppers'},
            'Eggplant': {'eggplant_fruit_borer'}}


def strip_ids(slug):
    return ['ci-ans-pest-' + slug, 'ci-ans-disease-' + slug,
            'ci-ans-months-' + slug, 'ci-ans-season-' + slug]


def enrich_ids(slug):
    return ['ci-prov-' + slug, 'ci-pests-' + slug, 'ci-diseases-' + slug,
            slug + 'Heatmap', 'ci-heatmap-' + slug, 'ci-heatmap-max-' + slug]


def gov_ids(slug):
    # The year/season filter renders directly above the chart, inside the same
    # government block, so its three controls belong to this list -- and to the
    # gated panel's contents, which must hold the block WHOLE or not at all.
    return ['ciGovFrom-' + slug, 'ciGovTo-' + slug, 'ciGovSeason-' + slug,
            'ci-govchart-' + slug, slug + 'Records']


def guide_ids(slug):
    return [slug + 'Mgmt']


#: Every element id inside each crop section of the page as it rendered BEFORE
#: this change (captured from the unmodified template, in document order).
#: The all-present page must still produce exactly this.
BASELINE_SECTION_IDS = {
    slug: ([slug + '-intelligence'] + strip_ids(slug) + gov_ids(slug)
           + enrich_ids(slug) + guide_ids(slug))
    for _, slug, _ in CROPS
}


# ── A tolerant HTML tree (stdlib only) ────────────────────────────────────────

_VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link',
         'meta', 'param', 'source', 'track', 'wbr'}


class Node:
    __slots__ = ('tag', 'attrs', 'parent', 'children', 'text')

    def __init__(self, tag, attrs, parent):
        self.tag, self.attrs, self.parent = tag, dict(attrs), parent
        self.children, self.text = [], []

    @property
    def id(self):
        return self.attrs.get('id')

    @property
    def classes(self):
        return set((self.attrs.get('class') or '').split())

    def iter(self):
        for ch in self.children:
            yield ch
            yield from ch.iter()

    def ancestors(self):
        n = self.parent
        while n is not None:
            yield n
            n = n.parent

    def all_text(self):
        return ' '.join([' '.join(self.text)] + [c.all_text() for c in self.children])


class _TreeBuilder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node('#root', {}, None)
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs, self.stack[-1])
        self.stack[-1].children.append(node)
        if tag not in _VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].children.append(Node(tag, attrs, self.stack[-1]))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1].text.append(data)


class Page:
    def __init__(self, body):
        self.body = body
        b = _TreeBuilder()
        b.feed(body)
        self.root = b.root
        self.nodes = list(self.root.iter())
        self.ids = [n.id for n in self.nodes if n.id]

    def by_id(self, element_id):
        for n in self.nodes:
            if n.id == element_id:
                return n
        return None

    def all(self, **attrs):
        return [n for n in self.nodes
                if all(n.attrs.get(k) == v for k, v in attrs.items())]

    def section_ids(self, slug):
        """Ids between this crop's section anchor and the next section anchor."""
        anchors = [s + '-intelligence' for _, s, _ in CROPS] + ['data-transparency']
        start = self.ids.index(slug + '-intelligence')
        end = min(self.ids.index(a) for a in anchors
                  if a in self.ids and self.ids.index(a) > start)
        return self.ids[start:end]

    def island(self, element_id):
        m = re.search(r'<script type="application/json" id="%s">(.*?)</script>'
                      % re.escape(element_id), self.body, re.S)
        assert m, 'JSON island %s missing' % element_id
        return json.loads(m.group(1))


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _analytics_modules():
    return [m for m in (sys.modules.get('analytics'), sys.modules.get('src.analytics'))
            if m is not None]


@pytest.fixture
def make_absent(tmp_path, monkeypatch):
    """make_absent(crop, removed=False) — point one crop's dataset at nothing.

    ``removed=True`` additionally writes a sandboxed state file carrying
    ``removed_at`` so the crop reads as a deliberate removal ('removed') rather
    than a file that merely vanished ('unavailable').
    """
    from app import datasets as ds
    state_dir = tmp_path / 'dataset_state'
    state_dir.mkdir()
    monkeypatch.setattr(ds, 'STATE_DIR', str(state_dir))
    for mod in _analytics_modules():
        monkeypatch.setattr(mod, '_crop_records_cache', None)
        monkeypatch.setattr(mod, '_crop_provenance_cache', None)

    def _absent(crop, removed=False):
        key = {c: k for c, _, k in CROPS}[crop]
        missing = tmp_path / ('absent_%s.csv' % key)
        monkeypatch.setitem(ds.DATASETS[key], 'path', str(missing))
        for mod in _analytics_modules():
            monkeypatch.setitem(mod.CROP_TRAINING_CSV, crop, str(missing))
        if removed:
            (state_dir / ('%s.json' % key)).write_text(
                json.dumps({'removed_at': 'Sep 15, 2026 09:00 AM'}), encoding='utf-8')
    return _absent


@pytest.fixture
def page(admin_client):
    def _get():
        resp = admin_client.get('/crop-intelligence')
        assert resp.status_code == 200
        return Page(resp.get_data(as_text=True))
    return _get


# ── Shared assertions ─────────────────────────────────────────────────────────

def assert_crop_untouched(p, crop, slug):
    """This crop renders exactly as it did before the change."""
    assert p.section_ids(slug) == BASELINE_SECTION_IDS[slug], crop
    assert p.by_id(slug + 'GovRef') is None
    assert not p.all(**{'data-ci-gov-notice': crop})
    gov_col = [a for a in p.by_id('ci-govchart-' + slug).ancestors()
               if 'col-lg-7' in a.classes]
    enr_col = [a for a in p.by_id('ci-heatmap-' + slug).ancestors()
               if 'col-lg-5' in a.classes]
    assert gov_col and enr_col, '%s lost its side-by-side layout' % crop
    assert p.all(**{'data-ci-strip': crop})
    assert any(r.get('crop') == crop for r in p.island('ci-records-data'))
    assert GOV_KEYS[crop] <= set(p.island('ci-gov-data'))


def assert_crop_gated(p, crop, slug):
    """Dataset absent: analysis content gone, gov block + guide collapsed."""
    body_ids = set(p.ids)
    # (a) analysis-derived content is not in the RESPONSE at all.
    for eid in strip_ids(slug) + enrich_ids(slug):
        assert eid not in body_ids, '%s still in the response body' % eid
    assert 'data-ci-strip="%s"' % crop not in p.body
    assert not any(r.get('crop') == crop for r in p.island('ci-records-data'))
    assert crop not in p.island('ci-provenance-data')

    # (b) government block + guide live ONLY inside the collapsed panel.
    panel = p.by_id(slug + 'GovRef')
    assert panel is not None, 'no reference panel for %s' % crop
    assert 'collapse' in panel.classes and 'show' not in panel.classes
    assert panel.attrs.get('data-ui-persist') == 'false'
    inside = {n.id for n in panel.iter() if n.id}
    assert inside == set(gov_ids(slug) + guide_ids(slug)), inside
    chart_cols = [a for a in p.by_id('ci-govchart-' + slug).ancestors()
                  if a.classes & {'col-lg-7', 'col-12'}]
    assert chart_cols and 'col-12' in chart_cols[0].classes
    # The records stay in the gov island: the toggle has something to reveal.
    assert GOV_KEYS[crop] <= set(p.island('ci-gov-data'))

    # Toggle: outside the panel, targets it, collapsed state.
    toggles = p.all(**{'data-bs-target': '#%sGovRef' % slug})
    assert len(toggles) == 1
    t = toggles[0]
    assert panel not in list(t.ancestors())
    assert t.attrs.get('aria-expanded') == 'false' and 'collapsed' in t.classes
    assert t.attrs.get('aria-controls') == slug + 'GovRef'

    # Always visible: section header, absent badge, the short notice.
    assert p.by_id(slug + '-intelligence') is not None
    assert (crop + ' — Historical Intelligence') in p.body
    notice = p.all(**{'data-ci-gov-notice': crop})
    assert len(notice) == 1 and panel not in list(notice[0].ancestors())
    assert 'hidden by default' in p.body.split('id="%s-intelligence"' % slug, 1)[1] \
        .split('id="%sGovRef"' % slug, 1)[0]


# ── Baseline / regression guards ──────────────────────────────────────────────

def test_all_present_page_is_unchanged(page):
    p = page()
    for crop, slug, _ in CROPS:
        assert_crop_untouched(p, crop, slug)
    assert 'data-ui-persist' not in p.body
    assert 'riceHeatmap' in p.ids and 'show' in p.by_id('riceHeatmap').classes


@pytest.mark.parametrize('crop,slug,key', CROPS, ids=[c[0] for c in CROPS])
def test_single_crop_absent_is_isolated(make_absent, page, crop, slug, key):
    make_absent(crop)
    p = page()
    assert_crop_gated(p, crop, slug)
    for other, oslug, _ in CROPS:
        if other != crop:
            assert_crop_untouched(p, other, oslug)


def test_deliberate_removal_gates_the_same_way(make_absent, page):
    make_absent('Rice', removed=True)
    p = page()
    assert_crop_gated(p, 'Rice', 'rice')
    assert p.island('ci-availability-data')['Rice']['state'] == 'removed'
    assert 'observation dataset was removed' in html_lib.unescape(p.body)


def test_all_three_absent(make_absent, page):
    for crop, _, _ in CROPS:
        make_absent(crop)
    p = page()
    for crop, slug, _ in CROPS:
        assert_crop_gated(p, crop, slug)
    assert p.island('ci-records-data') == []
    # Page-level furniture outside the crop sections is still there.
    for eid in ('ci-stat-classes', 'climate-intelligence', 'data-transparency'):
        assert eid in p.ids


# ── Resolver ──────────────────────────────────────────────────────────────────

def _obs(**absent):
    return {c: ({'available': False, 'state': absent[c]} if c in absent
                else {'available': True, 'state': 'present'})
            for c, _, _ in CROPS}


SHOWN = {'visible': True, 'reason': None, 'toggle_allowed': False}


def test_resolver_all_present():
    from app.routes import gov_record_visibility, CROP_TYPES
    out = gov_record_visibility(False, observation=_obs())
    assert out == {c: SHOWN for c in CROP_TYPES}


@pytest.mark.parametrize('state', ['removed', 'unavailable'])
def test_resolver_absent_dataset(state):
    from app.routes import gov_record_visibility
    out = gov_record_visibility(False, observation=_obs(Rice=state))
    assert out['Rice'] == {'visible': False, 'reason': 'dataset_removed',
                           'toggle_allowed': True}
    assert out['Mango'] == SHOWN and out['Eggplant'] == SHOWN
    shown = gov_record_visibility(True, observation=_obs(Rice=state))
    assert shown['Rice'] == {'visible': True, 'reason': 'dataset_removed',
                             'toggle_allowed': True}


def test_resolver_fails_open(monkeypatch):
    from app import routes

    class Exploding(dict):
        def get(self, *a, **k):
            raise RuntimeError('probe failed')

    everything = {c: SHOWN for c in routes.CROP_TYPES}
    assert routes.gov_record_visibility(False, observation=Exploding()) == everything

    def boom():
        raise RuntimeError('probe failed')
    monkeypatch.setattr(routes, '_observation_availability', boom)
    assert routes.gov_record_visibility(False) == everything


def test_resolver_probes_itself_when_not_given_observation(monkeypatch):
    from app import routes
    calls = []
    monkeypatch.setattr(routes, '_observation_availability',
                        lambda: calls.append(1) or _obs(Mango='unavailable'))
    out = routes.gov_record_visibility(False)
    assert calls == [1] and out['Mango']['reason'] == 'dataset_removed'


# ── Forward-compatibility contract (Change 7 extends internals only) ──────────

def test_resolver_signature_and_shape_are_fixed():
    from app.routes import gov_record_visibility, GOV_HIDE_REASONS, CROP_TYPES
    params = list(inspect.signature(gov_record_visibility).parameters.values())
    assert [(p.name, p.kind, p.default) for p in params] == [
        ('show_reference', inspect.Parameter.POSITIONAL_OR_KEYWORD, False),
        ('observation', inspect.Parameter.KEYWORD_ONLY, None),
    ]
    assert 'dataset_removed' in GOV_HIDE_REASONS
    for obs in (_obs(), _obs(Rice='removed', Eggplant='unavailable')):
        out = gov_record_visibility(False, observation=obs)
        assert list(out) == list(CROP_TYPES)
        for entry in out.values():
            assert {'visible', 'reason', 'toggle_allowed'} <= set(entry)
            assert entry['reason'] is None or entry['reason'] in GOV_HIDE_REASONS


def test_route_calls_resolver_once_with_the_same_probe(monkeypatch, page):
    from app import routes
    real_obs, real_vis = routes._observation_availability, routes.gov_record_visibility
    probes, calls = [], []

    def spy_obs():
        probes.append(real_obs())
        return probes[-1]

    def spy_vis(*args, **kwargs):
        calls.append((args, kwargs))
        return real_vis(*args, **kwargs)
    monkeypatch.setattr(routes, '_observation_availability', spy_obs)
    monkeypatch.setattr(routes, 'gov_record_visibility', spy_vis)
    page()
    assert len(probes) == 1 and len(calls) == 1
    args, kwargs = calls[0]
    assert args == (False,) and kwargs['observation'] is probes[0]


def test_template_handles_change7_shape_without_changes(monkeypatch, page):
    """A resolver answer this change never produces — hidden, NOT toggleable,
    for a reason other than dataset removal, with the dataset still present —
    must already render safely: no government markup or data for that crop, no
    toggle, a notice, and the analysis column kept. This is the shape Change 7
    will emit for a suppressed crop; if this passes, Change 7 needs no template
    logic change."""
    from app import routes

    def change7(show_reference=False, *, observation=None):
        out = {c: dict(SHOWN) for c in routes.CROP_TYPES}
        out['Rice'] = {'visible': False, 'reason': 'suppressed',
                       'toggle_allowed': False}
        return out
    monkeypatch.setattr(routes, 'gov_record_visibility', change7)
    p = page()
    for eid in gov_ids('rice') + guide_ids('rice') + ['riceGovRef']:
        assert eid not in p.ids
    assert not p.all(**{'data-bs-target': '#riceGovRef'})
    assert not (GOV_KEYS['Rice'] & set(p.island('ci-gov-data')))
    assert len(p.all(**{'data-ci-gov-notice': 'Rice'})) == 1
    for eid in strip_ids('rice') + enrich_ids('rice'):
        assert eid in p.ids
    assert 'col-12' in [a for a in p.by_id('ci-heatmap-rice').ancestors()
                        if a.classes & {'col-lg-5', 'col-12'}][0].classes
    assert_crop_untouched(p, 'Mango', 'mango')
    assert_crop_untouched(p, 'Eggplant', 'eggplant')


# ── outbreak_records_json is gone and nothing rendered needs it ───────────────

_RENDER_RE = re.compile(r"render_template\(\s*['\"]([^'\"]+)['\"]")
_TPL_REF_RE = re.compile(r"{%-?\s*(?:extends|include|import|from)\s+['\"]([^'\"]+)['\"]")


def _reachable_templates():
    seen, todo = set(), []
    for py in (REPO / 'app').rglob('*.py'):
        todo += _RENDER_RE.findall(py.read_text(encoding='utf-8'))
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        path = REPO / 'templates' / name
        if not path.exists():
            continue
        seen.add(name)
        todo += _TPL_REF_RE.findall(path.read_text(encoding='utf-8'))
    return seen


def test_outbreak_records_json_is_removed_and_unreferenced():
    routes_src = (REPO / 'app' / 'routes.py').read_text(encoding='utf-8')
    assert 'outbreak_records_json' not in routes_src
    reachable = _reachable_templates()
    # Not vacuous: the two pages this concerns are in the rendered set.
    assert {'dashboard.html', 'crop_intelligence.html', 'base.html'} <= reachable
    # eggplant.html mentions the variable but is rendered by nothing.
    assert 'eggplant.html' not in reachable
    for name in sorted(reachable):
        text = (REPO / 'templates' / name).read_text(encoding='utf-8')
        assert 'outbreak_records_json' not in text, name


# ── Offline guard for the browser test (which may skip) ───────────────────────

def test_no_persist_opt_out_is_wired_statically():
    js = (REPO / 'static' / 'js' / 'ui_common.js').read_text(encoding='utf-8')
    tpl = (REPO / 'templates' / 'crop_intelligence.html').read_text(encoding='utf-8')
    assert re.search(r"closest\(\s*'\[data-ui-persist=\"false\"\]'\s*\)", js)
    assert 'data-ui-persist="false"' in tpl
