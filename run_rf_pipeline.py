"""
run_rf_pipeline.py
------------------
Orchestrator for the Random Forest FUTURE-PROOFING track.

Runs ALONGSIDE the Decision Tree production pipeline (run_pipeline.py) and never
replaces it. No production model is promoted by this script.

Steps
  1. Rice  : train_random_forest  -> models/pest_model_rf.pkl, severity_model_rf.pkl
  2. Rice  : compare_models       -> models/model_comparison.json   (DT vs RF)
  3. Crops : build_crop_datasets  -> data/processed/{mango,eggplant}_training.csv
  4. Crops : train_crop_rf        -> mango_*_rf.pkl, eggplant_severity_rf.pkl + report

Prerequisite
  run_pipeline.py must have produced data/processed/features.csv (Decision Tree
  pipeline) AND src/build_weather_dataset.py must have produced the real weather
  file. Both are part of the normal CRISP-DM run.

Usage
  python run_pipeline.py        # Decision Tree (production) -run this first
  python run_rf_pipeline.py     # Random Forest track (this file)
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from train_random_forest import run_training as train_rice_rf
from train_dt_balanced   import run_training as train_dt_balanced
from compare_models      import run_comparison
from build_crop_datasets import run_build as build_crop_data
from train_crop_rf       import run as train_crop_models


def main():
    print("\n" + "=" * 60)
    print("  PEST DSS - Random Forest Track  |  Balanga City, Bataan")
    print("  (alongside the Decision Tree production pipeline)")
    print("=" * 60)

    print("\n[Phase 1] Rice -train Random Forest (alongside Decision Tree)")
    train_rice_rf()

    print("\n[Phase 1b] Rice -train balanced Decision Tree (fairness candidate)")
    train_dt_balanced()

    print("\n[Phase 2] Rice -3-way comparison (DT prod / DT balanced / RF balanced)")
    run_comparison()

    print("\n[Phase 3] Crops -build transparent Mango/Eggplant datasets")
    build_crop_data()

    print("\n[Phase 4] Crops -train Mango/Eggplant Random Forests")
    train_crop_models()

    print("\n" + "=" * 60)
    print("  Random Forest track complete.")
    print("  Decision Tree remains the Rice PRODUCTION model (not auto-promoted).")
    print("  Mango/Eggplant Random Forests are PRODUCTION (predict_crops.py) with "
          "rule_based.py as the automatic fallback.")
    print("  Review models/model_comparison.json and models/crop_models_report.json.")
    print("=" * 60 + "\n")


if __name__ == '__main__':
    main()
