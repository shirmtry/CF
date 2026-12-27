from datetime import timedelta
from io import StringIO
import os
from pathlib import Path
import stat
from types import SimpleNamespace

import pytest

from training import account, sources


def test_locked_sources_use_only_public_train_val_and_test(monkeypatch, tmp_path):
    lock = sources.load_json(sources.ROOT / 'configs/cp09-sources.json')
    urls = []
    monkeypatch.setattr(sources, 'fetch', lambda url, *_: urls.append(url))
    sources.download(lock, tmp_path, include_test=False)
    assert len(urls) == 13 and all('/test/' not in url for url in urls)
    assert all(url.startswith(sources.HF + '/resolve/' + lock['revision']) for url in urls)
    lock['files'] = {'../data/private.mp4': {}}
    with pytest.raises(ValueError):
        sources.download(lock, tmp_path)
    assert len(urls) == 13


def test_fail_closed_on_changed_cache(tmp_path):
    path = tmp_path / 'source'
    path.write_bytes(b'old')
    with pytest.raises(ValueError):
        sources.fetch('unused', path, {'bytes': 3, 'sha256': '0' * 64})
    assert path.read_bytes() == b'old'


@pytest.mark.parametrize('status,delay,calls', [(401, '', 1), (403, '', 1), (429, '5', 3),
                                               (429, 'invalid', 1), (500, '', 3), (502, '', 3),
                                               (503, '', 3), (503, '80', 1), (504, '', 3)])
def test_kaggle_bounded_read(status, delay, calls, monkeypatch):
    seen = []
    monkeypatch.setattr(account.time, 'sleep', lambda _: None)

    def failed():
        seen.append(1)
        error = RuntimeError('private')
        error.response = SimpleNamespace(status_code=status, headers={'Retry-After': delay})
        raise error

    with pytest.raises(RuntimeError):
        account.read_api(failed)
    assert len(seen) == calls


def test_only_approved_credential_file_and_valid_json(monkeypatch):
    assert account.CREDENTIAL == Path(r'C:\Users\dinht\.kaggle\kaggle.json')
    # The fixture stays in memory. Unit tests never access real account data.
    source = SimpleNamespace(lstat=lambda: SimpleNamespace(st_mode=stat.S_IFREG))
    monkeypatch.setattr(account, 'CREDENTIAL', source)
    for raw in ('{', 'null', '[]', '{}', '{"key":1,"username":"x"}', '{"key":" ","username":"x"}',
                '{"key":"abc","username":"a/b"}', '{"key":"a b","username":"x"}'):
        source.read_text = lambda **_: raw
        with pytest.raises(ValueError):
            account.credentials()
    source.read_text = lambda **_: '{"username":"fixture","key":"test-only"}'
    assert account.credentials() == ('fixture', 'test-only')
    source.lstat = lambda: SimpleNamespace(st_mode=stat.S_IFLNK)
    with pytest.raises(ValueError):
        account.credentials()


@pytest.mark.parametrize('token', [False, True])
def test_authentication_uses_one_process_method_without_cli_cache(monkeypatch, token):
    for name in account.AUTH_ENV:
        monkeypatch.delenv(name, raising=False)
    console = StringIO()
    monkeypatch.setattr(account, 'CONSOLE', console)
    secret = ('KGAT_' if token else '') + 'a' * 32
    def check(mine, page_size):
        assert mine and page_size == 1
        assert os.environ['KAGGLE_USERNAME'] == 'fixture'
        assert os.environ.get('KAGGLE_API_TOKEN' if token else 'KAGGLE_KEY') == secret
        assert ('KAGGLE_KEY' if token else 'KAGGLE_API_TOKEN') not in os.environ
        assert api.config_values['token' if token else 'key'] == secret
    api = SimpleNamespace(kernels_list=check)
    monkeypatch.setattr(account, 'token_identity', lambda _: SimpleNamespace(active=True, username='fixture'))
    monkeypatch.setattr(account, 'execute', lambda: account.authenticate(api, 'fixture', secret))
    monkeypatch.setattr(account.logging, 'disable', lambda *_: None)
    assert account.main() == 0
    assert all(name not in os.environ for name in account.AUTH_ENV)
    text = console.getvalue()
    assert 'API authentication PASS' in text and 'Account access PASS' in text
    assert secret not in text and 'fixture' not in text


@pytest.mark.parametrize('active,user', [(False, 'fixture'), (True, 'someone-else')])
def test_identity_must_match_before_kernels_access(monkeypatch, active, user, capsys):
    monkeypatch.setattr(account, 'token_identity', lambda _: SimpleNamespace(active=active, username=user))
    monkeypatch.setattr(account, 'execute', lambda: account.authenticate(None, 'fixture', 'KGAT_' + 'b'*32))
    monkeypatch.setattr(account.logging, 'disable', lambda *_: None)
    assert account.main() == 1
    assert capsys.readouterr().out.strip() == 'BLOCKED - Kaggle ValueError'
    assert all(name not in os.environ for name in account.AUTH_ENV)


@pytest.mark.parametrize('seconds,expected', [(None, 'NOT_VERIFIABLE'), (0, 'FAIL'), (7200, 'PASS')])
def test_quota_is_separate_from_authentication_and_hardware(monkeypatch, seconds, expected):
    console = StringIO()
    monkeypatch.setattr(account, 'CONSOLE', console)
    gpu = None if seconds is None else SimpleNamespace(total_time_allowed=timedelta(seconds=seconds + 61),
                                                       time_used=timedelta(seconds=1),
                                                       time_reserved=timedelta(seconds=60))
    assert account.check_account(SimpleNamespace(quota_view=lambda: SimpleNamespace(gpu_quota=gpu))) == seconds
    assert 'GPU availability NOT_VERIFIABLE' in console.getvalue()
    assert 'Runtime availability NOT_VERIFIABLE' in console.getvalue()
    assert f'GPU quota {expected}' in console.getvalue()


def test_cleanup_even_if_api_rejects_request(monkeypatch, capsys):
    def failed():
        error = RuntimeError('private message')
        error.response = SimpleNamespace(status_code=401)
        raise error

    monkeypatch.setenv('KAGGLE_USERNAME', 'fixture')
    monkeypatch.setenv('KAGGLE_KEY', 'test-only')
    monkeypatch.setattr(account, 'execute', failed)
    monkeypatch.setattr(account.logging, 'disable', lambda *_: None)
    assert account.main() == 1
    assert capsys.readouterr().out.strip() == 'BLOCKED - Kaggle HTTP 401 authentication failed'
    assert 'KAGGLE_KEY' not in os.environ and 'KAGGLE_USERNAME' not in os.environ


def test_kaggle_error_redaction(monkeypatch, capsys):
    def failed():
        print('private output')
        raise ValueError('private exception')

    monkeypatch.setattr(account, 'execute', failed)
    monkeypatch.setattr(account.logging, 'disable', lambda *_: None)
    assert account.main() == 1
    result = capsys.readouterr()
    assert result.out.strip() == 'BLOCKED - Kaggle ValueError' and not result.err
