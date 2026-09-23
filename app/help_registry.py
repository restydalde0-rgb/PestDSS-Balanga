"""Contextual help registry — the single source of every popover explanation.

PURELY PRESENTATIONAL. This module explains vocabulary the system already uses; it
computes nothing, predicts nothing, and is never consulted by a model, a
recommendation, a confidence value or a database write. Removing it would change
what the interface *says*, never what it *does*.

Composition rules (so no fact is ever typed twice):
  * pest / disease identity  → src/pest_taxonomy.TAXONOMY is the authority for the
    category ("Insect Pest" / "Fungal Disease"), the scientific agent and the icon.
    Only the plain-language description and symptoms are authored here.
  * machine-learning glossary → app.model_analysis._s16_help() is the authority for
    the wording of Accuracy, Precision, Recall, F1, Cross-validation, Confusion
    matrix, Decision Tree, Random Forest, Feature importance, Overfitting,
    Underfitting and Calibration. The Model Understanding help section and these
    popovers therefore cannot drift apart.

Language: Filipino is provided for the farmer-facing topics (pests and diseases,
risk, severity, confidence, season, growth stage, weather source). Administrative
and statistical topics stay English, matching how those pages already read.

Topic shape (every field optional except key/title/description):
    {
      'key': 'stem_borer',
      'title': 'Stem Borer',
      'eyebrow': 'Rice Insect Pest',            # small label above the title
      'subtitle': 'Scirpophaga / Chilo spp.',   # scientific agent
      'icon': 'bi-bug-fill',
      'description': '…',
      'blocks': [{'label': 'Common symptoms', 'items': [...]},
                 {'label': 'Why it matters', 'text': '…'}],
      'note': 'General reference — not a model output.',
      'fil': { …the same fields, translated… },
    }

To add a topic: add ONE entry here and put `data-help="<key>"` on the element.
No JavaScript change is required.
"""
import hashlib
import json
import threading

_lock = threading.Lock()
_cache = None

#: Shown on every pest/disease popover so a definition is never mistaken for a
#: prediction about the user's own field.
_PEST_NOTE = 'General agronomic reference — not a model output.'
_PEST_NOTE_FIL = 'Pangkalahatang sanggunian sa agrikultura — hindi ito output ng modelo.'


# ── Pest & disease descriptions ──────────────────────────────────────────────
# Category, scientific agent and icon come from pest_taxonomy.TAXONOMY; only the
# plain-language text lives here, keyed by the SAME class name the models predict.
_PEST_CONTENT = {
    # ── Rice ────────────────────────────────────────────────────────────────
    'Brown Planthopper': {
        'description': ('A sap-sucking insect that feeds in dense colonies at the '
                        'base of rice tillers, draining the plant and spreading '
                        'virus diseases.'),
        'symptoms': ['Yellowing at the base of tillers',
                     '"Hopperburn" — circular patches of dried, brown plants',
                     'Sticky honeydew and sooty mould on lower leaves',
                     'Insects visible at the waterline when plants are parted'],
        'why': ('A dense population can dry a patch of the field within days, and '
                'the same insect transmits grassy stunt and ragged stunt viruses.'),
        'fil': {
            'description': ('Insektong sumisipsip ng dagta sa puno ng mga suwi ng '
                            'palay; nakakapaghatid din ito ng sakit na virus.'),
            'symptoms': ['Naninilaw na puno ng suwi',
                         '"Hopperburn" — bilog na tuyong bahagi ng palayan',
                         'Malagkit na honeydew at itim na amag sa ibabang dahon',
                         'Nakikita ang insekto sa may tubig kapag hinawi ang puno'],
            'why': ('Sa dami nito, matutuyo ang bahagi ng palayan sa loob lamang ng '
                    'ilang araw, at nagdadala pa ito ng grassy stunt at ragged '
                    'stunt virus.'),
        },
    },
    'Stem Borer': {
        'description': ('Moth larvae that hatch on the leaves and tunnel down inside '
                        'the rice stem, cutting the flow of water and nutrients.'),
        'symptoms': ['Dead hearts — the central shoot dries while the plant is young',
                     'White heads — empty, whitish panicles at flowering',
                     'Hollow stems with small entry holes'],
        'why': ('Tillers cut off from the roots cannot fill grain, so damage at '
                'flowering translates almost directly into lost yield.'),
        'fil': {
            'description': ('Uod ng gamu-gamo na pumapasok at umuukit sa loob ng '
                            'tangkay ng palay, kaya naputol ang daloy ng sustansya.'),
            'symptoms': ['Dead heart — natutuyo ang gitnang usbong habang bata pa',
                         'White head — puti at walang laman na uhay sa pamumulaklak',
                         'Guwang na tangkay na may maliliit na butas'],
            'why': ('Ang suwing naputulan ng sustansya ay hindi na makakapagpuno ng '
                    'butil, kaya tuwirang nababawasan ang ani.'),
        },
    },
    'Leaf Folder': {
        'description': ('Larvae that fold a rice leaf around themselves with silk and '
                        'scrape away the green tissue inside the fold.'),
        'symptoms': ['Leaves folded or rolled lengthwise',
                     'Long white or pale streaks where tissue was scraped',
                     'Papery, dried leaf tips',
                     'A larva found inside when the fold is opened'],
        'why': ('Scraped leaves photosynthesise poorly. Damage to the flag leaf near '
                'booting matters most, because that leaf feeds the developing grain.'),
        'fil': {
            'description': ('Uod na tinutupi ang dahon ng palay gamit ang sinulid at '
                            'kinakayod ang berdeng bahagi sa loob.'),
            'symptoms': ['Nakatupi o nakarolyong dahon',
                         'Mahahabang puti o maputlang guhit sa dahon',
                         'Tuyo at parang papel na dulo ng dahon',
                         'May uod sa loob kapag binuksan ang tupi'],
            'why': ('Humihina ang photosynthesis ng nakayod na dahon. Mas mabigat ang '
                    'epekto kapag ang flag leaf ang tinamaan bago mamuwalan.'),
        },
    },
    'Rice Blast': {
        'description': ('A fungal disease that attacks leaves, nodes and the neck of '
                        'the panicle, especially during cool nights with long dew '
                        'periods and high humidity.'),
        'symptoms': ['Spindle or diamond-shaped lesions with grey centres',
                     'Brown to greyish borders around each lesion',
                     'Neck blast — the panicle base rots and the head turns whitish',
                     'Blackened, shrivelled nodes'],
        'why': ('Neck blast can empty an entire panicle, so a late infection costs far '
                'more yield than the same amount of leaf damage.'),
        'fil': {
            'description': ('Sakit na dulot ng fungus na umaatake sa dahon, buko at '
                            'leeg ng uhay, lalo na kapag malamig ang gabi, mataas ang '
                            'halumigmig at matagal ang hamog.'),
            'symptoms': ['Hugis-sibat na batik na kulay abo ang gitna',
                         'Kayumanggi hanggang abuhing gilid ng bawat batik',
                         'Neck blast — nabubulok ang leeg ng uhay at namumuti ito',
                         'Nangingitim at nanguurong na buko'],
            'why': ('Kayang mawalan ng laman ang buong uhay sa neck blast, kaya mas '
                    'malaki ang pinsala ng huling impeksyon kaysa sa dahon lamang.'),
        },
    },
    'Rice Tungro': {
        'description': ('A virus complex carried from plant to plant by the green '
                        'leafhopper. The insect is the carrier; the virus itself does '
                        'the damage.'),
        'symptoms': ['Yellow to orange discolouration starting at the leaf tip',
                     'Stunted plants with noticeably fewer tillers',
                     'Delayed flowering and partly filled grain'],
        'why': ('An infected plant cannot be cured, so management is aimed at the '
                'leafhopper and at resistant varieties — not at treating the disease.'),
        'fil': {
            'description': ('Sakit na virus na dala ng green leafhopper mula sa isang '
                            'halaman patungo sa iba. Ang insekto ang tagadala; ang '
                            'virus ang nagdudulot ng pinsala.'),
            'symptoms': ['Naninilaw hanggang kulay-kahel mula sa dulo ng dahon',
                         'Bansot na halaman na kakaunti ang suwi',
                         'Naaantalang pamumulaklak at kulang ang laman ng butil'],
            'why': ('Hindi na magagamot ang halamang tinamaan, kaya ang leafhopper at '
                    'ang matibay na barayti ang pinupuntirya, hindi ang sakit mismo.'),
        },
    },
    'Bacterial Leaf Blight': {
        'description': ('A bacterial disease that enters through leaf wounds and water '
                        'pores and spreads fastest in wind-driven rain and standing '
                        'water.'),
        'symptoms': ['Water-soaked streaks starting at the leaf margin',
                     'Lesions turning yellow, then straw-coloured, along the edges',
                     'Kresek — sudden wilting and death of young seedlings',
                     'Milky bacterial ooze from a cut leaf held in clear water'],
        'why': ('Losses are heaviest when the crop is infected early or when storms '
                'wound the leaves, and no spray reliably cures an infected field.'),
        'fil': {
            'description': ('Sakit na bakterya na pumapasok sa sugat at butas ng dahon; '
                            'mabilis kumalat kapag may bagyo, ulan at tubig na nakatigil.'),
            'symptoms': ['Parang basang guhit mula sa gilid ng dahon',
                         'Naninilaw hanggang kulay-dayami ang gilid ng dahon',
                         'Kresek — biglaang pagkalanta at pagkamatay ng punla',
                         'Gatas na likido mula sa hiwang dahon kapag inilubog sa tubig'],
            'why': ('Pinakamalaki ang pinsala kapag maaga ang impeksyon o kapag '
                    'nasugatan ng bagyo ang dahon; walang spray na tiyak na lunas.'),
        },
    },

    # ── Mango ───────────────────────────────────────────────────────────────
    'Fruit Fly': {
        'description': ('The female punctures ripening mango skin and lays eggs beneath '
                        'it; the maggots then feed inside the flesh.'),
        'symptoms': ['Small puncture marks, sometimes with oozing sap',
                     'Soft, sunken patches on otherwise sound fruit',
                     'Maggots and brown rot inside when the fruit is cut',
                     'Premature fruit drop'],
        'why': ('Damage is hidden until the fruit is opened, which makes infested lots '
                'unsellable and creates problems for shipment beyond the province.'),
        'fil': {
            'description': ('Tinutusok ng inahing langaw ang balat ng hinog na mangga at '
                            'nangingitlog sa loob; kumakain ang uod sa laman.'),
            'symptoms': ['Maliliit na butas, minsan may tumutulong dagta',
                         'Malambot at lubog na bahagi ng bunga',
                         'May uod at kayumangging bulok sa loob kapag hiniwa',
                         'Maagang paglaglag ng bunga'],
            'why': ('Nakatago ang pinsala hanggang hiwain ang bunga, kaya hindi na '
                    'maibenta ang tinamaang ani at nahihirapan sa padala sa labas.'),
        },
    },
    'Mealybugs': {
        'description': ('Soft, white, wax-covered insects that gather on flower '
                        'panicles, young shoots and fruit stalks and suck sap.'),
        'symptoms': ['White cottony masses in leaf axils and on panicles',
                     'Sticky honeydew on leaves and fruit',
                     'Black sooty mould growing on the honeydew',
                     'Distorted or drying flush and flowers'],
        'why': ('Feeding on the panicle reduces fruit set, and the honeydew they leave '
                'behind downgrades the appearance of the fruit that does form.'),
        'fil': {
            'description': ('Malambot at maputing insektong may waks na nagkukumpol sa '
                            'bulaklak, murang usbong at tangkay ng bunga.'),
            'symptoms': ['Parang bulak na puting kumpol sa singit ng dahon at bulaklak',
                         'Malagkit na honeydew sa dahon at bunga',
                         'Itim na sooty mould na tumutubo sa honeydew',
                         'Baluktot o natutuyong usbong at bulaklak'],
            'why': ('Bumababa ang bilang ng namumungang bulaklak, at ang honeydew ay '
                    'nagpapapangit sa kalidad ng nabubuong bunga.'),
        },
    },
    'Anthracnose': {
        'description': ('The most damaging mango disease in wet weather. The fungus '
                        'infects flowers and young fruit and can stay latent until the '
                        'fruit ripens after harvest.'),
        'symptoms': ['Black, sunken spots on fruit that enlarge as it ripens',
                     'Blossom blight — panicles blacken and dry',
                     'Leaf spots with dark "tear-stain" streaks',
                     'Rot appearing days after harvest'],
        'why': ('It attacks at flowering and again after harvest, so one wet flowering '
                'season can cost both the fruit set and the shelf life.'),
        'fil': {
            'description': ('Pinakamapaminsalang sakit ng mangga kapag maulan. Tinatamaan '
                            'nito ang bulaklak at murang bunga at maaaring tumago hanggang '
                            'mahinog ang bunga pagkatapos anihin.'),
            'symptoms': ['Itim at lubog na batik sa bunga na lumalaki habang nahihinog',
                         'Blossom blight — nangingitim at natutuyo ang bulaklak',
                         'Batik sa dahon na may maiitim na guhit',
                         'Bulok na lumalabas ilang araw matapos anihin'],
            'why': ('Umaatake ito sa pamumulaklak at muli pagkatapos ng ani, kaya isang '
                    'maulang panahon ay puwedeng sumira sa bunga at sa tagal nito.'),
        },
    },
    'Powdery Mildew': {
        'description': ('A fungus that coats mango panicles, young fruit and the '
                        'underside of leaves with a fine white powder, favoured by dry '
                        'days with cool, humid nights.'),
        'symptoms': ['White powdery growth on flowers and young fruit',
                     'Flower and fruitlet drop',
                     'Distorted, greyish young fruit',
                     'Purplish-brown blotches on leaves after the powder clears'],
        'why': ('Because it strikes during flowering, an untreated infection removes '
                'the fruit before it ever develops.'),
        'fil': {
            'description': ('Fungus na nagbibigay ng pinong puting pulbos sa bulaklak, '
                            'murang bunga at ilalim ng dahon; lumalala kapag tuyo ang '
                            'araw ngunit malamig at maalinsangan ang gabi.'),
            'symptoms': ['Puting parang pulbos sa bulaklak at murang bunga',
                         'Paglaglag ng bulaklak at maliliit na bunga',
                         'Baluktot at abuhing murang bunga',
                         'Lilang-kayumangging batik sa dahon pagkatapos ng pulbos'],
            'why': ('Dahil sa pamumulaklak ito umaatake, natatanggal ang bunga bago pa '
                    'ito mabuo kapag hindi naagapan.'),
        },
    },
    'Sooty Mold': {
        'description': ('A black fungal film that grows on the honeydew excreted by '
                        'mealybugs, hoppers and scale insects. It lives on the sugar, '
                        'not on the plant tissue.'),
        'symptoms': ['Black soot-like coating on leaves, twigs and fruit',
                     'The coating rubs or washes off, leaving healthy tissue',
                     'Sap-sucking insects present above the affected parts'],
        'why': ('It blocks light and stains the fruit, but it is a symptom: the insects '
                'producing the honeydew are the real problem to treat.'),
        'fil': {
            'description': ('Itim na amag na tumutubo sa honeydew ng mealybug, hopper at '
                            'scale insect. Sa asukal ito nabubuhay, hindi sa halaman.'),
            'symptoms': ['Itim na parang uling na balot sa dahon, sanga at bunga',
                         'Natatanggal ito kapag kinuskos o hinugasan',
                         'May sumisipsip na insekto sa itaas ng tinamaang bahagi'],
            'why': ('Hinaharangan nito ang liwanag at pinapangit ang bunga, ngunit '
                    'sintomas lamang ito — ang insekto ang dapat gamutin.'),
        },
    },

    # ── Eggplant ────────────────────────────────────────────────────────────
    'Fruit Borer': {
        'description': ('The larva bores into eggplant shoots and then into the fruit, '
                        'feeding entirely from the inside.'),
        'symptoms': ['Wilting, drooping shoot tips',
                     'Entry holes plugged with sawdust-like frass',
                     'Tunnels and rotting flesh inside an outwardly sound fruit'],
        'why': ('It is the single largest cause of eggplant losses locally, and the '
                'damage is invisible until the fruit is cut open.'),
        'fil': {
            'description': ('Ang uod ay bumubutas sa usbong at pagkatapos ay sa bunga ng '
                            'talong, at sa loob ito kumakain.'),
            'symptoms': ['Nalalantang dulo ng usbong',
                         'Butas na may parang kusot na dumi',
                         'May lagusan at bulok sa loob ng bungang mukhang maayos'],
            'why': ('Ito ang pinakamalaking sanhi ng pagkalugi sa talong dito, at hindi '
                    'nakikita ang pinsala hangga\'t hindi hiniwa ang bunga.'),
        },
    },
    'Aphids': {
        'description': ('Small soft-bodied insects that cluster on growing tips and leaf '
                        'undersides, multiplying very quickly in warm, dry spells.'),
        'symptoms': ['Curled or cupped young leaves',
                     'Sticky honeydew and sooty mould',
                     'Stunted shoots and deformed new growth',
                     'Ants moving up and down the stems'],
        'why': ('Beyond the direct feeding damage, aphids transmit plant viruses that '
                'cannot be treated once established.'),
        'fil': {
            'description': ('Maliliit at malambot na insektong nagkukumpol sa dulo ng '
                            'usbong at ilalim ng dahon; napakabilis dumami kapag mainit '
                            'at tuyo ang panahon.'),
            'symptoms': ['Kulot o nakabaluktot na murang dahon',
                         'Malagkit na honeydew at itim na amag',
                         'Bansot na usbong at baluktot na bagong dahon',
                         'Mga langgam na umaakyat-baba sa tangkay'],
            'why': ('Bukod sa tuwirang pinsala, nagdadala ang aphids ng virus na hindi '
                    'na magagamot kapag nakapasok na.'),
        },
    },
    'Bacterial Wilt': {
        'description': ('A soil-borne bacterium that blocks the water-conducting tissue, '
                        'so the plant collapses while its leaves are still green.'),
        'symptoms': ['Sudden wilting with no yellowing beforehand',
                     'A brown ring inside a cut stem',
                     'Milky white ooze when a cut stem is suspended in clear water',
                     'Whole plants dying in patches'],
        'why': ('There is no chemical cure and the bacterium survives in the soil, so '
                'rotation and drainage matter more than spraying.'),
        'fil': {
            'description': ('Bakterya sa lupa na bumabara sa daluyan ng tubig, kaya '
                            'bumabagsak ang halaman habang berde pa ang dahon.'),
            'symptoms': ['Biglaang paglanta na walang paunang paninilaw',
                         'Kayumangging singsing sa loob ng hiwang tangkay',
                         'Puting gatas na lumalabas kapag inilubog sa malinaw na tubig',
                         'Namamatay ang halaman nang tipun-tipon'],
            'why': ('Walang kemikal na lunas at nananatili ang bakterya sa lupa, kaya '
                    'mas mahalaga ang pag-ikot ng tanim at maayos na patubig.'),
        },
    },
    'Phomopsis Blight': {
        'description': ('A fungus carried on seed and crop debris that attacks leaves, '
                        'stems and fruit, worst in warm humid weather.'),
        'symptoms': ['Round leaf spots with pale grey centres',
                     'Cankers and dieback on the stem',
                     'Sunken, soft, pale rot on the fruit',
                     'Tiny black dots inside older lesions'],
        'why': ('Because it survives on seed and old debris, an infected field tends to '
                'carry the problem into the next planting.'),
        'fil': {
            'description': ('Fungus na dala ng binhi at mga naiwang halaman; umaatake sa '
                            'dahon, tangkay at bunga, lalo na kapag mainit at maalinsangan.'),
            'symptoms': ['Bilog na batik sa dahon na maputlang abo ang gitna',
                         'Sugat at pagkamatay ng tangkay',
                         'Lubog at malambot na maputlang bulok sa bunga',
                         'Maliliit na itim na tuldok sa lumang batik'],
            'why': ('Dahil nabubuhay ito sa binhi at lumang halaman, madalas nadadala ang '
                    'problema sa susunod na tanim.'),
        },
    },
    'Cercospora Leaf Spot': {
        'description': ('A leaf-spotting fungus that spreads upward from the older '
                        'leaves during long humid periods.'),
        'symptoms': ['Angular to circular spots with greyish centres',
                     'A yellow halo around each spot',
                     'Spots merging until the leaf dries',
                     'Premature loss of the lower leaves'],
        'why': ('The fruit is not attacked directly, but losing leaves reduces the plant '
                'energy available to size the fruit.'),
        'fil': {
            'description': ('Fungus na nagbibigay ng batik sa dahon at umaakyat mula sa '
                            'mga lumang dahon kapag matagal na maalinsangan.'),
            'symptoms': ['Sulok-sulok hanggang bilog na batik na abuhin ang gitna',
                         'Dilaw na palibot sa bawat batik',
                         'Nagdurugtong ang mga batik hanggang matuyo ang dahon',
                         'Maagang pagkalagas ng ibabang dahon'],
            'why': ('Hindi tuwirang tinatamaan ang bunga, ngunit ang pagkalagas ng dahon '
                    'ay nagpapabawas sa lakas na pampalaki ng bunga.'),
        },
    },
}


# ── Topics authored here (not derived from another module) ───────────────────
# Farmer-facing entries carry a 'fil' block; administrative ones do not.
_AUTHORED = {
    # ── Prediction vocabulary ───────────────────────────────────────────────
    'risk_low': {
        'title': 'Low Risk',
        'eyebrow': 'Risk level',
        'icon': 'bi-shield-check',
        'description': ('The model estimates that current conditions are less '
                        'favourable for an outbreak of the predicted class.'),
        'blocks': [
            {'label': 'What it is based on',
             'text': 'Weather inputs, the crop growth stage and the outbreak patterns '
                     'recorded in the training data.'},
            {'label': 'Important',
             'text': 'Low risk does not guarantee that an outbreak cannot occur. '
                     'Routine field monitoring is still recommended.'},
        ],
        'fil': {
            'title': 'Mababang Panganib',
            'eyebrow': 'Antas ng panganib',
            'description': ('Tinataya ng modelo na hindi gaanong paborable ang '
                            'kasalukuyang kondisyon para sa outbreak ng nahulaang klase.'),
            'blocks': [
                {'label': 'Batay sa',
                 'text': 'Kondisyon ng panahon, yugto ng paglaki ng pananim, at mga '
                         'naitalang pattern ng outbreak sa training data.'},
                {'label': 'Mahalaga',
                 'text': 'Hindi garantiya ang mababang panganib na walang mangyayaring '
                         'outbreak. Nananatiling kailangan ang regular na pagmamasid.'},
            ],
        },
    },
    'risk_moderate': {
        'title': 'Moderate Risk',
        'eyebrow': 'Risk level',
        'icon': 'bi-exclamation-triangle',
        'description': ('Conditions are partly favourable for the predicted pest or '
                        'disease — enough to warrant closer watching, not an emergency.'),
        'blocks': [
            {'label': 'Suggested response',
             'text': 'Increase scouting frequency and check the specific symptoms listed '
                     'for the predicted class before applying any treatment.'},
        ],
        'fil': {
            'title': 'Katamtamang Panganib',
            'eyebrow': 'Antas ng panganib',
            'description': ('Bahagyang paborable ang kondisyon para sa nahulaang peste o '
                            'sakit — sapat para bantayang mabuti, hindi pa emerhensiya.'),
            'blocks': [
                {'label': 'Iminumungkahi',
                 'text': 'Dagdagan ang dalas ng pag-iikot at tingnan muna ang mga '
                         'sintomas ng nahulaang klase bago maglagay ng anumang gamot.'},
            ],
        },
    },
    'risk_high': {
        'title': 'High Risk',
        'eyebrow': 'Risk level',
        'icon': 'bi-exclamation-octagon',
        'description': ('The model estimates that conditions closely resemble those '
                        'recorded during past outbreaks of this class.'),
        'blocks': [
            {'label': 'Suggested response',
             'text': 'Inspect the field promptly, confirm against the listed symptoms, '
                     'and coordinate with the Balanga City Agriculture Office if the '
                     'symptoms are present.'},
            {'label': 'Important',
             'text': 'This is advisory guidance based on climate and historical '
                     'patterns. Field confirmation always takes precedence.'},
        ],
        'fil': {
            'title': 'Mataas na Panganib',
            'eyebrow': 'Antas ng panganib',
            'description': ('Tinataya ng modelo na halos katulad ang kondisyon ngayon ng '
                            'mga naitalang outbreak noon para sa klaseng ito.'),
            'blocks': [
                {'label': 'Iminumungkahi',
                 'text': 'Agad suriin ang bukid, tiyakin sa mga nakalistang sintomas, at '
                         'makipag-ugnayan sa Tanggapan ng Agrikultura ng Balanga kapag '
                         'may sintomas.'},
                {'label': 'Mahalaga',
                 'text': 'Payo lamang ito batay sa klima at nakaraang pattern. Ang '
                         'aktuwal na nakita sa bukid ang mas mananaig.'},
            ],
        },
    },
    'severity': {
        'title': 'Severity',
        'eyebrow': 'Prediction output',
        'icon': 'bi-bar-chart-steps',
        'description': ('How damaging an outbreak would be under the conditions you '
                        'entered, predicted as Low, Moderate or High by a separate '
                        'model from the one that names the pest.'),
        'blocks': [
            {'label': 'Why it is separate',
             'text': 'Which pest is likely and how severe it would be are different '
                     'questions, so the system trains and reports them separately.'},
        ],
        'fil': {
            'title': 'Tindi (Severity)',
            'eyebrow': 'Resulta ng prediksyon',
            'description': ('Gaano kalaki ang posibleng pinsala sa kondisyong inilagay '
                            'mo — Mababa, Katamtaman o Mataas. Hiwalay na modelo ang '
                            'humuhula nito, hindi ang humuhula ng peste.'),
            'blocks': [
                {'label': 'Bakit hiwalay',
                 'text': 'Magkaibang tanong ang "anong peste" at "gaano katindi", kaya '
                         'hiwalay silang sinanay at iniuulat.'},
            ],
        },
    },
    'model_confidence': {
        'title': 'Model Confidence',
        'eyebrow': 'Prediction output',
        'icon': 'bi-speedometer2',
        'description': ('How strongly the model favoured this class over the others it '
                        'can predict.'),
        'blocks': [
            {'label': 'How to read it',
             'text': 'Higher confidence usually means the conditions you entered '
                     'resemble the training data closely. Lower confidence means the '
                     'classes looked similar to the model.'},
            {'label': 'What it is not',
             'text': 'Confidence is NOT the probability that an outbreak will occur. '
                     'It describes the model, not the field.'},
        ],
        'fil': {
            'title': 'Kumpiyansa ng Modelo',
            'eyebrow': 'Resulta ng prediksyon',
            'description': ('Gaano kalakas na pinili ng modelo ang klaseng ito kumpara sa '
                            'ibang puwede nitong hulaan.'),
            'blocks': [
                {'label': 'Paano basahin',
                 'text': 'Mataas na kumpiyansa: kahawig ng training data ang inilagay '
                         'mong kondisyon. Mababa: magkakahawig ang mga klase para sa '
                         'modelo.'},
                {'label': 'Hindi ito',
                 'text': 'HINDI ito ang tsansa na magkaka-outbreak. Tungkol ito sa '
                         'modelo, hindi sa bukid.'},
            ],
        },
    },
    'prediction_method': {
        'title': 'Prediction Method',
        'eyebrow': 'Transparency',
        'icon': 'bi-cpu',
        'description': ('Which engine produced this result — a trained machine-learning '
                        'model, or the documented rule-based fallback used when a crop '
                        'model cannot be loaded.'),
        'blocks': [
            {'label': 'Why it is shown',
             'text': 'So a reader always knows whether the answer came from a model or '
                     'from fallback logic. The algorithm name is read from the deployed '
                     'model itself, not written into the page.'},
        ],
        'fil': {
            'title': 'Paraan ng Prediksyon',
            'eyebrow': 'Transparency',
            'description': ('Alin ang gumawa ng resultang ito — sinanay na machine-'
                            'learning model, o ang nakadokumentong rule-based na panuntunan '
                            'kapag hindi ma-load ang modelo ng pananim.'),
            'blocks': [
                {'label': 'Bakit ipinapakita',
                 'text': 'Para laging alam ng bumabasa kung saan nanggaling ang sagot. '
                         'Ang pangalan ng algorithm ay kinukuha mismo sa naka-deploy na '
                         'modelo, hindi nakasulat sa pahina.'},
            ],
        },
    },
    'growth_stage': {
        'title': 'Growth Stage',
        'eyebrow': 'Model input',
        'icon': 'bi-flower2',
        'description': ('The crop development stage at the time you are predicting for. '
                        'It is one of the inputs the model uses.'),
        'blocks': [
            {'label': 'Why it matters',
             'text': 'The same weather affects a crop differently at different stages — '
                     'stem borer damage shows as dead hearts early and white heads at '
                     'flowering, for example.'},
        ],
        'fil': {
            'title': 'Yugto ng Paglaki',
            'eyebrow': 'Input ng modelo',
            'description': ('Ang yugto ng paglaki ng pananim sa panahong hinuhulaan. '
                            'Isa ito sa mga ginagamit na input ng modelo.'),
            'blocks': [
                {'label': 'Bakit mahalaga',
                 'text': 'Magkaiba ang epekto ng parehong panahon sa bawat yugto — dead '
                         'heart kapag bata pa, white head naman sa pamumulaklak.'},
            ],
        },
    },
    'season': {
        'title': 'Season',
        'eyebrow': 'Derived automatically',
        'icon': 'bi-cloud-sun',
        'description': ('Wet season covers June to November and dry season December to '
                        'May, following the Bataan climate pattern used throughout the '
                        'system.'),
        'blocks': [
            {'label': 'How it is set',
             'text': 'Derived from the month you select — never entered by hand, so the '
                     'displayed season always matches the value the model receives.'},
        ],
        'fil': {
            'title': 'Panahon (Season)',
            'eyebrow': 'Awtomatikong kinukuha',
            'description': ('Tag-ulan mula Hunyo hanggang Nobyembre, tag-init mula '
                            'Disyembre hanggang Mayo, ayon sa pattern ng klima sa Bataan '
                            'na ginagamit sa buong sistema.'),
            'blocks': [
                {'label': 'Paano nakukuha',
                 'text': 'Galing sa buwang pinili mo — hindi ito manwal na inilalagay, '
                         'kaya laging tugma ang ipinapakita sa natatanggap ng modelo.'},
            ],
        },
    },
    'weather_source': {
        'title': 'Weather Source',
        'eyebrow': 'Provenance',
        'icon': 'bi-cloud-arrow-down',
        'description': ('Where the environmental values came from: typed in '
                        'manually, or loaded from the project\'s fixed file of '
                        'validated monthly records. Older predictions may also '
                        'name the online current-weather service, which the form '
                        'no longer offers.'),
        'blocks': [
            {'label': 'Why it is recorded',
             'text': 'The source is stored with the prediction so a past result can be '
                     'interpreted later. It does not change the prediction — the same '
                     'numbers give the same answer whatever their source.'},
        ],
        'fil': {
            'title': 'Pinagkunan ng Panahon',
            'eyebrow': 'Pinagmulan',
            'description': ('Saan nanggaling ang mga halaga ng panahon: manwal na '
                            'inilagay, kinuha sa online na serbisyo, o mula sa '
                            'na-validate na historical dataset ng proyekto.'),
            'blocks': [
                {'label': 'Bakit itinatala',
                 'text': 'Nakatago ito kasama ng prediksyon para maintindihan ito sa '
                         'hinaharap. Hindi nito binabago ang resulta — pareho pa rin ang '
                         'sagot sa parehong numero.'},
            ],
        },
    },
    'training_range': {
        'title': 'Training Range',
        'eyebrow': 'Reliability',
        'icon': 'bi-rulers',
        'description': ('The span of each weather value actually present in the data the '
                        'model learned from.'),
        'blocks': [
            {'label': 'Why you are warned',
             'text': 'A value outside that span is something the model never saw during '
                     'training, so its answer there is an extrapolation. The prediction '
                     'is still produced — it is simply flagged as less reliable.'},
        ],
        'fil': {
            'title': 'Saklaw ng Pagsasanay',
            'eyebrow': 'Pagkamaaasahan',
            'description': ('Ang saklaw ng bawat halaga ng panahon na aktuwal na nasa '
                            'datos na pinag-aralan ng modelo.'),
            'blocks': [
                {'label': 'Bakit may babala',
                 'text': 'Ang halagang labas sa saklaw ay hindi pa nakita ng modelo noong '
                         'sinasanay, kaya hula lamang ito roon. Ginagawa pa rin ang '
                         'prediksyon — minamarkahan lang na mas mababa ang tiwala.'},
            ],
        },
    },
    'outbreak_type': {
        'title': 'Pest or Disease',
        'eyebrow': 'Classification',
        'icon': 'bi-tags',
        'description': ('Whether the predicted class is an insect pest or a plant '
                        'disease, and which kind of disease agent is responsible.'),
        'blocks': [
            {'label': 'Why it is shown',
             'text': 'Insects, fungi, bacteria and viruses need different management, so '
                     'the biological category is labelled alongside the name.'},
        ],
        'fil': {
            'title': 'Peste o Sakit',
            'eyebrow': 'Klasipikasyon',
            'description': ('Kung ang nahulaang klase ay insektong peste o sakit ng '
                            'halaman, at anong uri ng sanhi ang responsable.'),
            'blocks': [
                {'label': 'Bakit ipinapakita',
                 'text': 'Magkaiba ang paraan ng pagharap sa insekto, fungus, bakterya at '
                         'virus, kaya isinasama ang kategorya sa pangalan.'},
            ],
        },
    },

    # ── Data quality (administrative) ───────────────────────────────────────
    'missing_values': {
        'title': 'Missing Values',
        'eyebrow': 'Data quality',
        'icon': 'bi-question-octagon',
        'description': ('Cells with no recorded value. Only blanks in contract-required '
                        'columns block training — a blank in an optional column is '
                        'expected.'),
        'blocks': [{'label': 'Why it matters',
                    'text': 'Rows missing a required value are rejected by the importer, '
                            'so they never reach the model.'}],
    },
    'duplicate_records': {
        'title': 'Duplicate Records',
        'eyebrow': 'Data quality',
        'icon': 'bi-files',
        'description': ('Rows that repeat another row exactly across every column.'),
        'blocks': [{'label': 'Why it matters',
                    'text': 'Duplicates give the same observation extra weight during '
                            'training and can appear on both sides of the train/test '
                            'split, flattering the accuracy figures.'}],
    },
    'validation_status': {
        'title': 'Validation Status',
        'eyebrow': 'Dataset health',
        'icon': 'bi-shield-check',
        'description': ('Whether the dataset currently on disk satisfies the same column '
                        'and value rules the importer enforces.'),
        'blocks': [{'label': 'What is checked',
                    'text': 'Column structure, numeric bounds, severity codes and the '
                            'known pest, growth-stage and crop vocabularies.'}],
    },
    'data_quality': {
        'title': 'Data Quality',
        'eyebrow': 'Dataset health',
        'icon': 'bi-patch-check',
        'description': ('Four measured scores: completeness, validity, consistency and '
                        'uniqueness.'),
        'blocks': [{'label': 'How they are produced',
                    'text': 'Computed live from the file using the same rules as dataset '
                            'validation — never estimated or entered by hand.'}],
    },
    'completeness': {
        'title': 'Completeness',
        'eyebrow': 'Quality score',
        'icon': 'bi-check2-square',
        'description': ('The share of required cells that actually hold a value.'),
        'blocks': [{'label': 'Scope',
                    'text': 'Contract-required columns only; optional columns cannot '
                            'lower the score.'}],
    },
    'validity': {
        'title': 'Validity',
        'eyebrow': 'Quality score',
        'icon': 'bi-clipboard-check',
        'description': ('The share of rows passing the numeric bounds and vocabulary '
                        'rules the import validator applies.'),
    },
    'consistency': {
        'title': 'Consistency',
        'eyebrow': 'Quality score',
        'icon': 'bi-diagram-2',
        'description': ('How well categorical and date cells match the canonical '
                        'vocabularies — known pest names, growth stages, months 1–12 and '
                        'plausible years.'),
    },
    'uniqueness': {
        'title': 'Uniqueness',
        'eyebrow': 'Quality score',
        'icon': 'bi-fingerprint',
        'description': ('The share of rows that are not exact duplicates of another row.'),
    },
    'pipeline_stage': {
        'title': 'Processing Pipeline',
        'eyebrow': 'Dataset workflow',
        'icon': 'bi-list-check',
        'description': ('The stages every import runs automatically: validation, '
                        'cleaning, feature engineering, then a readiness status.'),
        'blocks': [{'label': 'Where it comes from',
                    'text': 'Read back from the summary the import itself stored — the '
                            'stages are reported, never re-simulated.'}],
    },
    'feature_engineering': {
        'title': 'Feature Engineering',
        'eyebrow': 'Data preparation',
        'icon': 'bi-magic',
        'description': ('Deriving new columns from the raw ones — temperature range, '
                        'humidity risk band, season and growth-stage encoding.'),
        'blocks': [{'label': 'Why it is re-run',
                    'text': 'Re-deriving on every import keeps the stored file consistent '
                            'with exactly how the model is trained.'}],
    },
    'coverage': {
        'title': 'Coverage',
        'eyebrow': 'Dataset scope',
        'icon': 'bi-map',
        'description': ('Which years, months, pest classes and growth stages actually '
                        'appear in the dataset.'),
        'blocks': [{'label': 'How to use it',
                    'text': 'Gaps here explain gaps in what the model can recognise: a '
                            'class absent from the data cannot be predicted.'}],
    },

    # ── EDA / statistics (administrative) ───────────────────────────────────
    'correlation': {
        'title': 'Correlation',
        'eyebrow': 'Statistics',
        'icon': 'bi-grid-3x3',
        'description': ('How strongly two numeric columns move together, from −1 '
                        '(opposite) through 0 (unrelated) to +1 (in step).'),
        'blocks': [{'label': 'Important',
                    'text': 'Correlation is association only. It never establishes that '
                            'one variable causes the other.'}],
    },
    'distribution': {
        'title': 'Distribution',
        'eyebrow': 'Statistics',
        'icon': 'bi-bar-chart',
        'description': ('How often each value or range of values occurs in a column.'),
        'blocks': [{'label': 'What to look for',
                    'text': 'Long tails, gaps and unexpected peaks often reveal data '
                            'collection issues before any model is trained.'}],
    },
    'outliers': {
        'title': 'Outliers',
        'eyebrow': 'Statistics',
        'icon': 'bi-exclamation-diamond',
        'description': ('Values far outside the typical range of a column, flagged here '
                        'by the interquartile-range rule.'),
        'blocks': [{'label': 'Important',
                    'text': 'An outlier is not automatically an error — a genuine typhoon '
                            'month is extreme and real. They are reported, never removed '
                            'automatically.'}],
    },
    'class_balance': {
        'title': 'Class Distribution',
        'eyebrow': 'Statistics',
        'icon': 'bi-pie-chart',
        'description': ('How many records belong to each pest, disease or severity class.'),
        'blocks': [{'label': 'Why it matters',
                    'text': 'A class with far fewer records is harder to learn, and its '
                            'per-class metrics rest on fewer test cases.'}],
    },
    'descriptive_statistics': {
        'title': 'Descriptive Statistics',
        'eyebrow': 'Statistics',
        'icon': 'bi-table',
        'description': ('Per-column summary values: count, mean, median, mode, minimum, '
                        'maximum, standard deviation, variance and quartiles.'),
    },
    'data_leakage': {
        'title': 'Data Leakage',
        'eyebrow': 'Methodology',
        'icon': 'bi-shield-exclamation',
        'description': ('When a feature carries information about the answer that would '
                        'not be available at prediction time.'),
        'blocks': [{'label': 'Why it is screened',
                    'text': 'Leakage produces impressive test scores that collapse in '
                            'real use, so suspiciously strong feature–target correlations '
                            'are flagged for review.'}],
    },

    # ── History / versioning (administrative) ───────────────────────────────
    'prediction_status': {
        'title': 'Prediction Status',
        'eyebrow': 'History',
        'icon': 'bi-clock-history',
        'description': ('Whether this stored prediction is the current record or has been '
                        'superseded.'),
    },
    'model_version': {
        'title': 'Model Version',
        'eyebrow': 'History',
        'icon': 'bi-layers',
        'description': ('The archived training run that produced the deployed model, '
                        'recorded automatically after every successful retrain.'),
        'blocks': [{'label': 'Why it is kept',
                    'text': 'It lets a past prediction be traced to the exact model that '
                            'produced it.'}],
    },
    'current_version': {
        'title': 'Current Version',
        'eyebrow': 'History',
        'icon': 'bi-check-circle',
        'description': ('The model version in use right now. A stored prediction made '
                        'under an older version is still valid history — it simply was '
                        'not produced by today\'s model.'),
    },
    'prediction_id': {
        'title': 'Prediction ID',
        'eyebrow': 'History',
        'icon': 'bi-hash',
        'description': ('The database identifier of a saved prediction, used to open its '
                        'full record and its explanation.'),
    },
}

# Keys whose EN text is owned by app.model_analysis._s16_help(). Mapped term → key.
_ML_GLOSSARY_KEYS = {
    'Accuracy': 'accuracy',
    'Precision': 'precision',
    'Recall': 'recall',
    'F1 score': 'f1_score',
    'Cross-validation': 'cross_validation',
    'Confusion matrix': 'confusion_matrix',
    'Decision Tree': 'decision_tree',
    'Random Forest': 'random_forest',
    'Feature importance': 'feature_importance',
    'Overfitting': 'overfitting',
    'Underfitting': 'underfitting',
    'Calibration': 'calibration',
}

# Decision Tree and Random Forest also appear on the farmer-facing Predict page, so
# they alone among the glossary terms carry a Filipino block. The ENGLISH wording
# still comes from _s16_help() — this only adds a translation.
_ML_FIL = {
    'decision_tree': {
        'title': 'Decision Tree',
        'description': ('Isang flowchart ng magkakasunod na oo/hindi na tanong tungkol sa '
                        'panahon at yugto ng pananim. Madaling sundan ang naging daan '
                        'patungo sa sagot.'),
    },
    'random_forest': {
        'title': 'Random Forest',
        'description': ('Maraming decision tree na sinanay sa magkakaibang bahagi ng '
                        'datos at pinagsama-sama ang sagot. Mas matatag ito, ngunit mas '
                        'mahirap sundan nang tuwiran.'),
    },
}


def help_key(name):
    """Slugify a display name into a registry key ("Stem Borer" -> "stem_borer")."""
    if not name:
        return ''
    out = []
    for ch in str(name).strip().lower():
        if ch.isalnum():
            out.append(ch)
        elif out and out[-1] != '_':
            out.append('_')
    return ''.join(out).strip('_')


def _pest_topics():
    """Compose the pest/disease topics from the taxonomy + the authored text."""
    try:
        import pest_taxonomy                    # src/ is on sys.path via app.routes
        taxonomy = pest_taxonomy.TAXONOMY
    except Exception:                           # noqa: BLE001
        taxonomy = {}

    # Which crop each class belongs to, for the eyebrow line ("Rice Insect Pest").
    crop_of = {}
    try:
        for crop, groups in pest_taxonomy.CROP_OUTBREAKS.items():
            for names in groups.values():
                for n in names:
                    crop_of[n] = crop
    except Exception:                           # noqa: BLE001
        pass

    topics = {}
    for name, content in _PEST_CONTENT.items():
        tax = taxonomy.get(name, {})
        detail = tax.get('detail') or 'Pest / Disease'
        crop = crop_of.get(name)
        topic = {
            'key': help_key(name),
            'title': name,
            'eyebrow': f'{crop} {detail}' if crop else detail,
            'subtitle': tax.get('agent') or '',
            'icon': tax.get('icon') or 'bi-bug',
            'description': content['description'],
            'blocks': [
                {'label': 'Common symptoms', 'items': content['symptoms']},
                {'label': 'Why it matters', 'text': content['why']},
            ],
            'note': _PEST_NOTE,
        }
        fil = content.get('fil')
        if fil:
            topic['fil'] = {
                'title': name,
                'eyebrow': f'{crop} {detail}' if crop else detail,
                'subtitle': tax.get('agent') or '',
                'description': fil['description'],
                'blocks': [
                    {'label': 'Karaniwang sintomas', 'items': fil['symptoms']},
                    {'label': 'Bakit mahalaga', 'text': fil['why']},
                ],
                'note': _PEST_NOTE_FIL,
            }
        topics[topic['key']] = topic
    return topics


def _ml_topics():
    """Machine-learning glossary, worded by app.model_analysis._s16_help()."""
    try:
        from app.model_analysis import _s16_help
        terms = _s16_help().get('terms', [])
    except Exception:                           # noqa: BLE001
        return {}

    topics = {}
    for term, text in terms:
        key = _ML_GLOSSARY_KEYS.get(term)
        if not key:
            continue
        topic = {
            'key': key,
            'title': term,
            'eyebrow': 'Machine learning',
            'icon': 'bi-cpu',
            'description': text,
        }
        if key in _ML_FIL:
            topic['fil'] = dict(_ML_FIL[key], eyebrow='Machine learning')
        topics[key] = topic
    return topics


def _build():
    topics = {}
    topics.update(_ml_topics())          # glossary first…
    topics.update(_pest_topics())
    for key, topic in _AUTHORED.items():  # …authored entries win on any clash
        topics[key] = dict(topic, key=key)
    return topics


def get_registry():
    """The full help registry: ``{'version': <hash>, 'topics': {key: topic}}``.

    Built once per process. ``version`` changes whenever the content changes, so a
    cached client copy invalidates itself after a deploy.
    """
    global _cache
    with _lock:
        if _cache is None:
            topics = _build()
            blob = json.dumps(topics, sort_keys=True, ensure_ascii=False)
            _cache = {
                'version': hashlib.sha256(blob.encode('utf-8')).hexdigest()[:12],
                'topics': topics,
            }
        return _cache
