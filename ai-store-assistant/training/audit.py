"""Recheck source metadata and every prepared JPEG and person label, without regenerating data."""
import argparse
from collections import Counter

import cv2
import requests

from training.job import LABELS_SHA, check_samples
from training.prepare import check_label, register
from training.sources import HF, ROOT, check, digest, load_json, save_json
from training.windows import CACHE, CFG, REPORTS, tag, verify_data


def verify_sources(lock, output):
    revision = lock['revision']
    endpoint = HF.replace('/datasets/', '/api/datasets/') + f'/revision/{revision}?blobs=true'
    with requests.Session() as session:
        session.trust_env = False
        for name, url in [('revision.json', endpoint), ('card.md', f'{HF}/raw/{revision}/README.md')]:
            response = session.get(url, timeout=(10, 40))
            response.raise_for_status()
            with (output / name).open('xb') as f:
                f.write(response.content)
    meta = load_json(output / 'revision.json')
    if (meta['sha'] != revision or lock['source'] != HF or lock['license'] != 'CC-BY-4.0'
            or meta['cardData']['license'] != 'cc-by-4.0'
            or 'license: cc-by-4.0' not in (output / 'card.md').read_text(encoding='utf-8').splitlines()[:4]):
        raise ValueError('Review dataset revision or license')
    remote = {r['rfilename']: r for r in meta['siblings']}
    for name, spec in lock['files'].items():
        if remote[name]['lfs']['sha256'] != spec['sha256'] or remote[name]['size'] != spec['bytes']:
            raise ValueError('Source lock differs from published metadata')
        check(CACHE / 'nvidia' / name, spec)
    return dict(source=HF, revision=revision, license=lock['license'], attribution=lock['attribution'],
                license_url=lock['license_url'], source_files_verified=len(lock['files']),
                source_bytes=sum(s['bytes'] for s in lock['files'].values()),
                card_sha256=digest(output / 'card.md'), lock_sha256=digest(ROOT / 'configs/cp09-sources.json'))


def verify_samples(data):
    audit = verify_data(data)
    rows = load_json(data / 'samples.json')
    check_samples([r for r in rows if r[0] in ('train', 'val')])
    cfg = load_json(CFG)
    counts = {split: Counter(images=0, persons=0, empty=0, within_split_similar_pairs=0)
              for split in ('train', 'val', 'test')}
    seen, hashes, scenes, cameras = set(), [], {}, {}
    for split, stem, _, _ in rows:
        scene, camera, frame = [x[1:] for x in stem.split('_')]
        if scenes.setdefault(scene, split) != split or cameras.setdefault(camera, split) != split:
            raise ValueError('Shared scene or camera')
        image = cv2.imread(str(data / 'images' / split / (stem + '.jpg')))
        if image is None or image.shape != (540, 960, 3):
            raise ValueError('Unreadable or unexpected JPEG')
        stat = counts[split]
        register(image, split, seen, hashes, stat)
        lines = (data / 'labels' / split / (stem + '.txt')).read_text(encoding='ascii').splitlines()
        if len(lines) != len(set(lines)) or (not lines) != (int(frame) in cfg['reviewed_empty_frames'].get(camera, [])):
            raise ValueError('Unexpected duplicate or empty label')
        for line in lines:
            check_label(line)
        stat.update(images=1, persons=len(lines), empty=int(not lines))
    for split, stat in counts.items():
        expected = audit['splits'][split]
        if any(stat[k] != expected[k] for k in ('images', 'persons')) or stat['empty'] != expected['reviewed_backgrounds']:
            raise ValueError('Split counts changed')
    return dict(splits=counts, samples_sha256=audit['samples_sha256'], train_val_labels_sha256=LABELS_SHA,
                images=len(seen), persons=sum(s['persons'] for s in counts.values()), classes={'0': 'person'},
                jpeg_width=960, jpeg_height=540, corrupt_images=0, invalid_labels=0, exact_duplicates=0,
                shared_cameras=0, shared_scenes=0, cross_split_dhash_256_distance_le_4=0, synthetic=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset', type=tag)
    parser.add_argument('run', type=tag)
    args = parser.parse_args()
    output = CACHE / 'audits' / args.run
    output.mkdir(parents=True)
    proof = verify_sources(load_json(ROOT / 'configs/cp09-sources.json'), output)
    proof.update(verify_samples(CACHE / args.dataset / 'dataset'))
    save_json(REPORTS / f'{args.run}.json', proof)
    print('Verified public files, images and boxes', proof['source_files_verified'], proof['images'], proof['persons'])
