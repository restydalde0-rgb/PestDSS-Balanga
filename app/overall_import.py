"""One workbook, three independent crop pipelines and durable run history."""
import io
import json
import os
import threading
import time
import uuid
import zipfile
from datetime import datetime, timezone

import pandas as pd
from werkzeug.datastructures import FileStorage

from app import datasets as ds, dataset_validation as dv, pipeline_lock

CROPS = ('rice', 'mango', 'eggplant')
ROOT = os.path.join(ds.BASE_DIR, 'backups', 'overall_imports')
DERIVED = {'temp_range', 'humidity_risk', 'season', 'growth_stage_enc', 'pest_label'}


def _save(path, value):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.' + uuid.uuid4().hex + '.tmp'
    try:
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(value, f, default=str, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def read(run_id):
    if len(run_id) != 32 or any(c not in '0123456789abcdef' for c in run_id):
        return None
    try:
        with open(os.path.join(ROOT, run_id, 'status.json'), encoding='utf-8') as f:
            result = json.load(f)
    except (OSError, ValueError):
        return None
    if result['status'] == 'running':
        holder = pipeline_lock.status()
        if not holder or holder.get('token') != result.get('lock_token'):
            result['status'] = 'interrupted'
            result['message'] = 'Processing was interrupted. Review each crop and its saved snapshots before importing again.'
    result.pop('lock_token', None)
    return result


def parse(upload):
    """Validate every sheet and derive features before any active data changes."""
    data = upload.read(16 * 1024 * 1024 + 1)
    if len(data) > 16 * 1024 * 1024:
        raise ds.DatasetError('The workbook exceeds the 16 MiB upload limit.')
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if sum(i.file_size for i in archive.infolist()) > 64 * 1024 * 1024:
                raise ds.DatasetError('The expanded workbook is too large (64 MiB maximum).')
        sheets = pd.read_excel(io.BytesIO(data), sheet_name=None, dtype=str,
                               keep_default_na=False, engine='openpyxl')
    except ds.DatasetError:
        raise
    except Exception as exc:
        raise ds.DatasetError('Choose a readable .xlsx workbook.') from exc
    normalized = {}
    for name, frame in sheets.items():
        key = name.strip().lower()
        if key in normalized or key not in (*CROPS, 'weather'):
            raise ds.DatasetError('Use exactly Rice, Mango and Eggplant sheets, with an optional Weather sheet.')
        normalized[key] = frame
    if any(key not in normalized for key in CROPS):
        raise ds.DatasetError('The workbook must include Rice, Mango and Eggplant sheets.')
    staged = {}
    for key, frame in normalized.items():
        expected = ds.DATASETS[key]['expected_columns']
        optional = DERIVED if key in CROPS else set()
        missing = [c for c in expected if c not in frame and c not in optional]
        extra = [c for c in frame if c not in expected]
        if missing or extra:
            raise ds.DatasetError(f'{key.title()}: missing columns {missing}; unexpected columns {extra}. Download the workbook template.')
        for col in optional.intersection(expected):
            if col not in frame:
                frame[col] = ''
        frame = frame[expected]
        clean, rejected, summary = dv.clean_and_validate(key, frame)
        if not len(clean):
            raise ds.DatasetError(f'{key.title()}: no valid rows remain. No datasets were replaced.')
        # Exercise the exact feature transform before accepting the package.
        dv.prepare(key, clean, source_name=upload.filename)
        staged[key] = frame.to_csv(index=False).encode('utf-8')
    return staged


def template():
    output = io.BytesIO()
    with pd.ExcelWriter(output, engine='openpyxl') as writer:
        for key in CROPS:
            columns = [c for c in ds.DATASETS[key]['expected_columns'] if c not in DERIVED]
            pd.DataFrame(columns=columns).to_excel(writer, sheet_name=key.title(), index=False)
    output.seek(0)
    return output


def start(upload, username, application):
    token = pipeline_lock.acquire('import', crop='all', owner=username)
    handed = False
    try:
        staged = parse(upload)
        run_id = uuid.uuid4().hex
        folder = os.path.join(ROOT, run_id)
        state = {'id': run_id, 'status': 'running', 'lock_token': token,
                 'started_at': datetime.now(timezone.utc).isoformat(),
                 'started_by': username, 'message': 'Workbook validated; preparing all crops.',
                 'crops': {key: {'stage': 'pending'} for key in staged}}
        _save(os.path.join(folder, 'status.json'), state)
        thread = threading.Thread(target=_run,
                                  args=(staged, username, application, token, folder, state),
                                  daemon=True)
        thread.start()
        handed = True
        return run_id
    finally:
        if not handed:
            pipeline_lock.release(token)


def _run(staged, username, application, token, folder, state):
    from app import mlops, forecast_ops, eda_analysis
    stop = threading.Event()

    def beat():
        while not stop.wait(5):
            pipeline_lock.heartbeat(token)

    def save():
        _save(os.path.join(folder, 'status.json'), state)

    heartbeat = threading.Thread(target=beat, daemon=True)
    try:
        heartbeat.start()
        with application.app_context():
            for key in staged:
                entry = state['crops'][key]
                try:
                    entry['stage'] = 'preparing dataset'
                    save()
                    upload = FileStorage(stream=io.BytesIO(staged[key]), filename=f'{key}.csv')
                    summary = ds.prepare_import(key, upload, lock_token=token)
                    entry['dataset'] = summary
                    if not summary.get('committed'):
                        raise ds.DatasetError(summary.get('error', 'Dataset import failed.'))
                    entry['stage'] = 'EDA'
                    save()
                    try:
                        snapshot = eda_analysis.get_eda(key)
                        _save(os.path.join(folder, key + '_eda.json'), snapshot)
                        entry['eda'] = 'saved'
                    except Exception as exc:
                        entry['eda'] = 'failed: ' + str(exc)
                    if key in CROPS:
                        entry['stage'] = 'model and forecast training'
                        save()
                        ok, message = mlops.start_task('train_' + key, username,
                            candidate=True, lock_token=token, batch=True)
                        entry['classifier'] = mlops.get_status().get('last_result') if ok else {'status': 'Failed', 'detail': message}
                        # An existing forecast wait can time out before its
                        # subprocess exits. Never proceed or release its lock
                        # while that subprocess still owns the data.
                        waiting = forecast_ops.get_status().get('running')
                        while forecast_ops.get_status().get('running'):
                            time.sleep(0.5)
                        entry['forecast'] = (entry.get('classifier') or {}).get('forecast') or {'status': 'Not produced', 'detail': message}
                        if waiting:
                            finished = forecast_ops.get_status().get('last_result') or {}
                            if finished.get('track') == 'forecast_' + key:
                                entry['forecast'] = finished
                    entry['stage'] = 'finished'
                except Exception as exc:
                    entry['stage'] = 'failed'
                    entry['error'] = str(exc)
                save()
            issues = any(e['stage'] == 'failed' or e.get('eda', '').startswith('failed') or
                         any((e.get(system) or {}).get('status') != 'Success'
                             for system in ('classifier', 'forecast'))
                         for key, e in state['crops'].items() if key in CROPS)
            issues = issues or any(e['stage'] == 'failed' for e in state['crops'].values())
            state['status'] = 'completed_with_issues' if issues else 'completed'
            state['message'] = 'Processing finished. Review each crop outcome below. Prior dataset snapshots remain available under Restore.'
            save()
    except Exception as exc:
        state['status'] = 'failed'
        state['message'] = str(exc)
        save()
    finally:
        stop.set()
        pipeline_lock.release(token)
