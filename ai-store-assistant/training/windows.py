"""Run on reviewed simulation data only. No replacement of the application's weights."""
import argparse
import hashlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import cv2
import numpy as np

from training.metrics import benchmark, verify_model
from training.sources import BASELINE_SHA, ROOT, check, digest, load_json, save_json

CACHE = ROOT / '.cache/cp09'
MODELS = ROOT / 'models/cp09'
REPORTS = ROOT / 'reports/cp09'
CFG = ROOT / 'configs/cp09.json'


def tag(name):
    if not re.fullmatch('[a-z0-9-]{1,48}', name):
        raise ValueError('Use a short run ID')
    return name


def verify_data(data):
    ref = load_json(REPORTS / 'dataset-audit.json')
    rows = data / 'samples.json'
    if (digest(rows) != ref['samples_sha256'] or load_json(data / 'audit.json') != ref or
            load_json(data / 'person.yaml') != dict(names=['person'], train='images/train',
                                                    val='images/val', path=data.resolve().as_posix())):
        raise ValueError('Unexpected dataset, review provenance or decoder drift')
    expected = set()
    for split, stem, label, image in load_json(rows):
        for group, ext, wanted in [('images', '.jpg', image), ('labels', '.txt', label)]:
            path = data / group / split / (stem + ext)
            if digest(path) != wanted:
                raise ValueError('Sample changed')
            expected.add(path)
    found = {p for group in ('images', 'labels') for p in (data / group).glob('*/*')}
    if expected != found:
        raise ValueError('Unreviewed sample')
    return ref


def integration(weights, out, cfg, *, detector=None):
    from store_assistant.config import Settings
    from store_assistant.detection import UltralyticsYoloDetector
    from store_assistant.domain import Zone
    from store_assistant.ingestion.frame_source import OpenCVFrameSource
    from store_assistant.pipeline import SharedPipeline
    from store_assistant.storage.database import Database

    settings = Settings(data_dir=out / 'data', config_dir=out / 'config', log_dir=out / 'logs',
                        models_dir=weights.parent, yolo_device='cpu', yolo_model_path=weights)
    if (settings.det_conf, settings.det_iou, settings.yolo_imgsz) != (cfg['conf'], cfg['iou'], cfg['imgsz']):
        raise ValueError('Unexpected detector defaults')
    settings.ensure_dirs()
    db = Database(settings.db_path)
    db.init_schema()
    # Fixture zone exercises audit and evidence linking without any store or POS data.
    db.upsert_zone(Zone('zone', 'sim', 'cam', 'Fixture', 'checkout', [(0, 0), (1, 0), (1, 1), (0, 1)]))
    name = 'MTMC_Tracking_2024/val/scene_041/camera_0364/video.mp4'
    clip = CACHE / 'nvidia' / name
    check(clip, load_json(ROOT / 'configs/cp09-sources.json')['files'][name])
    source = OpenCVFrameSource(str(clip), reconnect_attempts=0, max_frames=12)
    if detector is None:
        detector = UltralyticsYoloDetector(settings=settings)
    runner = SharedPipeline(settings, db, detector)
    runner.record_frame_timings = True
    start = time.perf_counter()
    r = runner.run_source(source, 'sim', 'cam', auto_pos_audit=True, source_label='synthetic-NVIDIA-041')
    wall_seconds = time.perf_counter() - start
    events = r.metrics['events_by_type']
    evidence = db.list_evidence(run_id=r.run_id)
    if (r.status != 'completed' or r.errors or r.frames_processed != 12 or r.metrics['tracker'] != 'bytetrack'
            or min(r.detections, r.tracks, events.get('visit_start', 0), events.get('zone_enter', 0),
                   r.evidence_count, r.findings_count) < 1 or len(evidence) != r.evidence_count):
        raise ValueError('Pipeline regression')
    for record in evidence:
        raw, info = runner.evidence.read_image(record.evidence_id)
        if info.metadata['data_mode'] != 'SIMULATION' or hashlib.sha256(raw).hexdigest() != record.sha256:
            raise ValueError('Evidence metadata or integrity failure')
    return dict(source=name, frames=r.frames_processed, detections=r.detections, tracks=r.tracks, tracker='bytetrack',
                detector=r.metrics['detector'], frame_ms_p50=r.metrics['frame_ms_p50'],
                frame_ms_p95=r.metrics['frame_ms_p95'], wall_seconds=round(wall_seconds, 4),
                events=events, verified_snapshots=len(evidence), simulated_pos_findings=r.findings_count)


def export(pt, data, baseline, cfg, wide=False):
    import onnx
    import onnxruntime as ort
    import torch
    from ultralytics import YOLO
    model = YOLO(str(pt), task='detect')
    verify_model(model, baseline=baseline)
    size = cfg['imgsz']
    height = 384 if wide else size
    path = Path(model.export(format='onnx', imgsz=(height, size), opset=17, simplify=False,
                             dynamic=False, nms=False, device='cpu'))
    onnx.checker.check_model(str(path))
    session = ort.InferenceSession(str(path), providers=['CPUExecutionProvider'])
    inputs = session.get_inputs()
    shape = [1, len(model.names) + 4, sum((height // s) * (size // s) for s in (8, 16, 32))]
    if (session.get_providers() != ['CPUExecutionProvider'] or len(inputs) != 1
            or inputs[0].shape != [1, 3, height, size] or session.get_outputs()[0].shape != shape):
        raise ValueError('Unexpected ONNX contract')
    image = cv2.imread(str(sorted((data / 'images/val').glob('*.jpg'))[0]))
    rgb = cv2.resize(image, (size, height))[:, :, ::-1]
    arr = np.ascontiguousarray(rgb.transpose(2, 0, 1)[None], dtype=np.float32) / 255
    actual = session.run(None, {inputs[0].name: arr})[0]
    with torch.inference_mode():
        expected = YOLO(str(pt)).model.eval()(torch.from_numpy(arr))[0].cpu().numpy()
    if not np.isfinite(actual).all() or not np.isfinite(expected).all():
        raise ValueError('Non-finite predictions')
    np.testing.assert_allclose(actual, expected, rtol=1e-4, atol=1e-3)
    return dict(onnx=onnx.__version__, runtime=ort.__version__, provider=session.get_providers()[0],
                input=inputs[0].shape, output=shape, opset=17, max_absolute_error=float(abs(actual-expected).max()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset', type=tag)
    parser.add_argument('run', type=tag)
    parser.add_argument('--candidate', type=tag, help='Verified private Kaggle run ID')
    parser.add_argument('--wide', action='store_true', help='Export 384x640 for 16:9 video')
    parser.add_argument('--retail', action='store_true', help='Evaluate the frozen model on the held-out test split')
    parser.add_argument('--worker', choices=['pt', 'onnx'], help=argparse.SUPPRESS)
    args = parser.parse_args()
    data = CACHE / args.dataset / 'dataset'
    cfg = load_json(CFG)
    model_dir = MODELS / args.run
    out = REPORTS / args.run
    src, expected = ROOT / 'models/yolov8n.pt', BASELINE_SHA
    if args.candidate:
        from training.submission import verify_output
        src = MODELS / args.candidate / 'best.pt'
        verify_output(src.parent, args.candidate, cfg)
        manifest = load_json(src.parent / 'manifest.json')
        if manifest['run'] != args.candidate or manifest['config'] != cfg:
            raise ValueError('Wrong candidate or config')
        expected = manifest['files']['best.pt']['sha256']
    if digest(src) != expected:
        raise ValueError('Checkpoint hash mismatch')
    pt = model_dir / src.name
    if args.worker:
        work = out / args.worker
        work.mkdir()
        weights = pt.with_suffix('.' + args.worker)
        if digest(weights) != load_json(out / 'hashes.json')[args.worker]:
            raise ValueError('Export changed')
        result = benchmark(weights, data, work, cfg, 'cpu', baseline=not args.candidate, wide=args.wide,
                           retail=args.retail)
        result['integration'] = integration(weights, CACHE / 'integration' / args.run / args.worker, cfg)
        save_json(work / 'results.json', result)
        return
    audit = verify_data(data)
    out.mkdir(parents=True, exist_ok=False)
    model_dir.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(src, pt)
    info = export(pt, data, not args.candidate, cfg, args.wide)
    save_json(out / 'hashes.json', dict(pt=expected, onnx=digest(pt.with_suffix('.onnx'))))
    result = dict(run=args.run, candidate_run=args.candidate, samples_sha256=audit['samples_sha256'],
                  platform=sys.platform, python=sys.version.split()[0], onnx_check=info, config=cfg,
                  wide=args.wide)
    for kind in ('pt', 'onnx'):
        # Fresh process for each backend to keep memory measurements independent.
        subprocess.run([sys.executable, '-m', 'training.windows', *sys.argv[1:], '--worker', kind],
                       cwd=ROOT, check=True, timeout=900)
        result[kind] = load_json(out / kind / 'results.json')
    save_json(out / 'windows.json', result)
    print(out / 'windows.json')


if __name__ == '__main__':
    main()
