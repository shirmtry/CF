"""Authenticated Kaggle access with a minimal, redacted console interface."""
import contextlib
from importlib.metadata import version
import io
import json
import logging
import math
import os
from pathlib import Path
import random
import stat
import sys
import time

from store_assistant.resilience import parse_retry_after

CONSOLE = sys.stdout
CREDENTIAL = Path(r'C:\.kaggle\kaggle.json')
PROFILE_ROOT = Path('D:/CF/cache/cp09/kaggle')


def credentials():
    info = CREDENTIAL.lstat()
    if (not stat.S_ISREG(info.st_mode) or
            getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Expected an ordinary file')
    data = json.loads(CREDENTIAL.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) and data[k].strip()
                                             for k in ('username', 'key')):
        raise ValueError('Invalid credential fields')
    return data['username'].strip(), data['key'].strip()


def read_api(call):
    for attempt in range(3):
        try:
            return call()
        except Exception as exc:
            response = getattr(exc, 'response', None)
            status = getattr(response, 'status_code', None)
            if attempt == 2 or (status != 429 and status not in range(500, 600)):
                raise
            retry = response.headers.get('Retry-After', '')
            delay = parse_retry_after(retry)
            if retry and (delay is None or not math.isfinite(delay) or delay > 60):
                raise
            time.sleep(delay if retry else 2**attempt + random.random())


def check_account(api):
    quota = read_api(api.quota_view)
    print('API authentication PASS, account accessible PASS, GPU NOT_VERIFIABLE', file=CONSOLE, flush=True)
    gpu = quota.gpu_quota
    if gpu is None or gpu.total_time_allowed is None or gpu.time_used is None:
        print('GPU quota NOT_VERIFIABLE', file=CONSOLE, flush=True)
        return None
    remaining = max(0, (gpu.total_time_allowed - gpu.time_used).total_seconds())
    print('GPU quota', 'PASS' if remaining else 'FAIL', f'{remaining:.0f} seconds remaining',
          file=CONSOLE, flush=True)
    return remaining


def execute():
    profile = Path(os.environ['KAGGLE_CONFIG_DIR'])
    if (sys.platform != 'win32' or profile.parent != PROFILE_ROOT or profile != Path.home()
            or not profile.name.startswith('session-') or profile.resolve() != profile or any(profile.iterdir())
            or any(k.startswith('KAGGLE_') and k != 'KAGGLE_CONFIG_DIR' for k in os.environ)):
        raise RuntimeError('Use the Windows entry point')
    if version('kaggle') != '2.2.6' or version('kagglesdk') != '0.1.40':
        raise RuntimeError('Unexpected Kaggle CLI or SDK version')
    print('Kaggle CLI 2.2.6, kagglesdk 0.1.40', file=CONSOLE, flush=True)
    try:
        os.environ['KAGGLE_USERNAME'], os.environ['KAGGLE_KEY'] = credentials()
    except FileNotFoundError:
        print('Credential file FAIL (missing), JSON and API not checked', file=CONSOLE)
        raise
    except (OSError, ValueError):
        print('Credential read or JSON validation FAIL, API not contacted', file=CONSOLE)
        raise
    print('Credential file PASS, JSON structure PASS', file=CONSOLE, flush=True)
    import kaggle
    if any(kaggle.api.config_values.get(k) != os.environ[v] for k, v in
           [('username', 'KAGGLE_USERNAME'), ('key', 'KAGGLE_KEY')]):
        raise RuntimeError('Unexpected authentication method')
    remaining = check_account(kaggle.api)
    if sys.argv[1:] != ['check']:
        from training.submission import dispatch
        if sys.argv[1:] == ['submit'] and remaining is None:
            raise RuntimeError('Cannot budget a new job')
        dispatch(kaggle.api, sys.argv[1:], remaining, read_api, CONSOLE)


def main():
    logging.disable(logging.CRITICAL)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            execute()
    except BaseException as exc:
        status = getattr(getattr(exc, 'response', None), 'status_code', None)
        reasons = {401: 'authentication failed', 403: 'resource permission or account policy',
                   429: 'rate or quota limit, check service status'}
        if isinstance(status, int):
            print('BLOCKED - Kaggle HTTP', status, reasons.get(status, 'request failed'))
        else:
            print('BLOCKED - Kaggle', type(exc).__name__)
        return 1
    finally:
        for key in ('KAGGLE_USERNAME', 'KAGGLE_KEY'):
            os.environ.pop(key, None)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
