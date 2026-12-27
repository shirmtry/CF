from collections import Counter
from types import SimpleNamespace

import numpy as np
import pytest

from training import prepare, windows
from training.metrics import verify_model
from training.sources import BASELINE_SHA, ROOT, load_json


def test_sampling_reproducible_avoids_setup_frames():
    ids = prepare.sample_ids(23994, 48)
    assert len(set(ids)) == 48 and ids[0] == 251 and ids[-1] < 23994
    assert ids == prepare.sample_ids(23994, 48)
    with pytest.raises(ValueError):
        prepare.sample_ids(10, 9)


def test_mot_clips_exact_one_pixel_and_checks_edges():
    assert prepare.box(90, 50, 11, 51, 100, 100) == (0.95, 0.75, 0.1, 0.5)
    with pytest.raises(ValueError):
        prepare.box(90, 50, 12, 51, 100, 100)


@pytest.mark.parametrize('line', ['1 .5 .5 .5 .5', '0 .1 .5 .4 .4', '0 .5 .5 0 .5',
                                 '0 nan .5 .5 .5', '0 .5 .5 .5 .5 .5', '0 .5 .5 1 inf'])
def test_invalid_labels(line):
    with pytest.raises(ValueError):
        prepare.check_label(line)


def test_missing_label_requires_review_and_duplicate_is_rejected(tmp_path):
    path = tmp_path / 'labels.txt'
    row = '1 2 3 0 0 1920 1080 2.1 1.2\n'
    path.write_text(row)
    args = path, '0001', [3, 6], Counter(), 640
    with pytest.raises(ValueError, match='Missing'):
        prepare.annotations(*args, [])
    labels = prepare.annotations(*args, [6])
    assert labels[3][b'2'].split() == ['0', '0.500000000', '0.500000000', '1.000000000', '1.000000000']
    with path.open('a') as stream:
        stream.write(row)
    with pytest.raises(ValueError, match='Duplicate'):
        prepare.annotations(*args, [6])


def test_exact_and_similar_images_cannot_leak():
    a = np.zeros((16, 17, 3), np.uint8)
    args = set(), [], Counter()
    prepare.register(a, 'train', *args)
    with pytest.raises(ValueError, match='Duplicate'):
        prepare.register(a, 'val', *args)
    with pytest.raises(ValueError, match='cross-split'):
        prepare.register(a + 1, 'val', *args)


def test_class_mapping_and_run_boundaries():
    model = SimpleNamespace(names={0: 'person'}, task='detect')
    verify_model(model, baseline=False)
    with pytest.raises(ValueError):
        verify_model(model, baseline=True)
    model.names = {0: 'cashier'}
    with pytest.raises(ValueError):
        verify_model(model, baseline=False)
    with pytest.raises(ValueError):
        windows.tag('../data')


def test_reviewed_splits_and_cpu_evidence():
    audit = load_json(ROOT / 'reports/cp09/dataset-audit.json')
    result = load_json(ROOT / 'reports/cp09/windows-baseline.json')
    assert result['samples_sha256'] == audit['samples_sha256']
    assert result['pt']['sha256'] == BASELINE_SHA and result['candidate_run'] is None
    assert result['config'] == load_json(ROOT / 'configs/cp09.json')
    for field in ('camera', 'scene'):
        groups = {}
        for group in audit['groups']:
            assert groups.setdefault(group[field], group['split']) == group['split']
    for fmt in ('pt', 'onnx'):
        assert result[fmt]['synthetic'] and result[fmt]['device'] == 'cpu'
        assert result[fmt]['inference']['frames'] == audit['splits']['val']['images']
        assert result[fmt]['integration']['verified_snapshots'] > 0
        assert result[fmt]['integration']['simulated_pos_findings'] > 0
        assert result[fmt]['validation'] == pytest.approx(result['pt']['validation'], abs=1e-4)


def test_wide_onnx_export_and_repeatability():
    reports = ROOT / 'reports/cp09'
    wide = load_json(reports / 'windows-wide.json')
    square = load_json(reports / 'windows-baseline.json')
    timings = load_json(reports / 'windows-repeat.json')
    assert wide['samples_sha256'] == square['samples_sha256'] == timings['samples_sha256']
    assert wide['onnx_check']['provider'] == 'CPUExecutionProvider'
    assert wide['onnx_check']['input'] == [1, 3, 384, 640]
    assert wide['onnx_check']['output'] == [1, 84, 5040]
    assert wide['pt']['sha256'] == square['pt']['sha256'] == BASELINE_SHA
    assert wide['pt']['integration'] == wide['onnx']['integration']
    assert len(timings['repeats']) == 2
    for repeat in timings['repeats']:
        assert {row['model'] for row in repeat} == {'pt', 'wide', 'square'}
        for row in repeat:
            backend = {'pt': wide['pt'], 'wide': wide['onnx'], 'square': square['onnx']}[row['model']]
            assert row['person_detections'] == backend['inference']['person_detections']
            assert row['frames'] == 144 and row['p95_ms'] >= row['p50_ms'] > 0
