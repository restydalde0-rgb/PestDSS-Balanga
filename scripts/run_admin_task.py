"""
run_admin_task.py
-----------------
CLI dispatcher used by the ML Management admin page.

Contains ZERO data-processing or training logic of its own — it simply calls
the same run_*() entry points that run_pipeline.py already uses, one task at
a time, so the web app can execute them in a background subprocess.

Usage:
  python scripts/run_admin_task.py <task>

Tasks:
  eda          -> eda.main()                       (read-only report/plots)
  preprocess   -> data_preprocessing.run_preprocessing()
  features     -> feature_engineering.run_feature_engineering(merged)
  train_rice   -> train_model.run_training() + evaluate_model.run_evaluation()
  train_crops  -> train_crop_rf.run()              (Mango + Eggplant together)
  evaluate     -> evaluate_model.run_evaluation()
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src'))

TASKS = ('eda', 'preprocess', 'features', 'train_rice', 'train_crops',
         'evaluate')


def _load_merged():
    """Feature engineering consumes the merged frame from preprocessing.
    Reuse merged_data.csv when it exists; otherwise run preprocessing first
    (exactly what run_pipeline.py would do)."""
    import pandas as pd
    merged_path = os.path.join(ROOT, 'data', 'processed', 'merged_data.csv')
    if os.path.exists(merged_path):
        print(f'[AdminTask] Using existing {merged_path}')
        return pd.read_csv(merged_path)
    print('[AdminTask] merged_data.csv not found - running preprocessing first')
    from data_preprocessing import run_preprocessing
    return run_preprocessing()


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in TASKS:
        print(f'Usage: python scripts/run_admin_task.py <{"|".join(TASKS)}>')
        sys.exit(2)
    task = sys.argv[1]
    print(f'[AdminTask] Starting task: {task}')

    if task == 'eda':
        import eda
        eda.main()
    elif task == 'preprocess':
        from data_preprocessing import run_preprocessing
        run_preprocessing()
    elif task == 'features':
        from feature_engineering import run_feature_engineering
        run_feature_engineering(_load_merged())
    elif task == 'train_rice':
        from train_model import run_training
        from evaluate_model import run_evaluation
        run_training()
        run_evaluation()
    elif task == 'train_crops':
        from train_crop_rf import run
        run()
    elif task == 'evaluate':
        from evaluate_model import run_evaluation
        run_evaluation()

    print(f'[AdminTask] Task "{task}" completed successfully.')


if __name__ == '__main__':
    main()
