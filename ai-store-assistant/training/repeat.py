"""Repeat batch-one CPU timing in fresh processes, alternating order between passes."""
import argparse
import json
import subprocess
import sys

from training.metrics import measure, verify_model
from training.sources import ROOT, digest, load_json, save_json
from training.windows import CACHE, MODELS, REPORTS, tag, verify_data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset', type=tag)
    parser.add_argument('square', type=tag)
    parser.add_argument('wide', type=tag)
    parser.add_argument('out', type=tag)
    parser.add_argument('--worker', choices=('pt', 'square', 'wide'), help=argparse.SUPPRESS)
    args = parser.parse_args()
    data = CACHE / args.dataset / 'dataset'
    square = load_json(REPORTS / args.square / 'windows.json')
    wide = load_json(REPORTS / args.wide / 'windows.json')
    if (square.get('wide') or not wide['wide'] or square['pt']['sha256'] != wide['pt']['sha256']
            or square['config'] != wide['config'] or square['samples_sha256'] != wide['samples_sha256']):
        raise ValueError('Incompatible runs')
    models = dict(pt=(wide, 'pt'), wide=(wide, 'onnx'), square=(square, 'onnx'))
    if args.worker:
        from ultralytics import YOLO
        report, fmt = models[args.worker]
        record = report[fmt]
        path = MODELS / tag(report['run']) / ('yolov8n.' + fmt)
        if digest(path) != record['sha256'] or report['candidate_run'] is not None:
            raise ValueError('Expected verified baseline')
        model = YOLO(str(path), task='detect')
        verify_model(model, baseline=True)
        print(json.dumps(measure(model, data, report['config'], 'cpu', wide=args.worker != 'square')))
        return
    if verify_data(data)['samples_sha256'] != wide['samples_sha256']:
        raise ValueError('Sample drift')
    output = REPORTS / args.out
    output.mkdir(parents=True, exist_ok=False)
    result = dict(square_run=args.square, wide_run=args.wide, synthetic=True,
                  samples_sha256=wide['samples_sha256'], repeats=[])
    for order in (list(models), list(reversed(models))):
        entries = []
        for key in order:
            proc = subprocess.run([sys.executable, '-m', 'training.repeat', *sys.argv[1:], '--worker', key],
                                  cwd=ROOT, check=True, timeout=300, text=True, stdout=subprocess.PIPE)
            timing = json.loads(proc.stdout.splitlines()[-1])
            report, fmt = models[key]
            if timing['person_detections'] != report[fmt]['inference']['person_detections']:
                raise ValueError('Detection count changed')
            entries.append(dict(model=key, **timing))
            print(key, timing['p95_ms'], flush=True)
        result['repeats'].append(entries)
    save_json(output / 'timings.json', result)


if __name__ == '__main__':
    main()
