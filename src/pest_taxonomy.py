"""
pest_taxonomy.py
----------------
FACTUAL biological classification of every class the ML models can predict, so
the system can state — in line with the thesis title "Predictive Modeling for
Pest and Crop Disease Outbreaks" — whether a predicted outbreak is an INSECT
PEST or a CROP DISEASE (and, for diseases, the causal agent).

IMPORTANT — this is NOT prediction logic.
    The machine-learning model alone decides WHICH class is predicted
    (predict.py / predict_crops.py call model.predict / predict_proba). This
    module never changes that decision, never selects a class, never alters the
    risk/severity. It only attaches a static, textbook taxonomy label to the
    class the model already chose — exactly as `risk_color`, `advice` and
    `seasonal_context` are attached downstream of the model output. The mapping
    is a biological fact about the organism (e.g. *Pyricularia oryzae* causes a
    fungal disease), not a runtime rule.

Why it exists
    The trained schema already contains BOTH pests and diseases:
      * Rice  — Rice Blast (fungal disease), Rice Tungro (viral disease) and
                Bacterial Leaf Blight (bacterial disease) alongside Brown
                Planthopper / Stem Borer / Leaf Folder (insects).
      * Mango — Anthracnose, Powdery Mildew and Sooty Mold (fungal diseases)
                alongside Fruit Fly / Mealybugs (insects).
      * Eggplant — Bacterial Wilt (bacterial disease), Phomopsis Blight and
                   Cercospora Leaf Spot (fungal diseases) alongside Fruit
                   Borer / Aphids (insects).
    The UI previously labelled every output generically as "Pest / Disease"
    without telling the user which it was. This module makes that explicit using
    standard entomology / plant-pathology references (IRRI Rice Knowledge Bank;
    PhilRice; DA-BPI; FAO crop protection guides), with no fabricated data.

References (organism category — well-established, not project-specific):
    - Rice Blast  : Pyricularia oryzae (Magnaporthe oryzae) — fungal leaf/neck blast.
    - Rice Tungro : Rice tungro bacilliform + spherical viruses, vectored by the
                    green leafhopper (Nephotettix spp.) — viral disease complex.
    - Anthracnose : Colletotrichum gloeosporioides — fungal disease of mango.
    - BPH / Stem Borer / Leaf Folder / Fruit Fly / Mealybugs / Fruit Borer /
      Aphids — arthropod insect pests.
"""

# Category constants
PEST    = 'Pest'
DISEASE = 'Disease'

# name -> {category, detail, agent, icon}
#   category : 'Pest' or 'Disease' (the high-level label the thesis title uses)
#   detail   : human-readable kind (Insect Pest / Fungal Disease / Viral Disease /
#              Bacterial Disease)
#   icon     : Bootstrap-Icons class for the badge (presentation only)
TAXONOMY = {
    # ── Rice ──────────────────────────────────────────────────────────────────
    'Brown Planthopper': {'category': PEST,    'detail': 'Insect Pest',
                          'agent': 'Nilaparvata lugens', 'icon': 'bi-bug-fill'},
    'Stem Borer':        {'category': PEST,    'detail': 'Insect Pest',
                          'agent': 'Scirpophaga / Chilo spp.', 'icon': 'bi-bug-fill'},
    'Leaf Folder':       {'category': PEST,    'detail': 'Insect Pest',
                          'agent': 'Cnaphalocrocis medinalis', 'icon': 'bi-bug-fill'},
    'Rice Blast':        {'category': DISEASE, 'detail': 'Fungal Disease',
                          'agent': 'Pyricularia oryzae', 'icon': 'bi-virus'},
    'Rice Tungro':       {'category': DISEASE, 'detail': 'Viral Disease',
                          'agent': 'Tungro virus complex (GLH-vectored)', 'icon': 'bi-virus'},

    'Bacterial Leaf Blight': {'category': DISEASE, 'detail': 'Bacterial Disease',
                          'agent': 'Xanthomonas oryzae pv. oryzae', 'icon': 'bi-virus'},

    # ── Mango ─────────────────────────────────────────────────────────────────
    'Fruit Fly':         {'category': PEST,    'detail': 'Insect Pest',
                          'agent': 'Bactrocera spp.', 'icon': 'bi-bug-fill'},
    'Mealybugs':         {'category': PEST,    'detail': 'Insect Pest',
                          'agent': 'Pseudococcidae', 'icon': 'bi-bug-fill'},
    'Anthracnose':       {'category': DISEASE, 'detail': 'Fungal Disease',
                          'agent': 'Colletotrichum gloeosporioides', 'icon': 'bi-virus'},
    'Powdery Mildew':    {'category': DISEASE, 'detail': 'Fungal Disease',
                          'agent': 'Oidium mangiferae', 'icon': 'bi-virus'},
    'Sooty Mold':        {'category': DISEASE, 'detail': 'Fungal Disease',
                          'agent': 'Capnodium spp.', 'icon': 'bi-virus'},

    # ── Eggplant ────────────────────────────────────────────────────────────────
    'Fruit Borer':       {'category': PEST,    'detail': 'Insect Pest',
                          'agent': 'Leucinodes orbonalis', 'icon': 'bi-bug-fill'},
    'Aphids':            {'category': PEST,    'detail': 'Insect Pest',
                          'agent': 'Aphis gossypii', 'icon': 'bi-bug-fill'},
    'Bacterial Wilt':    {'category': DISEASE, 'detail': 'Bacterial Disease',
                          'agent': 'Ralstonia solanacearum', 'icon': 'bi-virus'},
    'Phomopsis Blight':  {'category': DISEASE, 'detail': 'Fungal Disease',
                          'agent': 'Phomopsis vexans', 'icon': 'bi-virus'},
    'Cercospora Leaf Spot': {'category': DISEASE, 'detail': 'Fungal Disease',
                          'agent': 'Cercospora spp.', 'icon': 'bi-virus'},
}

# ── CENTRAL CROP → OUTBREAK-TYPE → SPECIFIC taxonomy (single source of truth) ──
# Drives the analytics filter cascade (Crop → Outbreak Type → Specific Outbreak)
# and any disease/pest grouping in the UI. Every class here is a class the RETRAINED
# models can actually predict (verified against the model category artifacts) — no
# UI-only classes. Order within each list is the display order. Keeping this here
# means the available outbreaks are defined in exactly ONE place and never
# duplicated across templates/JS/route files (refactor brief Part 2).
CROP_OUTBREAKS = {
    'Rice': {
        PEST:    ['Brown Planthopper', 'Stem Borer', 'Leaf Folder'],
        DISEASE: ['Rice Blast', 'Rice Tungro', 'Bacterial Leaf Blight'],
    },
    'Mango': {
        PEST:    ['Fruit Fly', 'Mealybugs'],
        DISEASE: ['Anthracnose', 'Powdery Mildew', 'Sooty Mold'],
    },
    'Eggplant': {
        PEST:    ['Fruit Borer', 'Aphids'],
        DISEASE: ['Bacterial Wilt', 'Phomopsis Blight', 'Cercospora Leaf Spot'],
    },
}


def crop_outbreaks() -> dict:
    """Return the central Crop → {Pest:[...], Disease:[...]} taxonomy (a deep copy
    so callers cannot mutate the source). Single source for the filter cascade."""
    return {crop: {cat: list(items) for cat, items in groups.items()}
            for crop, groups in CROP_OUTBREAKS.items()}


def validate_against_models(model_classes: dict) -> dict:
    """Cross-check the central taxonomy against the classes the retrained models can
    actually output, so the UI can never expose a class the model cannot predict
    (and so a model class is never silently missing from the taxonomy).

    ``model_classes`` = {crop: [class names the model predicts]}. Returns
    {crop: {'missing_in_taxonomy': [...], 'missing_in_model': [...]}}; empty lists
    mean perfect agreement."""
    out = {}
    for crop, groups in CROP_OUTBREAKS.items():
        tax = set(groups.get(PEST, [])) | set(groups.get(DISEASE, []))
        mdl = set(model_classes.get(crop, []))
        out[crop] = {
            'missing_in_taxonomy': sorted(mdl - tax),   # model predicts but UI hides
            'missing_in_model':    sorted(tax - mdl),   # UI shows but model can't predict
        }
    return out

_DEFAULT = {'category': PEST, 'detail': 'Pest / Disease', 'agent': '', 'icon': 'bi-bug'}


def classify(name: str) -> dict:
    """Return the factual taxonomy record for a predicted class name.

    Falls back to a neutral 'Pest / Disease' label for any unknown class so the
    UI never breaks (and the model output is still shown verbatim)."""
    return dict(TAXONOMY.get((name or '').strip(), _DEFAULT))


def attach_outbreak_type(result: dict) -> dict:
    """Annotate a prediction result dict (in place) with the biological category
    of the MODEL-SELECTED class. Presentation metadata only — does not touch
    predicted_pest, severity or any probability."""
    if not isinstance(result, dict):
        return result
    tax = classify(result.get('predicted_pest', ''))
    result['outbreak_type']        = tax['category']        # 'Pest' | 'Disease'
    result['outbreak_type_detail'] = tax['detail']          # e.g. 'Fungal Disease'
    result['outbreak_agent']       = tax['agent']
    result['outbreak_type_icon']   = tax['icon']

    # Annotate each probability-breakdown entry with its taxonomy too (so the UI
    # can show "Rice Blast · Fungal Disease" per bar). Pure labelling of the
    # model's own probability list — order/values untouched.
    for item in result.get('top_pests', []) or []:
        t = classify(item.get('pest', ''))
        item['type']        = t['category']
        item['type_detail'] = t['detail']
    return result


if __name__ == '__main__':
    for n in ['Rice Blast', 'Brown Planthopper', 'Anthracnose', 'Fruit Borer',
              'Rice Tungro', 'Unknown Pest']:
        print(f"{n:20s} -> {classify(n)}")
