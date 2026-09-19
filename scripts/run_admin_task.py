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
  eda            -> eda.main()                     (read-only report/plots)
  train_rice     -> train_model.run_training() + evaluate_model.run_evaluation()
  train_mango    -> train_crop_rf.run('mango')
  train_eggplant -> train_crop_rf.run('eggplant')
  evaluate       -> evaluate_model.run_evaluation()
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'src'))

TASKS = ('eda', 'train_rice', 'train_mango', 'train_eggplant', 'evaluate')


def _refresh_training_ranges():
    """Rewrite models/training_ranges.json after a successful training run.

    src/ood_check.py reads this file to decide whether a submitted condition
    lies outside what the DEPLOYED model was trained on. Nothing regenerated it:
    it was absent from mlops.TASKS, from TASK_OUTPUTS and from both pipeline
    runners, so it was only ever rewritten by hand from the command line. An
    in-app retrain therefore left the envelope describing whatever dataset
    happened to be current the last time somebody remembered — and a stale, WIDER
    envelope produces FEWER out-of-distribution warnings than the new model
    warrants, which is the wrong direction for a reliability signal to fail in.

    Called LAST in each training task, so a training or evaluation failure aborts
    before the envelope is touched: the file then still describes the model that
    is still deployed. A failure after this point is covered by the pre-run
    backup, which now lists this file for both tracks (mlops.TASK_OUTPUTS).

    The file covers all three crops in one document and run() rewrites it whole,
    reading each crop table from disk. A Rice-only retrain therefore recomputes
    the Mango and Eggplant blocks from their UNCHANGED CSVs, which is a no-op for
    those blocks — it is not a track-scoped artifact and must not be treated as
    one (see app/model_removal.py on why it is excluded from removal).
    """
    import build_training_ranges
    print('[AdminTask] Refreshing OOD training ranges '
          '(models/training_ranges.json)')
    build_training_ranges.run()


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in TASKS:
        print(f'Usage: python scripts/run_admin_task.py <{"|".join(TASKS)}>')
        sys.exit(2)
    task = sys.argv[1]
    print(f'[AdminTask] Starting task: {task}')

    if task == 'eda':
        import eda
        eda.main()
    elif task == 'train_rice':
        from train_model import run_training
        from evaluate_model import run_evaluation
        run_training()
        run_evaluation()
        _refresh_training_ranges()
    elif task in ('train_mango', 'train_eggplant'):
        # One crop per run. Mango and Eggplant are independent tracks; run()
        # still accepts None (train both) for run_rf_pipeline.py's sake, but no
        # in-app path uses it.
        from train_crop_rf import run
        run(task.split('_', 1)[1])
        _refresh_training_ranges()
    elif task == 'evaluate':
        from evaluate_model import run_evaluation
        run_evaluation()

    print(f'[AdminTask] Task "{task}" completed successfully.')


if __name__ == '__main__':
    main()
