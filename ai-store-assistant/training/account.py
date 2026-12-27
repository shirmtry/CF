"""Authenticated Kaggle access with a minimal, redacted console interface."""
import contextlib
import io
import logging
import os
from pathlib import Path
import random
import time


def read_api(call):
    for attempt in range(3):
        try:
            return call()
        except Exception as exc:
            response = getattr(exc, 'response', None)
            if getattr(response, 'status_code', None) not in (429, 503) or attempt == 2:
                raise
            retry = response.headers.get('Retry-After', '')
            if retry and (not retry.isdecimal() or int(retry) > 60):
                raise
            time.sleep(int(retry) if retry else 2**attempt + random.random())


def execute():
    if (Path(os.environ['KAGGLE_CONFIG_DIR']).resolve() != Path('D:/CF/cache/cp09/kaggle')
            or not os.environ.get('KAGGLE_KEY') or not os.environ.get('KAGGLE_USERNAME')):
        raise RuntimeError('Use the Windows entry point')
    import kaggle

    gpu = read_api(kaggle.api.quota_view).gpu_quota
    if gpu is None:
        raise RuntimeError('GPU quota unavailable')
    remaining = max(0, (gpu.total_time_allowed - gpu.time_used).total_seconds())
    print(f'Kaggle CLI {kaggle.__version__}, account VERIFIED, GPU seconds remaining {remaining:.0f}',
          file=CONSOLE)


def main():
    logging.disable(logging.CRITICAL)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            execute()
    except BaseException as exc:
        status = getattr(getattr(exc, 'response', None), 'status_code', None)
        print('BLOCKED - Kaggle', f'HTTP {status}' if isinstance(status, int) else type(exc).__name__)
        return 1
    return 0


if __name__ == '__main__':
    import sys
    CONSOLE = sys.stdout
    raise SystemExit(main())
