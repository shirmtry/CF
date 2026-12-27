from io import StringIO
from pathlib import Path
from types import SimpleNamespace
import re
import sys

import pytest

from training import job, submission
from training.hosted import launch
from training.sources import ROOT, load_json, save_json

CFG = load_json(ROOT / 'configs/cp09.json')
RUN = 'cp09-012345abcdef'


def test_gpu_guard_no_cpu_fallback():
    cuda = SimpleNamespace(is_available=lambda: False)
    with pytest.raises(RuntimeError, match='GPU required'):
        job.gpu_info(cuda, CFG)
    cuda.is_available = lambda: True
    cuda.mem_get_info = lambda _: (2**30, 8*2**30)
    with pytest.raises(RuntimeError, match='Insufficient'):
        job.gpu_info(cuda, CFG)
    cuda.mem_get_info = lambda _: (7*2**30, 8*2**30)
    cuda.get_device_name = lambda _: 'fixture'
    assert job.gpu_info(cuda, CFG)['free_mib'] == 7168


def test_hosted_worker_stops_before_install_or_download_without_gpu(monkeypatch, tmp_path):
    monkeypatch.setitem(sys.modules, 'torch', SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False)))
    monkeypatch.setattr(type(tmp_path), 'as_posix', lambda _: '/kaggle/working')
    monkeypatch.setattr(job, 'fetch', lambda *_: pytest.fail('unexpected download'))
    with pytest.raises(RuntimeError, match='GPU required'):
        job.run_job(RUN, tmp_path, lambda _: pytest.fail('unexpected installation'))
    assert not list(tmp_path.iterdir())


def test_smoke_requires_correct_computation_on_cuda():
    class Matrix:
        def __matmul__(self, other):
            return output

    output = SimpleNamespace(device='cpu', is_cuda=False, cpu=lambda: output, tolist=lambda: [[7, 10], [15, 22]])
    cuda = SimpleNamespace(is_available=lambda: True, mem_get_info=lambda _: (7*2**30, 8*2**30),
                           get_device_name=lambda _: 'fixture', synchronize=lambda _: None)
    torch = SimpleNamespace(cuda=cuda, version=SimpleNamespace(cuda='fixture'), __version__='fixture',
                            tensor=lambda data, device: Matrix())
    with pytest.raises(RuntimeError, match='CUDA matrix'):
        job.smoke_test(torch, CFG)
    output.device, output.is_cuda = 'cuda:0', True
    smoke = job.smoke_test(torch, CFG)
    metrics = dict(hardware=smoke['hardware'], cuda=smoke['cuda'],
                   baseline={'torch': 'fixture'}, candidate={'torch': 'fixture'})
    submission.verify_smoke(smoke, metrics, CFG)
    with pytest.raises(ValueError, match='smoke'):
        submission.verify_smoke(dict(smoke, device='cpu'), metrics, CFG)
    output.tolist = lambda: [[0, 0], [0, 0]]
    with pytest.raises(RuntimeError, match='CUDA matrix'):
        job.smoke_test(torch, CFG)


def test_hosted_packages_match_reviewed_windows_versions():
    pins = re.findall(r"'([a-z0-9-]+==[0-9.]+)'", (ROOT / 'training/hosted.py').read_text(encoding='utf-8'))
    assert len(pins) == 10
    assert set(pins) <= set((ROOT / 'requirements.lock.txt').read_text(encoding='utf-8').splitlines())


def test_failed_session_only_collects_partial_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(submission, 'ROOT', tmp_path)

    def pull(ref, stage, file_pattern, quiet, page_size):
        assert re.fullmatch(file_pattern, 'fit/weights/last.pt')
        assert not re.fullmatch(file_pattern, 'manifest.json')
        assert not re.fullmatch(file_pattern, '../unexpected')
        (Path(stage) / 'fit/results.csv').write_text('epoch\n', encoding='utf-8')

    api = SimpleNamespace(kernels_status=lambda ref: SimpleNamespace(status=SimpleNamespace(name='ERROR')),
                          kernels_output=pull)
    with pytest.raises(RuntimeError, match='incomplete'):
        submission.collect(api, 'private', RUN, CFG, lambda fn: fn(), StringIO())
    assert not (tmp_path / 'models').exists()
    assert load_json(next(tmp_path.rglob('partial.json')))['verified'] is False


def test_training_configuration_is_deterministic_and_gpu_only(tmp_path):
    opts = job.train_options(CFG, tmp_path / 'dataset', tmp_path)
    assert opts['seed'] == 9027 and opts['device'] == 0 and opts['deterministic']
    assert opts['save'] and opts['val'] and opts['pretrained']
    assert Path(opts['data']).name == 'person.yaml'
    assert not opts['resume'] and not opts['amp'] and not opts['plots']
    with pytest.raises(ValueError):
        job.check_samples([['val', 'changed', 'changed']])


def test_submission_is_private_and_excludes_test_and_local_data():
    request = submission.make_request(SimpleNamespace(), 'test-owner', RUN, CFG['timeout_seconds'])
    assert request.is_private and request.enable_gpu and request.machine_shape == 'NvidiaTeslaT4'
    assert request.session_timeout_seconds == 7200 and request.kernel_type == 'script'
    compile(request.text, 'kernel', 'exec')
    assert all(x not in request.text for x in ('test-owner', 'KAGGLE_KEY', 'KAGGLE_USERNAME', 'kaggle.json',
                                               'D:/CF', 'store_assistant/', 'scene_072/', '/test/scene_'))
    assert 'MTMC_Tracking_2024/train/' in request.text
    assert set(submission.MODULES) == {'__init__', 'sources', 'prepare', 'metrics', 'job'}
    with pytest.raises(RuntimeError, match='Hosted'):
        launch(RUN, {})


def test_invalid_slug_and_unexpected_payload(monkeypatch):
    with pytest.raises(ValueError):
        submission.kernel_source('cp09-../../outside')
    monkeypatch.setenv('KAGGLE_KEY', 'training/prepare.py')
    with pytest.raises(ValueError, match='Unexpected content'):
        submission.kernel_source(RUN)
    monkeypatch.delenv('KAGGLE_KEY')
    monkeypatch.setenv('KAGGLE_API_TOKEN', 'training/metrics.py')
    with pytest.raises(ValueError, match='Unexpected content'):
        submission.kernel_source(RUN)


def test_status_reads_only_the_pinned_version_without_starting_a_job(monkeypatch):
    monkeypatch.setenv('KAGGLE_USERNAME', 'test-owner')
    def status(ref):
        assert ref == f'test-owner/{RUN}/2'
        return SimpleNamespace(status=SimpleNamespace(name='QUEUED'), failure_message='private details')
    def version(api, owner, run, number):
        assert (owner, run, number) == ('test-owner', RUN, 2)
        return record
    api = SimpleNamespace(kernels_status=status)
    metadata = SimpleNamespace(is_private=True, enable_gpu=True, machine_shape='NvidiaTeslaT4')
    record = SimpleNamespace(metadata=metadata, blob=SimpleNamespace(source=submission.kernel_source(RUN)))
    monkeypatch.setattr(submission, 'get_version', version)
    console = StringIO()
    submission.dispatch(api, ['status', RUN, '2'], 0, lambda fn: fn(), console)
    text = console.getvalue()
    assert 'runtime QUEUED' in text and 'GPU availability NOT_VERIFIABLE' in text
    assert 'test-owner' not in text and 'private details' not in text
    record.blob.source += 'changed'
    with pytest.raises(ValueError, match='mismatch'):
        submission.dispatch(api, ['status', RUN, '2'], 0, lambda fn: fn(), console)


def test_overfit_warning_compares_best_to_last(tmp_path):
    log = tmp_path / 'curve.csv'
    log.write_text('epoch,train/box_loss,train/cls_loss,train/dfl_loss,val/box_loss,val/cls_loss,'
                   'val/dfl_loss,metrics/mAP50-95(B)\n1,4,1,1,3,1,1,0.1\n2,3,1,1,2,1,1,0.2\n'
                   '3,2,1,1,3,1,1,0.15\n')
    result = job.assess(log)
    assert result['best_map_epoch'] == 2 and result['possible_overfit'] is True
    with log.open('a') as f:
        f.write('4,1,1,1,1,1,1,nan\n')
    with pytest.raises(ValueError, match='nonfinite'):
        job.assess(log)


def test_collection_fails_closed_on_wrong_run_or_checksum(tmp_path):
    lock = load_json(ROOT / 'configs/cp09-sources.json')
    values = {k: lock[k] for k in ('revision', 'source', 'license', 'attribution')}
    save_json(tmp_path / 'manifest.json', dict(**values, run=RUN, config=CFG, synthetic=True,
              pretrained_sha256=job.BASELINE_SHA, files={f: dict(bytes=2, sha256='0'*64) for f in job.FILES}))
    (tmp_path / 'best.pt').write_bytes(b'XX')
    with pytest.raises(ValueError, match='provenance'):
        submission.verify_output(tmp_path, 'wrong', CFG)
    with pytest.raises(ValueError, match='hash'):
        submission.verify_output(tmp_path, RUN, CFG)


def test_collect_has_a_hard_poll_limit_and_no_raw_error(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(submission, 'ROOT', tmp_path)
    monkeypatch.setattr(submission.time, 'sleep', lambda _: None)
    api = SimpleNamespace()

    def queued(_):
        calls.append(1)
        return SimpleNamespace(status=SimpleNamespace(name='QUEUED'))

    api.kernels_status = queued
    console = StringIO()
    with pytest.raises(TimeoutError):
        submission.collect(api, 'private', RUN, CFG, lambda fn: fn(), console)
    assert len(calls) == 150 and 'private' not in console.getvalue()
    assert not (tmp_path / 'models').exists()
