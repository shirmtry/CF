"""Retrieve only the public files in the reviewed NVIDIA source lock."""
import hashlib
import json
import random
import re
import time
from pathlib import Path
from uuid import uuid4

import requests

ROOT = Path(__file__).resolve().parents[1]
HF = 'https://huggingface.co/datasets/nvidia/PhysicalAI-SmartSpaces'
ASSETS = 'https://github.com/ultralytics/assets/releases/download/v8.3.0/yolov8n.pt'
BASELINE_SHA = 'f59b3d833e2ff32e194b5bb8e08d211dc7c5bdf144b90d2c8412c47ccfc83b36'
PATTERN = re.compile(r'MTMC_Tracking_2024/(train|val|test)/scene_([0-9]{3})/(?:camera_([0-9]{4})/video\.mp4|ground_truth\.txt)')


def digest(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load_json(path: Path):
    return json.loads(path.read_text(encoding='utf-8'))


def save_json(path: Path, value):
    with path.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(value, f, indent=2, allow_nan=False, sort_keys=True)
        f.write('\n')


def check(path, spec):
    if path.stat().st_size != spec['bytes'] or digest(path) != spec['sha256']:
        raise ValueError(f'Source size or hash mismatch: {path.name}')


def fetch(url: str, path: Path, spec: dict):
    if path.exists():
        check(path, spec)
        return
    path.parent.mkdir(exist_ok=True, parents=True)
    # Never replace a prior download. Leave interrupted partials out of the input set.
    with requests.Session() as session:
        session.trust_env = False
        for attempt in range(3):
            with session.get(url, stream=True, timeout=(15, 90)) as response:
                if response.status_code in (429, 503) and attempt < 2:
                    retry = response.headers.get('Retry-After', '')
                    if retry and (not retry.isdecimal() or int(retry) > 60):
                        raise RuntimeError('Rate limit exceeds retry budget')
                    time.sleep(int(retry) if retry else 2**attempt + random.random())
                    continue
                if response.status_code != 200:
                    raise RuntimeError(f'Public download HTTP {response.status_code}')
                tmp = path.with_suffix('.' + uuid4().hex + '.part')
                with tmp.open('xb') as f:
                    for chunk in response.iter_content(1024 * 1024):
                        f.write(chunk)
                        if f.tell() > spec['bytes']:
                            raise ValueError('Oversized response')
                check(tmp, spec)
                if path.exists():
                    raise FileExistsError(path)
                tmp.rename(path)
                return


def download(lock, directory, include_test=True):
    if (lock['source'] != HF or lock['license'] != 'CC-BY-4.0' or lock['synthetic'] is not True
            or not re.fullmatch('[0-9a-f]{40}', lock['revision'])):
        raise ValueError('Unexpected dataset')
    for name, spec in lock['files'].items():
        match = PATTERN.fullmatch(name)
        if match is None:
            raise ValueError('Unexpected source path')
        if match[1] == 'test' and not include_test:
            continue
        fetch(f"{HF}/resolve/{lock['revision']}/{name}", directory / name, spec)
        print('verified', name, spec['bytes'], flush=True)


if __name__ == '__main__':
    download(load_json(ROOT / 'configs/cp09-sources.json'), ROOT / '.cache/cp09/nvidia')
