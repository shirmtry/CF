"""Same person-only quality and batch-one inference protocol on Windows and Kaggle."""
import math
import time

import cv2
import numpy as np
import psutil

from training.sources import digest, load_json, save_json


def verify_model(model, *, baseline):
    if (model.task != 'detect' or model.names.get(0) != 'person'
            or len(model.names) != (80 if baseline else 1)):
        raise ValueError('Expected class 0 person with the declared detection head')


def validate(model, data, output, cfg, device, *, retail=False):
    yaml = data / 'person.yaml'
    if retail:
        spec = load_json(yaml)
        yaml = output / 'retail.yaml'
        save_json(yaml, dict(spec, test='images/test'))
    metrics = model.val(data=str(yaml), split='test' if retail else 'val', device=device,
                        classes=[0], conf=cfg['val_conf'], iou=cfg['val_iou'], imgsz=cfg['imgsz'],
                        rect=False, batch=1, workers=0, plots=False, verbose=False, half=False,
                        project=str(output), name='retail' if retail else 'validation', save_json=False)
    values = [float(v) for v in metrics.box.mean_results()]
    if len(values) != 4 or not all(math.isfinite(v) and 0 <= v <= 1 for v in values):
        raise ValueError('Invalid validation metrics')
    return dict(zip(('precision', 'recall', 'mAP50', 'mAP50-95'), values))


def measure(model, data, cfg, device, *, wide=False):
    import torch
    gpu = device != 'cpu'
    process = psutil.Process()
    paths = sorted((data / 'images/val').glob('*.jpg'))
    if len(paths) != load_json(data / 'audit.json')['splits']['val']['images']:
        raise ValueError('Incomplete validation set')
    args = dict(imgsz=cfg['imgsz'], device=device, classes=[0], conf=cfg['conf'],
                iou=cfg['iou'], half=False, verbose=False, rect=wide)
    for _ in range(cfg['warmup']):
        model.predict(cv2.imread(str(paths[0])), **args)
    if gpu:
        torch.cuda.synchronize()
        torch.cuda.reset_peak_memory_stats()
    elapsed = []
    peak = 0
    detections = 0
    for path in paths:
        frame = cv2.imread(str(path))
        if frame is None or frame.shape != (540, 960, 3):
            raise ValueError('Invalid input')
        t0 = time.perf_counter()
        result = model.predict(frame, **args)[0]
        boxes = result.boxes.data.cpu().numpy()
        if gpu:
            torch.cuda.synchronize()
        elapsed.append(time.perf_counter() - t0)
        peak = max(peak, process.memory_info().rss)
        if (boxes.ndim != 2 or boxes.shape[1] != 6 or not np.isfinite(boxes).all()
                or (boxes[:, 5] != 0).any() or (boxes[:, :2] >= boxes[:, 2:4]).any()
                or (boxes[:, 4] > 1).any() or (boxes[:, 4] < cfg['conf']).any()):
            raise ValueError('Unexpected prediction output')
        detections += len(boxes)
    return dict(frames=len(paths), person_detections=detections, warmup=cfg['warmup'],
                p50_ms=round(float(np.percentile(elapsed, 50)) * 1000, 3),
                p95_ms=round(float(np.percentile(elapsed, 95)) * 1000, 3),
                fps=round(len(elapsed) / sum(elapsed), 3), sampled_peak_rss_mib=round(peak / 2**20, 2),
                peak_torch_allocated_mib=round(torch.cuda.max_memory_allocated() / 2**20, 2) if gpu else None)


def benchmark(weights, data, out, cfg, device, *, baseline, wide=False):
    import torch
    import ultralytics
    if ultralytics.__version__ != cfg['ultralytics']:
        raise ValueError('Ultralytics version drift')
    model = ultralytics.YOLO(str(weights), task='detect')
    verify_model(model, baseline=baseline)
    result = dict(file=weights.name, sha256=digest(weights), bytes=weights.stat().st_size,
                  person_class=0, classes=len(model.names), synthetic=True, device=device,
                  torch=torch.__version__, ultralytics=ultralytics.__version__)
    # Static ONNX uses its exported size. Keep square PT validation as a fixed reference.
    result['inference'] = measure(model, data, cfg, device, wide=wide)
    result['validation'] = validate(model, data, out, cfg, device)
    if device == 'cpu':
        result['retail_holdout'] = validate(model, data, out, cfg, device, retail=True)
    return result
