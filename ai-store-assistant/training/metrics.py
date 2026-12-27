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


def person_matches(label, boxes):
    """Match class-0 predictions (xyxy pixels, sorted by confidence) at the validator's IoUs."""
    import torch
    from ultralytics.utils.metrics import _match_iou, box_iou
    from ultralytics.utils.ops import xywh2xyxy

    raw = [list(map(float, row.split())) for row in label.read_text(encoding='ascii').splitlines()]
    labels = torch.tensor(raw, dtype=torch.float32).reshape(-1, 5)
    if (labels[:, 0] != 0).any() or (boxes[:, 5] != 0).any():
        raise ValueError('Expected class 0 only')
    gt = xywh2xyxy(labels[:, 1:]) * torch.tensor([960, 540, 960, 540])
    iou = box_iou(gt, torch.as_tensor(boxes[:, :4])).numpy()
    matches = _match_iou(iou, torch.linspace(0.5, 0.95, 10).numpy())
    return matches, len(gt)


def confusion(tp, predicted, total):
    if not 0 <= tp <= min(predicted, total):
        raise ValueError('Invalid detection counts')
    return dict(person_class=0, match_iou=0.5, tp=tp, fp=predicted - tp, fn=total - tp,
                precision=tp / predicted if predicted else None, recall=tp / total if total else None)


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
    detections = matched = total = 0
    for path in paths:
        frame = cv2.imread(str(path))
        if frame is None or frame.shape != (540, 960, 3):
            raise ValueError('Invalid input')
        t0 = time.perf_counter()
        result = model.predict(frame, **args)[0]
        if gpu and not result.boxes.data.is_cuda:
            raise ValueError('Inference did not return CUDA tensors')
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
        matches, n = person_matches(data / 'labels/val' / (path.stem + '.txt'), boxes)
        matched += int(matches[:, 0].sum())
        total += n
    if total != load_json(data / 'audit.json')['splits']['val']['persons']:
        raise ValueError('Missing validation labels')
    return dict(frames=len(paths), person_detections=detections, warmup=cfg['warmup'],
                confusion=confusion(matched, detections, total),
                p50_ms=round(float(np.percentile(elapsed, 50)) * 1000, 3),
                p95_ms=round(float(np.percentile(elapsed, 95)) * 1000, 3),
                fps=round(len(elapsed) / sum(elapsed), 3), sampled_peak_rss_mib=round(peak / 2**20, 2),
                peak_torch_allocated_mib=round(torch.cuda.max_memory_allocated() / 2**20, 2) if gpu else None)


def benchmark(weights, data, out, cfg, device, *, baseline, wide=False, retail=False):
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
    if retail and device == 'cpu':
        result['retail_holdout'] = validate(model, data, out, cfg, device, retail=True)
    return result
