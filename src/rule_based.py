"""
rule_based.py
-------------
Rule-based pest prediction for Mango and Eggplant crops.
Domain rules derived from temperature, humidity, and season patterns
observed in Balanga City, Bataan agricultural data, NASA POWER climate averages,
and farmer interview insights.

Corn has been removed from this module — the corn dataset was
a single-year, 10-row synthetic sample insufficient for meaningful prediction.

Not machine learning — deliberately kept separate per project design.
Eggplant uses official Balanga City Agriculture Office outbreak records (2022–2025).
"""

RISK_COLORS = {
    'Low':      'success',
    'Moderate': 'warning',
    'High':     'danger',
}

# ── Mango pest-specific advice ────────────────────────────────────────────────
# Informed by: local Balanga outbreak records (Mango Hoppers, Nov–Feb occurrences),
# NASA POWER seasonal rainfall averages, and farmer interview insights.

_MANGO_PEST_ADVICE = {
    'Anthracnose': {
        'Low': (
            'Anthracnose risk is currently low. '
            'Ensure proper canopy pruning to maintain air circulation. '
            'Avoid overhead irrigation that wets foliage unnecessarily.'
        ),
        'Moderate': (
            'Anthracnose conditions are developing. '
            'Apply copper-based fungicide (copper oxychloride) preventively. '
            'Remove and destroy infected fruit, leaves, and twigs. '
            'Reduce canopy density to improve airflow and shorten leaf wetness periods.'
        ),
        'High': (
            'URGENT — Anthracnose outbreak risk is HIGH. '
            'High humidity and wet season conditions (NASA POWER, 1991–2020: about 325–525 mm/month, Jun–Sep) '
            'are ideal for this fungal disease. '
            'Apply mancozeb or copper hydroxide immediately. '
            'Collect and destroy all fallen infected fruits. '
            'Coordinate with DA extension officer for area-wide spray schedule.'
        ),
    },
    'Fruit Fly': {
        'Low': (
            'Fruit Fly activity is low. '
            'Deploy methyl eugenol bait traps to monitor adult population levels.'
        ),
        'Moderate': (
            'Fruit Fly risk is moderate. '
            'Install protein-bait spray stations to attract and kill adults. '
            'Harvest fruit promptly at appropriate maturity to minimize infestation. '
            'Remove and bury any fallen infested fruit to break the breeding cycle.'
        ),
        'High': (
            'URGENT — Fruit Fly outbreak risk is HIGH. '
            'Warm, dry season conditions are driving population activity. '
            'Apply malathion-based bait spray at weekly intervals. '
            'Bag fruits before color break where possible. '
            'Alert neighboring farms — fruit fly is highly mobile and spreads rapidly.'
        ),
    },
    'Mealybugs': {
        'Low': (
            'Mealybug activity is low. '
            'Monitor new shoots and leaf undersides for white cottony colonies.'
        ),
        'Moderate': (
            'Mealybug colonies are developing. '
            'Apply imidacloprid or chlorpyrifos targeting young nymphs. '
            'Check for ant activity — ants protect mealybug colonies. '
            'Install sticky bands on trunks to disrupt ant access.'
        ),
        'High': (
            'URGENT — Mealybug outbreak risk is HIGH. '
            'Dense colonies cause sooty mold and honeydew accumulation, reducing fruit quality. '
            'Apply systemic insecticide (imidacloprid) and remove heavily infested shoots. '
            'Balanga City records show Mango Hoppers are most active November–February — '
            'coordinate treatment timing with the Agricultural Office accordingly.'
        ),
    },
    # ── Powdery Mildew (Oidium mangiferae) — DRY-season flowering disease ──────
    'Powdery Mildew': {
        'Low': (
            'Powdery Mildew risk is low. '
            'Inspect panicles and young leaves for white powdery patches during the '
            'cool, dewy mornings of the flowering season.'
        ),
        'Moderate': (
            'Powdery Mildew conditions are developing on the flowers. '
            'Apply wettable sulfur or a triazole (e.g. myclobutanil) at early bloom. '
            'Avoid overhead misting that prolongs dew; keep the canopy open. '
            'Unlike Anthracnose, this fungus thrives in DRY weather with cool nights — '
            'no rain is needed for infection.'
        ),
        'High': (
            'URGENT — Powdery Mildew outbreak risk is HIGH during flowering. '
            'Heavy panicle infection causes flower blight and severe fruit-set loss. '
            'Apply sulfur or a systemic triazole immediately and repeat per label. '
            'Dry-season flowering (December–March) with moderate humidity and cool '
            'nights is the documented high-risk window in Balanga City.'
        ),
    },
    # ── Sooty Mold (Capnodium spp.) — grows on sap-sucker honeydew ─────────────
    'Sooty Mold': {
        'Low': (
            'Sooty Mold risk is low. '
            'Monitor for sap-sucking insects (mealybugs, hoppers) — sooty mold only '
            'develops on the honeydew they secrete.'
        ),
        'Moderate': (
            'Sooty Mold is developing on honeydew deposits. '
            'Control the underlying mealybug/hopper population (imidacloprid) — '
            'removing the honeydew source stops the mold. '
            'Wash heavily coated leaves and improve canopy airflow.'
        ),
        'High': (
            'URGENT — Sooty Mold coverage is HIGH. '
            'A black fungal film is blocking photosynthesis and downgrading fruit. '
            'Treat the sap-sucking insects driving the honeydew first, then wash the '
            'canopy. Dense dry-season hopper/mealybug colonies are the usual cause.'
        ),
    },
}

# ── Seasonal context per mango pest ──────────────────────────────────────────

_MANGO_SEASONAL_CONTEXT = {
    'Anthracnose': (
        'Anthracnose is most severe during the wet season (June–November) when '
        'Balanga City receives about 325–525 mm of rainfall per month then (NASA POWER, 1991–2020). '
        'Post-harvest fruit also remains susceptible during transport and storage.'
    ),
    'Fruit Fly': (
        'Fruit Fly is most active during the dry season (December–May) when '
        'temperatures are warm and mango fruit is setting. '
        'Peak risk coincides with mango fruiting months (March–May).'
    ),
    'Mealybugs': (
        'Mango Hoppers (mealybugs) are documented in Balanga City official records '
        'from November to February, coinciding with the dry season mango flowering period. '
        'Official records show 14–21 ha affected per occurrence from 2021–2023.'
    ),
    'Powdery Mildew': (
        'Powdery Mildew (Oidium mangiferae) is a dry-season flowering disease. '
        'It peaks December–March when cool nights, morning dew and moderate humidity '
        'coincide with panicle emergence — and, unlike Anthracnose, it is suppressed '
        'by heavy rain that washes spores off the flowers.'
    ),
    'Sooty Mold': (
        'Sooty Mold (Capnodium spp.) grows on the honeydew excreted by mango hoppers '
        'and mealybugs, so it tracks dry-season (December–March) sap-sucker activity '
        'under warm, moderately humid conditions rather than rainfall.'
    ),
}


def _mango_season(month: int) -> str:
    return 'Wet' if 6 <= month <= 11 else 'Dry'


# kept for backward compat (routes.py does not call this directly)
def _season(month: int) -> str:
    return _mango_season(month)


def _build_mango_explanation(month: int, temp: float, humidity: float,
                              growth_stage: str, pest: str, severity: str) -> list:
    """Build human-readable explainability bullets for Mango DSS output."""
    season = _mango_season(month)
    bullets = []

    if season == 'Wet':
        bullets.append(
            f'Month {month} falls in the WET SEASON (June–November). '
            'Balanga City receives about 120–525 mm/month during this period (NASA POWER, 1991–2020), '
            'creating sustained leaf wetness that drives Anthracnose (fungal) outbreak risk.'
        )
    else:
        bullets.append(
            f'Month {month} falls in the DRY SEASON (December–May). '
            'Dry season conditions (about 27–170 mm/month, NASA POWER, 1991–2020) favor Mango Hopper activity '
            'and Fruit Fly populations, coinciding with mango flowering and fruiting in Balanga City.'
        )

    if humidity >= 80 and season == 'Wet':
        bullets.append(
            f'Humidity of {humidity}% combined with wet season conditions creates HIGH Anthracnose '
            'risk. Sustained rainfall above 400 mm/month keeps leaves wet long enough for '
            'Colletotrichum gloeosporioides spore germination and infection.'
        )
    elif humidity >= 70:
        bullets.append(
            f'Humidity of {humidity}% is at a moderate-to-elevated level — Mealybug colonies '
            'develop actively at these conditions, particularly on new shoots and flower panicles.'
        )
    else:
        bullets.append(
            f'Low humidity ({humidity}%) is characteristic of peak dry season — '
            'Fruit Fly populations and Mango Hoppers (mealybugs) are most active '
            'under these warm, dry conditions.'
        )

    if temp >= 31 and season == 'Dry':
        bullets.append(
            f'Temperature of {temp}°C is warm and typical of dry season conditions. '
            'Fruit Fly populations peak during March–May fruiting at temperatures above 30°C.'
        )
    elif temp >= 28:
        bullets.append(
            f'Temperature of {temp}°C sustains year-round pest activity. '
            'Mango pest populations remain active above 28°C in Balanga\'s climate.'
        )
    else:
        bullets.append(
            f'Temperature of {temp}°C is relatively moderate. '
            'Cooler temperatures slow insect development but fungal pressure '
            '(Anthracnose) persists with adequate humidity.'
        )

    if growth_stage == 'Flowering':
        bullets.append(
            'Flowering stage is highest-risk for Mango Hoppers — official Balanga City records '
            'show hopper outbreaks consistently in November–February, '
            'coinciding with flowering. Action threshold: 51 insects/flower panicle.'
        )
    elif growth_stage == 'Fruiting':
        bullets.append(
            'Fruiting stage — Fruit Fly activity peaks when fruit is developing (March–May). '
            'Monitor for puncture marks and premature fruit drop.'
        )
    elif growth_stage == 'Vegetative':
        bullets.append(
            'Vegetative stage — lower direct fruit pest risk. '
            'Monitor for Mealybug colonies on new shoots and leaf undersides.'
        )

    if pest == 'Mealybugs':
        bullets.append(
            'Balanga City Agriculture Office records show Mango Hoppers caused '
            '14–21 ha damage per occurrence from 2021–2023 (five documented outbreaks). '
            'Seasonal pattern: consistently November–February during the flowering period.'
        )

    return bullets


def predict_mango(month: int, temp: float, humidity: float, growth_stage: str) -> dict:
    """
    Rule-based pest/disease prediction for Mango (documented agronomy — see
    NEW_CLASS_AGRONOMY.md). The caller passes the daytime-high temperature as
    ``temp`` (the rule describes field heat). Classes, in priority order:

      1. Wet season + very humid (RH≥80)        → Anthracnose (High)  — wet fungal peak
      2. Wet season + humid (RH≥72)             → Anthracnose (Moderate)
      3. Dry-season flowering, mild, RH 58–80   → Powdery Mildew      — dry flowering disease
      4. Hot + dry (T≥31)                       → Fruit Fly (Moderate/Low)
      5. Dry + warm + RH≥75                      → Sooty Mold          — on hopper honeydew
      6. Moderate-to-high humidity (RH≥70)      → Mealybugs (Moderate)
      7. Default                                → Anthracnose (Low)

    Powdery Mildew and Sooty Mold are separable from Anthracnose because they need
    DRY conditions (no free rain), whereas Anthracnose needs the wet season with
    sustained leaf wetness.
    """
    season = _mango_season(month)
    is_wet = season == 'Wet'
    is_flowering_window = month in (12, 1, 2, 3)   # dry-season panicle/flowering

    if humidity >= 80 and is_wet:
        pest, severity = 'Anthracnose', 'High'
    elif is_wet and humidity >= 72:
        pest, severity = 'Anthracnose', 'Moderate'
    elif is_flowering_window and not is_wet and 58 <= humidity <= 80 and temp < 33:
        pest     = 'Powdery Mildew'
        severity = 'High' if (humidity >= 68 and temp <= 31) else 'Moderate'
    elif temp >= 31 and not is_wet:
        pest     = 'Fruit Fly'
        severity = 'Moderate' if humidity >= 65 else 'Low'
    elif not is_wet and humidity >= 75:
        pest, severity = 'Sooty Mold', 'Moderate'
    elif humidity >= 70:
        pest, severity = 'Mealybugs', 'Moderate'
    else:
        pest, severity = 'Anthracnose', 'Low'

    advice           = _MANGO_PEST_ADVICE.get(pest, {}).get(severity, '')
    seasonal_context = _MANGO_SEASONAL_CONTEXT.get(pest, '')
    explanation      = _build_mango_explanation(month, temp, humidity, growth_stage, pest, severity)

    return {
        'predicted_pest':      pest,
        'pest_confidence':     None,
        'top_pests':           [],
        'severity':            severity,
        'severity_confidence': None,
        'risk_color':          RISK_COLORS[severity],
        'advice':              advice,
        'explanation':         explanation,
        'seasonal_context':    seasonal_context,
        'method':              'Rule-Based Expert System',
        'input_summary': {
            'month':        month,
            'temp':         temp,
            'humidity':     humidity,
            'growth_stage': growth_stage,
            'season':       season,
        },
    }


# ══════════════════════════════════════════════════════════════════════════════
# EGGPLANT — Rule-Based DSS using official Balanga City outbreak records
# Source: Balanga City Agriculture Office, 2022–2025
# Pest: Eggplant Fruit Borer (Leucinodes orbonalis)
# ══════════════════════════════════════════════════════════════════════════════

_EGGPLANT_PEST_ADVICE = {
    'Fruit Borer': {
        'Low': (
            'Fruit Borer risk is currently low based on seasonal patterns. '
            'Maintain weekly scouting — inspect fruits for bore holes and frass. '
            'Deploy pheromone traps to track adult moth activity. '
            'Remove and destroy any infested fruits found immediately.'
        ),
        'Moderate': (
            'Fruit Borer activity is moderate. '
            'Increase scouting to every 5 days and record larval counts. '
            'If infestation reaches the official action threshold of 6 larvae/plant, '
            'apply chlorantraniliprole (Coragen) or spinosad per label rates. '
            'Consider paper bagging of developing fruits as a physical barrier. '
            'Remove and bury all infested fruits to disrupt the larval cycle.'
        ),
        'High': (
            'URGENT — Fruit Borer outbreak risk is HIGH. '
            'Conditions closely match Balanga City dry-season outbreak periods '
            '(Jan–May 2022, Jan–Apr 2024 — up to 6 ha affected). '
            'Action threshold: 6 larvae/plant — treat immediately if reached. '
            'Apply chlorantraniliprole at 7–10-day intervals; rotate with spinosad '
            'to prevent resistance. Collect and destroy ALL infested fruits. '
            'Coordinate with Balanga City Agriculture Office for area-wide advisory.'
        ),
    },
}

_EGGPLANT_PEST_ADVICE.update({
    # ── Aphids (Aphis gossypii) — warm, dry, low-humidity insect / virus vector ─
    'Aphids': {
        'Low': (
            'Aphid activity is low. Check leaf undersides and growing tips for small '
            'green/black colonies. Conserve natural enemies (ladybird beetles, syrphids).'
        ),
        'Moderate': (
            'Aphid colonies are building under warm, dry conditions. '
            'Hose off colonies or apply insecticidal soap / neem; spot-treat with '
            'a selective aphicid if colonies spread. Aphids also transmit viruses — '
            'rogue out virus-symptomatic plants.'
        ),
        'High': (
            'URGENT — Aphid outbreak risk is HIGH under hot, dry weather. '
            'Rapid colony growth is curling new leaves and spreading viruses. '
            'Apply a recommended aphicid (e.g. pymetrozine) and remove the most '
            'heavily infested shoots; protect beneficials by spot-spraying.'
        ),
    },
    # ── Bacterial Wilt (Ralstonia solanacearum) — hot + wet soil-borne disease ──
    'Bacterial Wilt': {
        'Low': (
            'Bacterial Wilt risk is low. Ensure good drainage and avoid moving soil '
            'or water from previously wilted fields. Use grafted or resistant rootstock '
            'where available.'
        ),
        'Moderate': (
            'Bacterial Wilt conditions are developing under hot, wet weather. '
            'Improve drainage immediately, remove and destroy wilting plants with the '
            'surrounding soil, and avoid overhead irrigation. There is no curative '
            'spray — sanitation and drainage are the controls.'
        ),
        'High': (
            'URGENT — Bacterial Wilt outbreak risk is HIGH. '
            'Hot temperatures with waterlogged, humid conditions drive sudden whole-plant '
            'wilting. Rogue and destroy affected plants, stop water movement between '
            'plots, and coordinate with the Balanga City Agriculture Office. Plan '
            'crop rotation away from solanaceous crops.'
        ),
    },
    # ── Phomopsis Blight (Phomopsis vexans) — warm + humid + wet fungal disease ─
    'Phomopsis Blight': {
        'Low': (
            'Phomopsis Blight risk is low. Use clean seed and inspect leaves and fruit '
            'for sunken spots. Maintain canopy airflow to shorten leaf wetness.'
        ),
        'Moderate': (
            'Phomopsis Blight conditions are developing under warm, humid, wet weather. '
            'Apply a protectant fungicide (mancozeb/chlorothalonil), remove infected '
            'fruit and leaves, and avoid overhead irrigation.'
        ),
        'High': (
            'URGENT — Phomopsis Blight outbreak risk is HIGH. '
            'Sustained leaf wetness and high humidity are driving leaf blight and fruit '
            'rot. Apply fungicide promptly, destroy rotted fruit, and improve drainage '
            'and spacing for airflow.'
        ),
    },
    # ── Cercospora Leaf Spot (Cercospora spp.) — warm + humid foliar disease ────
    'Cercospora Leaf Spot': {
        'Low': (
            'Cercospora Leaf Spot risk is low. Scout lower leaves for small angular '
            'spots. Keep the canopy open and avoid wetting foliage late in the day.'
        ),
        'Moderate': (
            'Cercospora Leaf Spot is developing under warm, humid conditions. '
            'Apply a protectant fungicide (mancozeb), remove spotted lower leaves, and '
            'improve airflow to reduce leaf wetness duration.'
        ),
        'High': (
            'URGENT — Cercospora Leaf Spot outbreak risk is HIGH. '
            'Heavy foliar spotting and defoliation are reducing yield. Apply fungicide '
            'on a regular schedule, remove infected debris, and widen spacing for '
            'ventilation.'
        ),
    },
})

_EGGPLANT_SEASONAL_CONTEXT = {
    'Fruit Borer': (
        'Eggplant Fruit Borer (Leucinodes orbonalis) is a documented dry-season pest '
        'in Balanga City official records (2022–2025). '
        'Outbreaks occur from October through May, with 3–6 ha affected per occurrence. '
        'Peak risk: January–April, when warm temperatures (≥30°C) and low humidity '
        'coincide with fruiting. No wet-season (June–September) outbreaks have been '
        'recorded in the Balanga City Agriculture Office data.'
    ),
    'Aphids': (
        'Aphids (Aphis gossypii) thrive in warm, dry weather (dry-season and '
        'transition months) with low–moderate humidity; heavy rain suppresses '
        'colonies. Besides direct feeding, they transmit viruses, so dry-spell '
        'build-ups deserve early attention.'
    ),
    'Bacterial Wilt': (
        'Bacterial Wilt (Ralstonia solanacearum) is the most destructive wet-season '
        'eggplant disease in the humid tropics — it favours hot temperatures (≥30°C) '
        'with high humidity and waterlogged soil (June–September), causing sudden wilt.'
    ),
    'Phomopsis Blight': (
        'Phomopsis Blight (Phomopsis vexans) develops under warm, humid, wet conditions '
        'with prolonged leaf wetness, causing leaf blight, damping-off and fruit rot — '
        'mainly in the wet season and wet transition months.'
    ),
    'Cercospora Leaf Spot': (
        'Cercospora Leaf Spot (Cercospora spp.) appears in warm, humid weather with '
        'moderate rainfall (transition and early-wet months), causing foliar spotting '
        'and, if unchecked, defoliation.'
    ),
}


def _eggplant_season(month: int) -> str:
    return 'Wet' if 6 <= month <= 9 else 'Dry'


def _build_eggplant_explanation(month: int, temp: float, humidity: float,
                                growth_stage: str, severity: str,
                                pest: str = 'Fruit Borer') -> list:
    """Build human-readable explainability bullets for Eggplant DSS output.

    Eggplant is now multi-class. The detailed Fruit-Borer threshold narrative below
    only applies to Fruit Borer; for the other classes (Aphids and the diseases) a
    concise, class-appropriate explanation is returned so the bullets never assert
    Fruit-Borer specifics for a different outbreak. The class-correct seasonal
    context is attached separately by the caller."""
    season = _eggplant_season(month)
    bullets = []

    if pest != 'Fruit Borer':
        szn = 'wet season (June–September)' if season == 'Wet' else 'dry season (October–May)'
        bullets.append(f'Month {month} falls in the {szn} for eggplant in Balanga City.')
        if humidity >= 80:
            bullets.append(f'High humidity ({humidity}%) with warm temperatures strongly '
                           f'favours {pest} development.')
        elif humidity >= 70:
            bullets.append(f'Moderately high humidity ({humidity}%) supports {pest} activity.')
        else:
            bullets.append(f'Lower humidity ({humidity}%) at {temp}°C shapes the pressure for {pest}.')
        bullets.append(f'Temperature of {temp}°C and the {growth_stage} stage are factored into the '
                       f'risk for {pest}.')
        bullets.append(f'See the seasonal context note for {pest}\'s documented favouring conditions.')
        return bullets

    if season == 'Dry':
        bullets.append(
            f'Month {month} falls within the documented Balanga City Fruit Borer '
            f'outbreak window (October–May) — dry-season pest pressure applies.'
        )
    else:
        bullets.append(
            f'Month {month} is in the wet season (June–September) — no wet-season '
            f'Fruit Borer outbreaks have been recorded in Balanga City official data.'
        )

    if temp >= 31:
        bullets.append(
            f'Temperature of {temp}°C exceeds 31°C — warm, dry-season heat accelerates '
            f'Fruit Borer larval development and increases infestation pressure.'
        )
    elif temp >= 28:
        bullets.append(
            f'Temperature of {temp}°C is within the warm range (28–31°C) where '
            f'Fruit Borer populations remain active through the dry season.'
        )
    else:
        bullets.append(
            f'Temperature of {temp}°C is relatively cool — may slow Fruit Borer '
            f'development, though scouting should continue.'
        )

    if humidity < 60:
        bullets.append(
            f'Low humidity ({humidity}%) is consistent with peak dry-season conditions '
            f'that favor adult Fruit Borer moth activity and egg-laying.'
        )
    elif humidity < 75:
        bullets.append(
            f'Moderate humidity ({humidity}%) — Fruit Borer risk persists, '
            f'particularly during transition months (October–November, April–May).'
        )
    else:
        bullets.append(
            f'High humidity ({humidity}%) is less typical of peak outbreak conditions — '
            f'official records show outbreaks predominantly during drier months.'
        )

    if growth_stage in ('Fruiting', 'Flowering'):
        bullets.append(
            f'{growth_stage} stage is highest risk — Fruit Borer larvae bore directly '
            f'into developing fruits, causing immediate and visible yield loss.'
        )
    elif growth_stage == 'Vegetative':
        bullets.append(
            'Vegetative stage presents lower direct fruit risk — monitor shoot tips '
            'for early borer entry and scout regularly before fruiting begins.'
        )
    else:
        bullets.append(
            f'{growth_stage} stage — maintain 7-day scouting intervals as recommended '
            f'by the Balanga City Agriculture Office for Fruit Borer management.'
        )

    bullets.append(
        'Official action threshold: 6 larvae/plant (Balanga City Agriculture Office). '
        'Apply chemical intervention when scouting confirms this level is reached.'
    )

    if severity == 'High':
        bullets.append(
            'Current conditions mirror the January–April 2024 outbreak (6 ha affected — '
            'peak on record). Highest vigilance and immediate scouting are recommended.'
        )
    elif severity == 'Moderate':
        bullets.append(
            'Conditions resemble October–November transition outbreaks (3–5 ha documented '
            'in 2022–2025 records). Preventive treatment is recommended before threshold is reached.'
        )

    return bullets


def predict_eggplant(month: int, temp: float, humidity: float, growth_stage: str) -> dict:
    """
    Rule-based DSS prediction for Eggplant (documented agronomy — see
    NEW_CLASS_AGRONOMY.md). The caller passes the daytime-high temperature as
    ``temp``. Five classes are emitted by their distinct climatic envelopes:

      WET season (Jun–Sep) diseases
        1. Hot (≥30) + very humid (RH≥80) + wet   → Bacterial Wilt (High/Moderate)
        2. Warm + humid (RH≥78), wet              → Phomopsis Blight (High/Moderate)
        3. Humid (RH≥72), wet                     → Cercospora Leaf Spot
      TRANSITION (Oct–Nov)
        4. Humid (RH≥72)                          → Cercospora Leaf Spot
      DRY season (Oct–May) insect pests
        5. Hot (≥30) + dry (RH<70)                → Fruit Borer (High)
        6. Warm (≥28) + dry (RH<68)               → Aphids (Moderate)
        7. Remaining dry / transition months      → Fruit Borer (Moderate)
        8. Cooler wet fallback                    → Cercospora Leaf Spot (Low)

    Fruit Borer remains the anchored dominant class (the only one with real Balanga
    records); the diseases occupy the wet/humid envelope it never did, and Aphids
    take the warm-dry low-humidity niche.
    """
    season        = _eggplant_season(month)        # Wet = Jun–Sep
    is_wet        = season == 'Wet'
    is_peak_dry   = month in (12, 1, 2, 3, 4, 5)
    is_transition = month in (10, 11)
    is_cool_dry   = month in (11, 12, 1, 2)         # cooler dry / transition — aphid window

    if is_wet and temp >= 30 and humidity >= 80:
        pest     = 'Bacterial Wilt'
        severity = 'High' if humidity >= 86 else 'Moderate'
    elif is_wet and humidity >= 78:
        pest     = 'Phomopsis Blight'
        severity = 'High' if (humidity >= 88 and temp >= 29) else 'Moderate'
    elif is_wet and humidity >= 72:
        pest     = 'Cercospora Leaf Spot'
        severity = 'Moderate' if humidity >= 75 else 'Low'   # mild leaf wetness → Low
    elif is_transition and humidity >= 72:
        pest     = 'Cercospora Leaf Spot'
        severity = 'Moderate' if humidity >= 76 else 'Low'
    elif (is_cool_dry or is_transition) and temp < 32 and humidity < 70:
        # Aphids: warm-not-hot, dry, cool-season window (heavy rain/hot days excluded)
        pest     = 'Aphids'
        severity = 'High' if humidity < 56 else ('Low' if humidity >= 64 else 'Moderate')
    elif is_peak_dry and temp >= 30 and humidity < 70:
        pest, severity = 'Fruit Borer', 'High'
    elif is_peak_dry and temp >= 28 and humidity < 72:
        pest, severity = 'Fruit Borer', 'Moderate'
    elif is_transition:
        pest, severity = 'Fruit Borer', 'Moderate'
    elif season == 'Dry':
        # residual mild dry days — genuine low-pressure conditions
        pest, severity = 'Fruit Borer', 'Low'
    else:
        pest, severity = 'Cercospora Leaf Spot', 'Low'

    advice           = _EGGPLANT_PEST_ADVICE.get(pest, {}).get(severity, '')
    seasonal_context = _EGGPLANT_SEASONAL_CONTEXT.get(pest, '')
    explanation      = _build_eggplant_explanation(month, temp, humidity, growth_stage, severity, pest)

    return {
        'predicted_pest':      pest,
        'pest_confidence':     None,
        'top_pests':           [],
        'severity':            severity,
        'severity_confidence': None,
        'risk_color':          RISK_COLORS[severity],
        'advice':              advice,
        'explanation':         explanation,
        'seasonal_context':    seasonal_context,
        'method':              'Rule-Based DSS (Outbreak Intelligence)',
        'input_summary': {
            'month':        month,
            'temp':         temp,
            'humidity':     humidity,
            'growth_stage': growth_stage,
            'season':       season,
        },
    }
