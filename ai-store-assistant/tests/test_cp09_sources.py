from types import SimpleNamespace

import pytest

from training import account, sources


def test_locked_sources_use_only_public_train_val_and_test(monkeypatch, tmp_path):
    lock = sources.load_json(sources.ROOT / 'configs/cp09-sources.json')
    urls = []
    monkeypatch.setattr(sources, 'fetch', lambda url, *_: urls.append(url))
    sources.download(lock, tmp_path, include_test=False)
    assert len(urls) == 12 and all('/test/' not in url for url in urls)
    assert all(url.startswith(sources.HF + '/resolve/' + lock['revision']) for url in urls)
    lock['files'] = {'../data/private.mp4': {}}
    with pytest.raises(ValueError):
        sources.download(lock, tmp_path)
    assert len(urls) == 12


def test_fail_closed_on_changed_cache(tmp_path):
    path = tmp_path / 'source'
    path.write_bytes(b'old')
    with pytest.raises(ValueError):
        sources.fetch('unused', path, {'bytes': 3, 'sha256': '0' * 64})
    assert path.read_bytes() == b'old'


@pytest.mark.parametrize('status,delay,calls', [(401, '', 1), (429, '5', 3), (503, '', 3), (503, '80', 1)])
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


def test_kaggle_error_redaction(monkeypatch, capsys):
    def failed():
        print('private output')
        raise ValueError('private exception')

    monkeypatch.setattr(account, 'execute', failed)
    monkeypatch.setattr(account.logging, 'disable', lambda *_: None)
    assert account.main() == 1
    result = capsys.readouterr()
    assert result.out.strip() == 'BLOCKED - Kaggle ValueError' and not result.err
