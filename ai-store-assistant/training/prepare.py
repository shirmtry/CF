"""Deterministic camera sampling, MOT to YOLO conversion and leakage checks."""
from collections import Counter, defaultdict
import hashlib
import math
from pathlib import Path

import cv2
import numpy as np

from training.sources import PATTERN, ROOT, check, digest, load_json, save_json


def box(x, y, w, h, width, height):
    if (min(x, y) < 0 or min(w, h) <= 0 or x >= width or y >= height
            or x + w > width + 1 or y + h > height + 1):
        raise ValueError('Invalid source box')
    right, bottom = min(x + w, width), min(y + h, height)
    return ((x + right) / (2 * width), (y + bottom) / (2 * height),
            (right - x) / width, (bottom - y) / height)


def check_label(line):
    cls, *coords = line.split()
    if cls != '0' or len(coords) != 4:
        raise ValueError('Expected one YOLO person box')
    x, y, w, h = map(float, coords)
    if (not all(math.isfinite(v) and 0 < v <= 1 for v in (x, y, w, h)) or
            min(x - w / 2, y - h / 2, 1 - x - w / 2, 1 - y - h / 2) < -1e-7):
        raise ValueError('Invalid normalized box')


def sample_ids(length, count):
    # Skip two unannotated setup frames, then use the midpoint of each equal time bin.
    if count <= 0 or length < count + 2:
        raise ValueError('Invalid sampling plan')
    return [2 + ((2 * i + 1) * (length - 2)) // (2 * count) for i in range(count)]


def annotations(path, camera, frame_ids, stats, imgsz, empty_ids):
    records = defaultdict(dict)
    prefix = f'{int(camera)} '.encode()
    selected = set(frame_ids)
    with path.open('rb') as f:
        for line in f:
            if not line.startswith(prefix):
                continue
            _, person, idx, x, y, w, h, _, _ = line.split()
            idx = int(idx)
            if idx not in selected:
                continue
            x, y, w, h = map(int, (x, y, w, h))
            coords = box(x, y, w, h, 1920, 1080)
            label = '0 ' + ' '.join(f'{v:.9f}' for v in coords)
            check_label(label)
            if person in records[idx] or label in records[idx].values():
                raise ValueError('Duplicate label or person ID within camera frame')
            records[idx][person] = label
            stats['clipped_1px'] += int(x + w > 1920 or y + h > 1080)
            stats['small_area_at_imgsz'] += int(coords[2] * coords[3] * imgsz**2 * 9 / 16 < 32**2)
    if selected - set(records) != set(empty_ids):
        raise ValueError('Missing annotations in sampled frames, review before treating as negatives')
    stats['reviewed_backgrounds'] += len(empty_ids)
    return records


def register(frame, split, seen, hashes, stats):
    key = hashlib.sha256(frame).digest()
    if key in seen:
        raise ValueError('Duplicate decoded frame')
    seen.add(key)
    gray = cv2.cvtColor(cv2.resize(frame, (17, 16), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    dhash = int.from_bytes(np.packbits(gray[:, 1:] > gray[:, :-1]).tobytes(), 'big')
    for other, value in hashes:
        if (value ^ dhash).bit_count() <= 4:
            if split != other:
                raise ValueError('Possible cross-split near duplicate')
            stats['within_split_similar_pairs'] += 1
    hashes.append((split, dhash))


def prepare(source, out, lock, cfg, *, include_test=True):
    if cfg['names'] != ['person'] or lock['license'] != 'CC-BY-4.0' or lock['synthetic'] is not True:
        raise ValueError('Unexpected mapping or provenance')
    out.mkdir(parents=True, exist_ok=False)
    parts = ['train', 'val'] + (['test'] if include_test else [])
    stats = {s: Counter() for s in parts}
    scenes, cameras, seen, hashes, rows, groups = {}, {}, set(), [], [], []
    for name, spec in sorted(lock['files'].items()):
        match = PATTERN.fullmatch(name)
        if not match:
            raise ValueError('Unexpected dataset path')
        split, scene, camera = match.groups()
        if split not in parts or camera is None:
            continue
        for mapping, key in ((scenes, scene), (cameras, camera)):
            if mapping.setdefault(key, split) != split:
                raise ValueError('Scene or camera shared across splits')
        video = source / name
        gt = video.parents[1] / 'ground_truth.txt'
        check(video, spec)
        check(gt, lock['files'][gt.relative_to(source).as_posix()])
        cap = cv2.VideoCapture(str(video))
        try:
            length = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            ids = sample_ids(length, cfg['sample_frames_per_camera'][split])
            counts = stats[split]
            labels = annotations(gt, camera, ids, counts, cfg['imgsz'],
                                 cfg['reviewed_empty_frames'].get(camera, []))
            for subdir in ('images', 'labels'):
                (out / subdir / split).mkdir(exist_ok=True, parents=True)
            for idx in ids:
                if not cap.set(cv2.CAP_PROP_POS_FRAMES, idx):
                    raise ValueError('Video seek failed')
                ok, image = cap.read()
                if not ok or image.shape != (1080, 1920, 3) or cap.get(cv2.CAP_PROP_POS_FRAMES) != idx + 1:
                    raise ValueError('Frame/annotation mismatch')
                frame = cv2.resize(image, (960, 540), interpolation=cv2.INTER_AREA)
                register(frame, split, seen, hashes, counts)
                stem = f's{scene}_c{camera}_f{idx:06d}'
                jpg = out / 'images' / split / (stem + '.jpg')
                txt = out / 'labels' / split / (stem + '.txt')
                if not cv2.imwrite(str(jpg), frame, [cv2.IMWRITE_JPEG_QUALITY, 95]):
                    raise OSError('JPEG encoding failed')
                with txt.open('x', encoding='ascii', newline='\n') as f:
                    f.writelines(line + '\n' for line in sorted(labels[idx].values()))
                rows.append([split, stem, digest(txt), digest(jpg)])
                counts['images'] += 1
                counts['persons'] += len(labels[idx])
            groups.append(dict(split=split, scene=scene, camera=camera, video_frames=length,
                               frames=len(ids), persons=sum(map(len, labels.values()))))
            print('prepared', groups[-1], flush=True)
        finally:
            cap.release()
    for counts in stats.values():
        if not counts['persons']:
            raise ValueError('Empty split')
    manifest = out / 'samples.json'
    save_json(manifest, rows)
    report = dict(source=lock['source'], revision=lock['revision'], license=lock['license'],
                  attribution=lock['attribution'], synthetic=True, names=cfg['names'], splits=stats,
                  groups=groups, samples_sha256=digest(manifest), exact_duplicates=0,
                  cross_split_dhash_256_distance_le_4=0, opencv=cv2.__version__)
    save_json(out / 'audit.json', report)
    # No test entry. Both trainer and model selection are restricted to the official train/val split.
    save_json(out / 'person.yaml', dict(path=out.resolve().as_posix(), train='images/train',
                                       val='images/val', names=cfg['names']))
    return report


if __name__ == '__main__':
    import argparse
    import re
    parser = argparse.ArgumentParser()
    parser.add_argument('run')
    tag = parser.parse_args().run
    if not re.fullmatch('[a-z0-9-]{1,48}', tag):
        parser.error('Use a short run ID')
    base = ROOT / '.cache/cp09'
    prepare(base / 'nvidia', base / tag / 'dataset', load_json(ROOT / 'configs/cp09-sources.json'),
            load_json(ROOT / 'configs/cp09.json'))
