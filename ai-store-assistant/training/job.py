"""Hosted GPU worker. The private kernel contains only reviewed public code and configuration."""
import csv
import gc
import hashlib
import json
import math
from pathlib import Path
import shutil
import sys
import time

from training.sources import ASSETS, BASELINE_SHA, ROOT, digest, download, fetch, load_json, save_json

LABELS_SHA = '952be0ae3414ed446e4a7327e74d4f21b5651ce8485810eba8ebdbb6b8b50aec'
FILES = ('best.pt', 'last.pt', 'results.csv', 'args.yaml', 'audit.json', 'metrics.json', 'samples.json',
         'gpu-smoke.json')


def check_samples(rows):
    # Compare IDs and labels across OpenCV builds. JPEG bytes can depend on the decoder.
    payload = json.dumps([row[:3] for row in rows], separators=(',', ':')).encode()
    if hashlib.sha256(payload).hexdigest() != LABELS_SHA:
        raise ValueError('Training or validation set changed')


def assess(csv_path):
    with csv_path.open(encoding='utf-8') as f:
        rows = [{k.strip(): float(v) for k, v in row.items()} for row in csv.DictReader(f)]
    if (not rows or any(not math.isfinite(v) for row in rows for v in row.values())
            or any(r['epoch'] != i or not 0 <= r['metrics/mAP50-95(B)'] <= 1
                   for i, r in enumerate(rows, 1))):
        raise ValueError('Incomplete or nonfinite training log')
    score = 'metrics/mAP50-95(B)'
    best = max(rows, key=lambda row: row[score])
    last = rows[-1]

    def loss(row, part):
        return sum(row[f'{part}/{term}_loss'] for term in ('box', 'cls', 'dfl'))

    report = dict(epochs_logged=len(rows), best_map_epoch=int(best['epoch']),
                  best_map=best[score], final_map=last[score], best_train_loss=loss(best, 'train'),
                  final_train_loss=loss(last, 'train'), best_val_loss=loss(best, 'val'),
                  final_val_loss=loss(last, 'val'))
    warning = (last[score] < best[score] and loss(last, 'train') < loss(best, 'train')
               and loss(last, 'val') > loss(best, 'val'))
    report['possible_overfit'] = warning if len(rows) >= 3 else None
    return report


def gpu_info(cuda, cfg):
    if not cuda.is_available():
        raise RuntimeError('GPU required, no CPU fallback')
    free, total = cuda.mem_get_info(0)
    if not cfg['min_free_vram_mib'] * 2**20 <= free <= total:
        raise RuntimeError('Insufficient free GPU memory')
    name = cuda.get_device_name(0)
    if not name or not name.strip():
        raise RuntimeError('GPU model unavailable')
    return dict(name=name, total_mib=round(total/2**20), free_mib=round(free/2**20))


def smoke_test(torch, cfg):
    hardware = gpu_info(torch.cuda, cfg)
    matrix = torch.tensor([[1., 2.], [3., 4.]], device='cuda:0')
    product = matrix @ matrix
    torch.cuda.synchronize(0)
    if (not torch.version.cuda or not product.is_cuda or str(product.device) != 'cuda:0'
            or product.cpu().tolist() != [[7., 10.], [15., 22.]]):
        raise RuntimeError('CUDA matrix multiplication failed')
    return dict(hardware=hardware, device=str(product.device), cuda=torch.version.cuda,
                torch=torch.__version__, matmul=product.cpu().tolist())


def train_options(cfg, data, scratch):
    keys = ('epochs', 'patience', 'batch', 'workers', 'imgsz', 'optimizer', 'lr0', 'seed', 'freeze',
            'close_mosaic')
    return dict(**{k: cfg[k] for k in keys}, data=str(data / 'person.yaml'), device=0, deterministic=True,
                project=str(scratch), name='fit', pretrained=True, save=True, val=True, plots=False,
                cache=False, resume=False, amp=False, verbose=False, save_period=5)


def run_job(run, destination, install_packages):
    import torch
    if destination.as_posix() != '/kaggle/working':
        raise RuntimeError('Hosted Kaggle session required')
    start = time.monotonic()
    cfg = load_json(ROOT / 'configs/cp09.json')
    lock = load_json(ROOT / 'configs/cp09-sources.json')
    if (destination / 'fit').exists() or any((destination / f).exists() for f in (*FILES, 'manifest.json')):
        raise FileExistsError('Preserve previous run')
    smoke = smoke_test(torch, cfg)
    save_json(destination / 'gpu-smoke.json', smoke)
    print('CUDA smoke test PASS', smoke, flush=True)
    install_packages(ROOT)
    import ultralytics
    from training.metrics import benchmark, verify_model
    from training.prepare import prepare
    if ultralytics.__version__ != cfg['ultralytics']:
        raise ValueError('Ultralytics version mismatch')
    ultralytics.settings.update({key: False for key in (
        'sync', 'clearml', 'comet', 'dvc', 'mlflow', 'raytune', 'tensorboard', 'wandb')})
    data = ROOT / 'dataset'
    baseline = ROOT / 'yolov8n.pt'
    fetch(ASSETS, baseline, dict(bytes=6549796, sha256=BASELINE_SHA))
    download(lock, ROOT / 'public', include_test=False)
    prepare(ROOT / 'public', data, lock, cfg, include_test=False)
    check_samples(load_json(data / 'samples.json'))
    model = ultralytics.YOLO(str(baseline))
    verify_model(model, baseline=True)
    gpu_info(torch.cuda, cfg)
    torch.cuda.reset_peak_memory_stats()
    train_start = time.monotonic()
    # Keep in-progress weights and CSV in the hosted output directory even if evaluation fails.
    model.train(**train_options(cfg, data, destination))
    torch.cuda.synchronize()
    if model.trainer.device.type != 'cuda':
        raise RuntimeError('Unexpected training device')
    train_seconds = time.monotonic() - train_start
    train_peak = torch.cuda.max_memory_allocated() / 2**20
    fit = Path(model.trainer.save_dir)
    best, last = Path(model.trainer.best), Path(model.trainer.last)
    del model
    for path in (best, last):
        verify_model(ultralytics.YOLO(str(path)), baseline=False)
    metrics = dict(training_seconds=train_seconds, train_peak_torch_mib=train_peak,
                   curve=assess(fit / 'results.csv'), hardware=smoke['hardware'], cuda=torch.version.cuda,
                   python=sys.version.split()[0])
    for name, path in [('baseline', baseline), ('candidate', best)]:
        gc.collect()
        torch.cuda.empty_cache()
        metrics[name] = benchmark(path, data, ROOT / name, cfg, '0', baseline=name == 'baseline')
    metrics['elapsed_seconds'] = time.monotonic() - start
    save_json(destination / 'metrics.json', metrics)
    for src in (best, last, fit / 'results.csv', fit / 'args.yaml', data / 'audit.json', data / 'samples.json'):
        with src.open('rb') as incoming, (destination / src.name).open('xb') as outgoing:
            shutil.copyfileobj(incoming, outgoing)
    files = {name: dict(bytes=(destination/name).stat().st_size, sha256=digest(destination/name)) for name in FILES}
    save_json(destination / 'manifest.json', dict(run=run, config=cfg, source=lock['source'],
              revision=lock['revision'], license=lock['license'], attribution=lock['attribution'],
              synthetic=True, pretrained_sha256=BASELINE_SHA, files=files,
              model_version=run, parent='yolov8n.pt', pretrained_source=ASSETS, model_license='AGPL-3.0',
              production_approved=False, windows_compatibility='PENDING'))
    print('Complete', run, metrics, flush=True)
