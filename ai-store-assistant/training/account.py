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
import re
import stat
import sys
import time

from store_assistant.resilience import parse_retry_after

CONSOLE = sys.stdout
CREDENTIAL = Path(r'C:\Users\dinht\.kaggle\kaggle.json')
PROFILE_ROOT = Path('D:/CF/cache/cp09/kaggle')
AUTH_ENV = ('KAGGLE_USERNAME', 'KAGGLE_KEY', 'KAGGLE_API_TOKEN')


def credentials():
    info = CREDENTIAL.lstat()
    if (not stat.S_ISREG(info.st_mode) or
            getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Expected an ordinary file')
    data = json.loads(CREDENTIAL.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict) or not all(isinstance(data.get(k), str) and data[k].strip()
                                             for k in ('username', 'key')):
        raise ValueError('Invalid credential fields')
    username, key = data['username'].strip(), data['key'].strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]+', username) or not re.fullmatch(r'[!-~]+', key):
        raise ValueError('Invalid credential fields')
    return username, key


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


def token_identity(api):
    from kagglesdk.security.types.oauth_service import IntrospectTokenRequest
    request = IntrospectTokenRequest()
    request.token = os.environ['KAGGLE_API_TOKEN']
    with api.build_kaggle_client() as client:
        return client.security.oauth_client.introspect_token(request)


def authenticate(api, username, key):
    # Expose credentials only after CLI import. Its automatic token login caches
    # the account name and token fingerprint on disk, even in a custom profile.
    os.environ['KAGGLE_USERNAME'] = username
    if re.fullmatch(r'KGAT_[a-fA-F0-9]{32}', key):
        os.environ['KAGGLE_API_TOKEN'] = key
        identity = read_api(lambda: token_identity(api))
        if not identity.active or not identity.username:
            print('API authentication FAIL', file=CONSOLE, flush=True)
            raise ValueError('Inactive token')
        print('API authentication PASS', file=CONSOLE, flush=True)
        if identity.username != username:
            print('Account identity FAIL', file=CONSOLE, flush=True)
            raise ValueError('Unexpected account')
        api.config_values = dict(username=username, token=os.environ['KAGGLE_API_TOKEN'],
                                 auth_method='ACCESS_TOKEN')
    elif re.fullmatch(r'[a-fA-F0-9]{32}', key):
        os.environ['KAGGLE_KEY'] = key
        api.config_values = dict(username=username, key=os.environ['KAGGLE_KEY'], auth_method='LEGACY_API_KEY')
    else:
        print('Unsupported credential format, API not contacted', file=CONSOLE, flush=True)
        raise ValueError('Unsupported credential format')
    read_api(lambda: api.kernels_list(mine=True, page_size=1))
    if 'KAGGLE_KEY' in os.environ:
        print('API authentication PASS', file=CONSOLE, flush=True)
    print('Account access PASS (personal kernels)', file=CONSOLE, flush=True)


def check_account(api, *, preflight=True):
    quota = read_api(api.quota_view)
    if preflight:
        print('GPU availability NOT_VERIFIABLE (requires CUDA smoke test)', file=CONSOLE, flush=True)
        print('Runtime availability NOT_VERIFIABLE (requires session)', file=CONSOLE, flush=True)
    gpu = quota.gpu_quota
    if gpu is None or gpu.total_time_allowed is None or gpu.time_used is None or gpu.time_reserved is None:
        print('GPU quota NOT_VERIFIABLE', file=CONSOLE, flush=True)
        return None
    total, used, reserved = (d.total_seconds() for d in (gpu.total_time_allowed, gpu.time_used, gpu.time_reserved))
    if min(total, used, reserved) < 0:
        raise ValueError('Invalid quota')
    remaining = max(0, total - used - reserved)
    print('GPU quota', 'PASS' if remaining else 'FAIL', f'{remaining:.0f} seconds remaining',
          f'(total {total:.0f}, used {used:.0f}, reserved {reserved:.0f})', file=CONSOLE, flush=True)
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
        username, key = credentials()
    except FileNotFoundError:
        print('Credential file FAIL (missing), JSON and API not checked', file=CONSOLE)
        raise
    except (OSError, ValueError):
        print('Credential read or JSON validation FAIL, API not contacted', file=CONSOLE)
        raise
    print('Credential file PASS, JSON structure PASS', file=CONSOLE, flush=True)
    import kaggle
    try:
        authenticate(kaggle.api, username, key)
        remaining = check_account(kaggle.api, preflight=sys.argv[1:] in (['check'], ['submit']))
        if sys.argv[1:] != ['check']:
            from training.submission import dispatch
            if sys.argv[1:] == ['submit'] and remaining is None:
                raise RuntimeError('Cannot budget a new job')
            dispatch(kaggle.api, sys.argv[1:], remaining, read_api, CONSOLE)
    finally:
        kaggle.api.config_values.clear()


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
        for key in AUTH_ENV:
            os.environ.pop(key, None)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
