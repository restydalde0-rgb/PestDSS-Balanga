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


def _refresh_training_ranges(crop):
    """Rewrite the OOD training-envelope document after a successful run.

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

    The file covers all three crops in one document — it is not a track-scoped
    artifact and must not be treated as one (see app/model_removal.py on why it
    is excluded from removal). What varies is WHERE this run may write it:

      * A CANDIDATE run has PESTDSS_MODELS_OUT pointing at its own version
        directory. It writes a PARTIAL document holding only the crop it just
        trained, which approval later merges into the deployed file. Restating
        the other two crops here would stage their envelopes for approval as
        well, and nobody reviewed those.

      * A hand-run from the command line has no redirect and writes models/
        directly. There it must rebuild the WHOLE document, exactly as before,
        because a partial one would erase the other crops. build_training_ranges
        .run() refuses that combination outright, so this choice is a
        convenience, not the safeguard.
    """
    import build_training_ranges
    from src import paths as _paths
    staged = os.path.abspath(_paths.models_out()) != os.path.abspath(
        _paths.MODELS_DIR)
    out = os.path.join(_paths.models_out(), 'training_ranges.json')
    print('[AdminTask] Refreshing OOD training ranges (%s%s)'
          % (out, ', %s only' % crop if staged else ''))
    build_training_ranges.run(crop if staged else None)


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
        _refresh_training_ranges('rice')
    elif task in ('train_mango', 'train_eggplant'):
        # One crop per run. Mango and Eggplant are independent tracks; run()
        # still accepts None (train both) for run_rf_pipeline.py's sake, but no
        # in-app path uses it.
        from train_crop_rf import run
        crop = task.split('_', 1)[1]
        run(crop)
        _refresh_training_ranges(crop)
    elif task == 'evaluate':
        from evaluate_model import run_evaluation
        run_evaluation()

    print(f'[AdminTask] Task "{task}" completed successfully.')


if __name__ == '__main__':
    main()
