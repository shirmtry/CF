"""Isolated Windows CPU/DirectML comparison of the same static ONNX person detector."""
import argparse
from collections import Counter
from pathlib import Path
import sys
import threading
import time

import cv2
import numpy as np
import psutil

from store_assistant.detection import BaseDetector
from store_assistant.domain import BBox, Detection
from training.metrics import confusion, person_matches
from training.sources import check, digest, load_json, save_json
from training.windows import CACHE, CFG, MODELS, REPORTS, integration, tag, verify_data


class ValidationDetector(BaseDetector):
    """Use the measured ONNX session only in the 16:9 simulation pipeline."""

    def __init__(self, provider, infer, decode):
        self.name = provider
        self.infer = infer
        self.decode = decode
        self.lock = threading.Lock()

    def detect(self, frame):
        if frame.shape != (1080, 1920, 3) or frame.dtype != np.uint8:
            raise ValueError('Expected a full-resolution validation frame')
        with self.lock:
            raw = self.infer(frame)
            if not np.isfinite(raw).all():
                raise ValueError('Invalid ONNX tensor')
            boxes = self.decode(raw, False, frame.shape[:2])
        if (boxes.ndim != 2 or boxes.shape[1] != 6 or not np.isfinite(boxes).all()
                or (boxes[:, 5] != 0).any() or (boxes[:, :2] >= boxes[:, 2:4]).any()
                or (boxes[:, :2] < 0).any() or (boxes[:, 2:4] > [1920, 1080]).any()
                or (boxes[:, 4] < 0).any() or (boxes[:, 4] > 1).any()):
            raise ValueError('Invalid person boxes')
        return [Detection(BBox(*row[:4]), float(row[4])) for row in boxes]


def provider_proof(events, provider):
    nodes = Counter(e['args']['provider'] for e in events
                    if e.get('cat') == 'Node' and e.get('args', {}).get('provider'))
    if set(nodes) != {provider}:
        raise ValueError('No execution evidence or unexpected fallback')
    return nodes


def run(data, export, out, device, threads):
    import onnxruntime as ort
    import torch
    import ultralytics
    from ultralytics.utils.metrics import DetMetrics
    from ultralytics.utils.nms import non_max_suppression
    from ultralytics.utils.ops import scale_boxes

    cfg = load_json(CFG)
    audit = verify_data(data)
    report = load_json(REPORTS / export / 'windows.json')
    if (report['run'] != export or not report['wide'] or report['config'] != cfg
            or report['samples_sha256'] != audit['samples_sha256'] or report['onnx']['person_class'] != 0
            or ultralytics.__version__ != cfg['ultralytics'] or sys.platform != 'win32'):
        raise ValueError('Expected a verified Windows wide export and validation set')
    weights = MODELS / export / ('best.onnx' if report['candidate_run'] else 'yolov8n.onnx')
    check(weights, report['onnx'])
    out.mkdir(parents=True)
    provider = 'DmlExecutionProvider' if device == 'dml' else 'CPUExecutionProvider'
    if provider not in ort.get_available_providers():
        raise RuntimeError('Requested provider unavailable')
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = threads
    opts.enable_mem_pattern = False
    opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    opts.enable_profiling = True
    opts.profile_file_prefix = str(out / 'trace')
    if device == 'dml':
        opts.add_session_config_entry('session.disable_cpu_ep_fallback', '1')
    session = ort.InferenceSession(str(weights), opts, providers=[(provider, {'device_id': 0})]
                                   if device == 'dml' else [provider])
    session.disable_fallback()
    inp, = session.get_inputs()
    output, = session.get_outputs()
    if (session.get_providers()[0] != provider or inp.shape != [1, 3, 384, 640]
            or output.shape != [1, 4 + report['onnx']['classes'], 5040]):
        raise ValueError('Unexpected execution provider or graph shape')
    paths = sorted((data / 'images/val').glob('*.jpg'))
    torch.set_num_threads(1)
    cv2.setNumThreads(1)

    def infer(image):
        # The JPEG samples and full-resolution video have the same 16:9 aspect ratio.
        frame = cv2.copyMakeBorder(cv2.resize(image, (640, 360)), 12, 12, 0, 0,
                                   cv2.BORDER_CONSTANT, value=(114, 114, 114))
        x = np.ascontiguousarray(frame[:, :, ::-1].transpose(2, 0, 1)[None], dtype=np.float32) / 255
        return session.run(None, {inp.name: x})[0]

    def decode(raw, quality, frame_shape=(540, 960)):
        conf, iou = ('val_conf', 'val_iou') if quality else ('conf', 'iou')
        boxes = non_max_suppression(torch.from_numpy(raw), cfg[conf], cfg[iou], classes=[0],
                                    multi_label=quality, max_det=300)[0]
        if quality:
            # Validation compares uncut predictions, including any part in the letterbox padding.
            boxes[:, 1:4:2] -= 12
            boxes[:, :4] *= 1.5
        else:
            boxes[:, :4] = scale_boxes((384, 640), boxes[:, :4], frame_shape)
        return boxes.numpy()

    warm = cv2.imread(str(paths[0]))
    for _ in range(cfg['warmup']):
        decode(infer(warm), False)
    trace = Path(session.end_profiling())
    nodes = provider_proof(load_json(trace), provider)
    process = psutil.Process()
    scores = DetMetrics(names={0: 'person'})
    elapsed = []
    peak = tp = detections = targets = 0
    for path in paths:
        image = cv2.imread(str(path))
        if image is None or image.shape != (540, 960, 3):
            raise ValueError('Invalid validation image')
        start = time.perf_counter()
        raw = infer(image)
        boxes = decode(raw, False)
        elapsed.append(time.perf_counter() - start)
        peak = max(peak, process.memory_info().rss)
        if not np.isfinite(raw).all() or not np.isfinite(boxes).all():
            raise ValueError('Invalid predictions')
        label = data / 'labels/val' / (path.stem + '.txt')
        matched, n = person_matches(label, boxes)
        tp += int(matched[:, 0].sum())
        detections += len(boxes)
        targets += n
        candidates = decode(raw, True)
        matches, _ = person_matches(label, candidates)
        scores.update_stats(dict(tp=matches, conf=candidates[:, 4], pred_cls=candidates[:, 5],
                                 target_cls=np.zeros(n), target_img=np.zeros(int(n > 0)), im_name=path.name))
    if targets != audit['splits']['val']['persons'] or len(paths) != audit['splits']['val']['images']:
        raise ValueError('Incomplete validation data')
    scores.process()
    values = [float(x) for x in scores.box.mean_results()]
    if len(values) != 4 or not all(0 <= x <= 1 for x in values):
        raise ValueError('Invalid metrics')
    pipeline = integration(weights, out / 'pipeline', cfg, detector=ValidationDetector(provider, infer, decode))
    if pipeline['detector'] != provider or session.get_providers()[0] != provider:
        raise RuntimeError('Provider changed during integration')
    return dict(provider=provider, runtime=ort.__version__, export=export, synthetic=True, run=out.name,
                integration=pipeline,
                samples_sha256=audit['samples_sha256'], sha256=digest(weights), input=inp.shape,
                profile_sha256=digest(trace), warmup_node_counts=nodes, intra_op_threads=threads,
                frames=len(paths), warmup=cfg['warmup'], confusion=confusion(tp, detections, targets),
                validation=dict(zip(('precision', 'recall', 'mAP50', 'mAP50-95'), values)),
                p50_ms=round(float(np.percentile(elapsed, 50)) * 1000, 3),
                p95_ms=round(float(np.percentile(elapsed, 95)) * 1000, 3),
                fps=round(len(elapsed) / sum(elapsed), 3), sampled_peak_rss_mib=round(peak / 2**20, 2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset', type=tag)
    parser.add_argument('export', type=tag)
    parser.add_argument('run', type=tag)
    parser.add_argument('device', choices=('cpu', 'dml'))
    parser.add_argument('--threads', type=int, choices=range(1, 17), default=8)
    args = parser.parse_args()
    out = CACHE / 'providers' / args.run
    result = run(CACHE / args.dataset / 'dataset', args.export, out, args.device, args.threads)
    save_json(out / 'result.json', result)
    print(args.run, result['provider'], result['fps'], flush=True)
