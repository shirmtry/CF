"""Contract checks independent of the presence of a DirectML or CUDA device."""
from statistics import median

import numpy as np
import pytest

from training.metrics import confusion, person_matches
from training.providers import ValidationDetector, provider_proof
from training.sources import ROOT, load_json


def test_one_person_cannot_match_twice_and_background_is_counted(tmp_path):
    label = tmp_path / 'box.txt'
    label.write_text('0 0.5 0.5 1 1\n', encoding='ascii')
    boxes = np.array([[0, 0, 960, 540, .99, 0], [0, 0, 960, 540, .82, 0]], dtype=np.float32)
    match, n = person_matches(label, boxes)
    assert n == 1 and match.shape == (2, 10) and match[0].all() and not match[1].any()
    result = confusion(int(match[:, 0].sum()), len(boxes), n)
    assert (result['tp'], result['fp'], result['fn']) == (1, 1, 0)
    assert result['precision'] == .5 and result['recall'] == 1
    empty = tmp_path / 'empty.txt'
    empty.touch()
    match, n = person_matches(empty, boxes)
    assert n == 0 and not match.any()
    assert person_matches(label, boxes[:0])[0].shape == (0, 10)
    with pytest.raises(ValueError):
        confusion(2, 1, 1)


def test_simulation_detector_scales_to_video_and_rejects_invalid_output():
    boxes = np.array([[0., 10., 1920., 1080., .8, 0.]])
    def decode(raw, quality, shape):
        assert not quality and shape == (1080, 1920)
        return boxes
    detector = ValidationDetector('example', lambda _: boxes, decode)
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    result, = detector.detect(frame)
    assert result.class_id == 0 and result.bbox.x2 == 1920 and result.confidence == .8
    with pytest.raises(ValueError, match='validation frame'):
        detector.detect(frame[:540])
    for index, value in [(5, 1), (2, 1921), (4, float('nan'))]:
        boxes[0, index] = value
        with pytest.raises(ValueError):
            detector.detect(frame)
        boxes[0, index] = (0, 10, 1920, 1080, .8, 0)[index]


def test_provider_claim_requires_actual_graph_execution():
    name = 'DmlExecutionProvider'
    dml = dict(cat='Node', args=dict(provider=name))
    cpu = dict(cat='Node', args=dict(provider='CPUExecutionProvider'))
    assert provider_proof([dml, dml], name) == {name: 2}
    for trace in ([], [cpu], [dml, cpu], [dict(cat='Session', args=dict(provider=name))]):
        with pytest.raises(ValueError):
            provider_proof(trace, name)


def test_windows_validation_pipeline_uses_both_verified_sessions():
    reports = ROOT / 'reports/cp09'
    baseline = load_json(reports / 'win-f9a1-wide/windows.json')
    rows = load_json(reports / 'windows-pipeline-g.json')['baseline']
    assert len(rows) == 2 and {x['provider'] for x in rows} == {'CPUExecutionProvider', 'DmlExecutionProvider'}
    for row in rows:
        assert row['sha256'] == baseline['onnx']['sha256']
        assert row['samples_sha256'] == baseline['samples_sha256']
        assert row['warmup_node_counts'].keys() == {row['provider']}
        assert row['warmup_node_counts'][row['provider']] >= row['warmup']
        assert row['integration']['detector'] == row['provider']
        assert row['integration']['wall_seconds'] > 0
        for key, value in baseline['onnx']['integration'].items():
            assert row['integration'][key] == value
        assert row['confusion'] == baseline['onnx']['inference']['confusion']
        assert row['validation'] == pytest.approx(baseline['onnx']['validation'], abs=1e-4)


def test_audit_and_rebuilt_validation_agree_with_reviewed_data():
    reports = ROOT / 'reports/cp09'
    samples = load_json(reports / 'recheck-f9ace4ed87.json')
    audit = load_json(reports / 'dataset-audit.json')
    assert samples['samples_sha256'] == audit['samples_sha256']
    assert samples['source_files_verified'] == 16 and samples['classes'] == {'0': 'person'}
    for split, stat in samples['splits'].items():
        assert stat['images'] == audit['splits'][split]['images']
        assert stat['persons'] == audit['splits'][split]['persons']
    for shape in ('square', 'wide'):
        report = load_json(reports / f'win-f9a1-{shape}/windows.json')
        assert report['samples_sha256'] == samples['samples_sha256']
        for name in ('pt', 'onnx'):
            row = report[name]
            assert 'retail_holdout' not in row and '/val/' in row['integration']['source']
            cm = row['inference']['confusion']
            assert cm['tp'] + cm['fn'] == samples['splits']['val']['persons']
            assert cm['tp'] + cm['fp'] == row['inference']['person_detections']
            assert row['integration']['verified_snapshots'] > 0


def test_directml_and_cpu_comparison_keeps_input_and_provider_evidence():
    reports = ROOT / 'reports/cp09'
    study = load_json(reports / 'windows-providers.json')
    expected = load_json(reports / 'win-f9a1-wide/windows.json')
    assert len(study['runs']) == 9
    for row in study['runs']:
        assert row['sha256'] == expected['onnx']['sha256']
        assert row['samples_sha256'] == expected['samples_sha256'] and row['frames'] == 144
        assert row['input'] == expected['onnx_check']['input']
        assert row['confusion'] == expected['onnx']['inference']['confusion']
        assert set(row['warmup_node_counts']) == {row['provider']}
        assert row['warmup_node_counts'][row['provider']] >= row['warmup']
        assert row['validation'] == pytest.approx(expected['onnx']['validation'], abs=1e-4)
    for group, metrics in study['medians'].items():
        rows = [r for r in study['runs'] if r['run'].startswith(group + '-')]
        assert len(rows) == 3
        for key, value in metrics.items():
            assert value == median(r[key] for r in rows)
