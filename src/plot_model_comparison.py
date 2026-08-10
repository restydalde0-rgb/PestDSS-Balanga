"""
plot_model_comparison.py
------------------------
Generate THESIS-QUALITY figures for the 3-way comparison of
  1. Decision Tree (production)
  2. Decision Tree (class_weight='balanced')
  3. Random Forest (class_weight='balanced')
for Rice, from models/model_comparison.json.

Read-only with respect to the models: it consumes the comparison JSON and writes
PNGs to comparison_output/. It trains nothing and changes no model.

Figures produced (300 dpi, manuscript/slide ready)
  fig1_pest_metrics.png            grouped bars: Acc/Prec/Rec/F1 (pest)
  fig2_severity_metrics.png        grouped bars: Acc/Prec/Rec/F1 (severity)
  fig3_cv_comparison.png           5-fold CV mean +/- std (pest & severity)
  fig4_pest_feature_importance.png feature importance (pest)
  fig5_severity_feature_importance.png feature importance (severity)
  fig6_pest_confusion_matrices.png confusion matrices (pest, 3 panels)
  fig7_severity_confusion_matrices.png confusion matrices (severity, 3 panels)

Usage
  python src/plot_model_comparison.py
"""

import os
import sys
import json

import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

_SRC_DIR     = os.path.dirname(os.path.abspath(__file__))
BASE_DIR     = os.path.dirname(_SRC_DIR)
COMPARE_JSON = os.path.join(BASE_DIR, 'models', 'model_comparison.json')
OUT_DIR      = os.path.join(BASE_DIR, 'comparison_output')

# Three models, fixed display order + colours.
KEYS   = ['decision_tree', 'decision_tree_balanced', 'random_forest']
LABELS = ['Decision Tree (production)', 'Decision Tree (balanced)', 'Random Forest (balanced)']
COLORS = ['#0d6efd', '#fd7e14', '#198754']   # blue / orange / green
DPI = 300

plt.rcParams.update({
    'font.size': 12, 'axes.titlesize': 14, 'axes.titleweight': 'bold',
    'axes.labelsize': 12, 'figure.autolayout': True,
})


def _save(fig, name):
    path = os.path.join(OUT_DIR, name)
    fig.savefig(path, dpi=DPI, bbox_inches='tight')
    plt.close(fig)
    print(f"  [fig] {name}")


def metrics_chart(block, title, fname):
    metrics = ['accuracy', 'precision', 'recall', 'f1_score']
    labels  = ['Accuracy', 'Precision', 'Recall', 'F1-score']
    x = np.arange(len(metrics)); w = 0.26
    fig, ax = plt.subplots(figsize=(11, 5.8))
    for i, key in enumerate(KEYS):
        vals = [block[key][m] for m in metrics]
        bars = ax.bar(x + (i - 1) * w, vals, w, label=LABELS[i], color=COLORS[i])
        for b, v in zip(bars, vals):
            ax.text(b.get_x() + b.get_width() / 2, v + 0.008, f'{v:.3f}',
                    ha='center', va='bottom', fontsize=8)
    ax.set_xticks(x); ax.set_xticklabels(labels)
    ax.set_ylim(0, 1.0); ax.set_ylabel('Score (held-out test set)')
    ax.set_title(title)
    ax.legend(loc='upper right', frameon=True, fontsize=9)
    ax.grid(axis='y', alpha=.3)
    _save(fig, fname)


def cv_chart(data, fname):
    groups = ['Pest model', 'Severity model']
    blocks = [data['pest_model'], data['severity_model']]
    x = np.arange(len(groups)); w = 0.26
    fig, ax = plt.subplots(figsize=(10, 5.8))
    for i, key in enumerate(KEYS):
        means = [b[key]['cross_validation']['mean_accuracy'] for b in blocks]
        stds  = [b[key]['cross_validation']['std'] for b in blocks]
        bars = ax.bar(x + (i - 1) * w, means, w, yerr=stds, capsize=5,
                      label=LABELS[i], color=COLORS[i])
        for b, m in zip(bars, means):
            ax.text(b.get_x() + b.get_width() / 2, m + 0.015, f'{m:.3f}',
                    ha='center', va='bottom', fontsize=8)
    ax.set_xticks(x); ax.set_xticklabels(groups)
    ax.set_ylim(0, 0.78); ax.set_ylabel('5-fold CV mean accuracy (+/- std)')
    ax.set_title('5-Fold Cross-Validation: 3-Way Comparison')
    ax.legend(loc='upper left', frameon=True, fontsize=9)
    ax.grid(axis='y', alpha=.3)
    _save(fig, fname)


def importance_chart(block, title, fname):
    imp = {key: {d['feature']: d['importance'] for d in block[key]['feature_importance']}
           for key in KEYS}
    feats = sorted(imp['decision_tree'], key=lambda f: imp['decision_tree'][f], reverse=True)
    y = np.arange(len(feats)); h = 0.26
    fig, ax = plt.subplots(figsize=(10, 6.5))
    for i, key in enumerate(KEYS):
        vals = [imp[key].get(f, 0) for f in feats]
        ax.barh(y + (i - 1) * h, vals, h, label=LABELS[i], color=COLORS[i])
    ax.set_yticks(y); ax.set_yticklabels(feats)
    ax.invert_yaxis()
    ax.set_xlabel('Feature importance')
    ax.set_title(title)
    ax.legend(loc='lower right', frameon=True, fontsize=9)
    ax.grid(axis='x', alpha=.3)
    _save(fig, fname)


def confusion_chart(block, classes, title, fname):
    fig, axes = plt.subplots(1, 3, figsize=(5.6 * 3, 5.2))
    for ax, key, lab in zip(axes, KEYS, LABELS):
        cm = np.array(block[key]['confusion_matrix'])
        im = ax.imshow(cm, cmap='Blues')
        ax.set_title(lab, fontsize=11)
        ax.set_xticks(range(len(classes))); ax.set_yticks(range(len(classes)))
        ax.set_xticklabels(classes, rotation=45, ha='right', fontsize=8)
        ax.set_yticklabels(classes, fontsize=8)
        ax.set_xlabel('Predicted'); ax.set_ylabel('Actual')
        thresh = cm.max() / 2 if cm.max() else 0.5
        for r in range(cm.shape[0]):
            for c in range(cm.shape[1]):
                ax.text(c, r, int(cm[r, c]), ha='center', va='center',
                        color='white' if cm[r, c] > thresh else 'black', fontsize=9)
    fig.suptitle(title, fontsize=14, fontweight='bold', y=1.03)
    _save(fig, fname)


def main():
    if not os.path.exists(COMPARE_JSON):
        sys.exit(f"{COMPARE_JSON} not found. Run src/compare_models.py first.")
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(COMPARE_JSON) as f:
        data = json.load(f)

    print("Generating thesis-quality 3-way comparison figures ...")
    metrics_chart(data['pest_model'],
                  'Pest Classification - Held-out Test Metrics (3-way)', 'fig1_pest_metrics.png')
    metrics_chart(data['severity_model'],
                  'Severity Classification - Held-out Test Metrics (3-way)', 'fig2_severity_metrics.png')
    cv_chart(data, 'fig3_cv_comparison.png')
    importance_chart(data['pest_model'],
                     'Feature Importance - Pest Model (3-way)', 'fig4_pest_feature_importance.png')
    importance_chart(data['severity_model'],
                     'Feature Importance - Severity Model (3-way)', 'fig5_severity_feature_importance.png')
    confusion_chart(data['pest_model'], data['pest_classes'],
                    'Confusion Matrices - Pest Model', 'fig6_pest_confusion_matrices.png')
    confusion_chart(data['severity_model'], data['severity_classes'],
                    'Confusion Matrices - Severity Model', 'fig7_severity_confusion_matrices.png')
    print("\nDone. 7 figures written to comparison_output/")


if __name__ == '__main__':
    main()
