"""
run_pipeline.py
---------------
CRISP-DM Orchestrator — runs all four pipeline phases in sequence.

This file contains NO data processing logic of its own.
Each phase reads its inputs from disk and writes its outputs to disk.
Phases are completely independent modules.

Phase sequence:
  1. data_preprocessing  → data/processed/merged_data.csv
  2. feature_engineering → data/processed/features.csv  +  models/*.pkl
  3. train_model         → models/pest_model.pkl  +  models/severity_model.pkl
                           models/test_split.pkl
  4. evaluate_model      → models/evaluation_results.json

Usage:
  python run_pipeline.py
"""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'src'))

from data_preprocessing  import run_preprocessing
from feature_engineering import run_feature_engineering
from train_model         import run_training
from evaluate_model      import run_evaluation


def main():
    print("\n" + "=" * 60)
    print("  PEST DSS - ML Pipeline  |  Balanga City, Bataan")
    print("  CRISP-DM Methodology")
    print("=" * 60)

    print("\n[Phase 1] Data Preprocessing")
    merged = run_preprocessing()

    print("\n[Phase 2] Feature Engineering")
    run_feature_engineering(merged)

    print("\n[Phase 3] Model Training")
    run_training()

    print("\n[Phase 4] Model Evaluation")
    results = run_evaluation()

    print("\n" + "=" * 60)
    print("  Pipeline complete!")
    print(f"  Pest Model Accuracy    : {results['pest_model']['accuracy']*100:.1f}%")
    print(f"  Severity Model Accuracy: {results['severity_model']['accuracy']*100:.1f}%")
    print("=" * 60)
    print("\n  Start the web app:  python wsgi.py")
    print("  Open in browser  :  http://localhost:5000\n")


if __name__ == '__main__':
    main()
