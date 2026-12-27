"""Private, version-pinned Kaggle submission and bounded collection."""
import hashlib
import json
import os
import re
import shutil
import time
from uuid import uuid4

from training.job import FILES, assess, check_samples
from training.sources import ASSETS, BASELINE_SHA, ROOT, check, digest, load_json, save_json

MODULES = ('__init__', 'sources', 'prepare', 'metrics', 'job')
RUN_ID = re.compile('cp09-[a-f0-9]{12}')
OUTPUT = ('manifest.json', *FILES)


def kernel_source(run):
    if not RUN_ID.fullmatch(run):
        raise ValueError('Invalid run')
    files = {f'training/{name}.py': (ROOT / f'training/{name}.py').read_text(encoding='utf-8')
             for name in MODULES}
    lock = load_json(ROOT / 'configs/cp09-sources.json')
    lock['files'] = {name: spec for name, spec in lock['files'].items() if '/test/' not in name}
    files['configs/cp09-sources.json'] = json.dumps(lock)
    files['configs/cp09.json'] = json.dumps(load_json(ROOT / 'configs/cp09.json'))
    launcher = (ROOT / 'training/hosted.py').read_text(encoding='utf-8')
    code = launcher + f'\nlaunch({run!r}, {files!r})\n'
    if any(token and token in code for token in (os.environ.get('KAGGLE_KEY'), os.environ.get('KAGGLE_API_TOKEN'),
                                                 'KAGGLE_USERNAME', 'KAGGLE_KEY', 'KAGGLE_API_TOKEN',
                                                 'kaggle.json', 'store_assistant/')):
        raise ValueError('Unexpected content in submission')
    return code


def make_request(request, owner, run, timeout):
    request.slug = f'{owner}/{run}'
    request.new_title = run.replace('-', ' ')
    request.text = kernel_source(run)
    request.language = 'python'
    request.kernel_type = 'script'
    request.is_private = True
    request.enable_gpu = True
    request.machine_shape = 'NvidiaTeslaT4'
    request.enable_internet = True
    request.session_timeout_seconds = timeout
    return request


def get_version(api, owner, run, version):
    from kagglesdk.kernels.types.kernels_api_service import ApiGetKernelRequest
    request = ApiGetKernelRequest()
    request.user_name = owner
    request.kernel_slug = run
    request.version_label = f'v{version}'
    with api.build_kaggle_client() as client:
        return client.kernels.kernels_api_client.get_kernel(request)


def report_status(api, owner, run, version, cfg, read_api, console):
    ref = f'{owner}/{run}/{version}'
    status = read_api(lambda: api.kernels_status(ref)).status.name
    print(run, 'version', version, 'runtime', status, file=console, flush=True)
    record = read_api(lambda: get_version(api, owner, run, version))
    metadata = record.metadata
    if not metadata.is_private or not metadata.enable_gpu or record.blob.source != kernel_source(run):
        raise ValueError('Private GPU job or reviewed code mismatch')
    print('Private GPU request PASS, T4 metadata', metadata.machine_shape == 'NvidiaTeslaT4',
          'script SHA-256', hashlib.sha256(record.blob.source.encode()).hexdigest(), file=console, flush=True)
    target = ROOT / 'models/cp09' / run
    if status == 'COMPLETE' and target.is_dir():
        receipt = ROOT / '.cache/cp09/submissions' / run / 'accepted.json'
        if load_json(receipt) != dict(run=run, version=version):
            raise ValueError('Unexpected run version')
        verify_output(target, run, cfg)
        print('GPU availability PASS, verified CUDA smoke test and artifacts', file=console, flush=True)
    else:
        print('GPU availability NOT_VERIFIABLE until CUDA evidence is collected', file=console, flush=True)


def verify_output(stage, run, cfg):
    manifest = load_json(stage / 'manifest.json')
    lock = load_json(ROOT / 'configs/cp09-sources.json')
    if (manifest['run'] != run or manifest['config'] != cfg or set(manifest['files']) != set(FILES)
            or manifest['pretrained_sha256'] != BASELINE_SHA or manifest['synthetic'] is not True
            or any(manifest[k] != lock[k] for k in ('revision', 'source', 'license', 'attribution'))):
        raise ValueError('Run provenance mismatch')
    for name in FILES:
        check(stage / name, manifest['files'][name])
        if manifest['files'][name]['bytes'] <= 0:
            raise ValueError('Empty artifact')
    if (manifest['model_version'] != run or manifest['pretrained_source'] != ASSETS
            or manifest['parent'] != 'yolov8n.pt' or manifest['model_license'] != 'AGPL-3.0'
            or manifest['production_approved'] is not False or manifest['windows_compatibility'] != 'PENDING'):
        raise ValueError('Invalid candidate metadata')
    check_samples(load_json(stage / 'samples.json'))
    audit = load_json(stage / 'audit.json')
    metrics = load_json(stage / 'metrics.json')
    verify_smoke(load_json(stage / 'gpu-smoke.json'), metrics, cfg)
    if (set(audit['splits']) != {'train', 'val'} or audit['samples_sha256'] != digest(stage / 'samples.json')
            or metrics['curve'] != assess(stage / 'results.csv') or not metrics['cuda']
            or metrics['training_seconds'] <= 0 or metrics['train_peak_torch_mib'] <= 0
            or metrics['candidate']['sha256'] != digest(stage / 'best.pt')
            or metrics['baseline']['sha256'] != BASELINE_SHA):
        raise ValueError('GPU or checkpoint verification failed')
    for name in ('baseline', 'candidate'):
        record = metrics[name]
        if (record['device'] != '0' or record['person_class'] != 0
                or record['classes'] != (80 if name == 'baseline' else 1)
                or record['inference']['frames'] != audit['splits']['val']['images']
                or record['inference']['peak_torch_allocated_mib'] <= 0):
            raise ValueError('Expected GPU person detection')
        for key in ('precision', 'recall', 'mAP50', 'mAP50-95'):
            if not 0 <= metrics[name]['validation'][key] <= 1:
                raise ValueError('Invalid validation metrics')


def verify_smoke(smoke, metrics, cfg):
    gpu = smoke['hardware']
    if (smoke['device'] != 'cuda:0' or smoke['matmul'] != [[7, 10], [15, 22]]
            or not gpu['name'] or not cfg['min_free_vram_mib'] <= gpu['free_mib'] <= gpu['total_mib']
            or gpu != metrics['hardware'] or not smoke['cuda'] or smoke['cuda'] != metrics['cuda']
            or not smoke['torch'] or any(metrics[k]['torch'] != smoke['torch'] for k in ('baseline', 'candidate'))):
        raise ValueError('Missing or inconsistent CUDA smoke test')


def collect(api, ref, run, cfg, read_api, console):
    target = ROOT / 'models/cp09' / run
    if target.exists():
        raise FileExistsError('Preserve previous artifacts')
    deadline = time.monotonic() + cfg['timeout_seconds'] + 900
    previous = None
    for _ in range(150):
        status = read_api(lambda: api.kernels_status(ref)).status.name
        if status not in ('NEW_SCRIPT', 'QUEUED', 'RUNNING'):
            break
        if time.monotonic() >= deadline:
            raise TimeoutError('Session exceeded monitoring budget')
        if status != previous:
            print(run, status, file=console, flush=True)
        previous = status
        time.sleep(60)
    else:
        raise TimeoutError('Session still pending')
    pattern = r'\A(?:' + '|'.join(map(re.escape, OUTPUT)) + r')\Z'
    if status != 'COMPLETE':
        print(run, 'incomplete, checking for recoverable outputs', file=console, flush=True)
        pattern = r'\A(?:gpu-smoke\.json|fit/(?:args\.yaml|results\.csv|weights/(?:best|last|epoch\d+)\.pt))\Z'

    def pull():
        # Each retry has a new destination. Never overwrite a prior artifact or log.
        stage = ROOT / '.cache/cp09/downloads' / run / uuid4().hex
        stage.mkdir(parents=True)
        if status != 'COMPLETE':
            (stage / 'fit/weights').mkdir(parents=True)
        api.kernels_output(ref, str(stage), file_pattern=pattern, quiet=True, page_size=100)
        return stage

    stage = read_api(pull)
    if status != 'COMPLETE':
        save_json(stage / 'partial.json', dict(run=run, verified=False, files={
            p.relative_to(stage).as_posix(): digest(p) for p in stage.rglob('*') if p.is_file()}))
        raise RuntimeError('Training session incomplete')
    verify_output(stage, run, cfg)
    ready = stage / 'verified'
    ready.mkdir()
    for name in OUTPUT:
        shutil.copyfile(stage / name, ready / name)
    verify_output(ready, run, cfg)
    target.parent.mkdir(parents=True, exist_ok=True)
    ready.rename(target)
    print(run, 'verified model SHA-256', digest(target / 'best.pt'), file=console)


def dispatch(api, args, remaining, read_api, console):
    cfg = load_json(ROOT / 'configs/cp09.json')
    owner = os.environ['KAGGLE_USERNAME']
    if args == ['submit']:
        from kagglesdk.kernels.types.kernels_api_service import ApiSaveKernelRequest
        if remaining < cfg['timeout_seconds']:
            raise RuntimeError('Insufficient quota for configured budget')
        run = 'cp09-' + uuid4().hex[:12]
        request = make_request(ApiSaveKernelRequest(), owner, run, cfg['timeout_seconds'])
        receipt = ROOT / '.cache/cp09/submissions' / run
        receipt.mkdir(parents=True)
        save_json(receipt / 'intent.json', dict(run=run, requested_seconds=cfg['timeout_seconds']))
        print('Submitting private GPU job', run, file=console, flush=True)
        # A lost response may have started a paid/quota-consuming session. Never replay a push.
        with api.build_kaggle_client() as client:
            result = client.kernels.kernels_api_client.save_kernel(request)
        if result.error or result.version_number < 1:
            raise RuntimeError('Job submission rejected')
        version = result.version_number
        save_json(receipt / 'accepted.json', dict(run=run, version=version))
    elif (len(args) == 3 and args[0] in ('status', 'collect') and RUN_ID.fullmatch(args[1])
          and args[2].isdigit() and int(args[2]) > 0):
        run, version = args[1], int(args[2])
        if args[0] == 'status':
            return report_status(api, owner, run, version, cfg, read_api, console)
    else:
        raise ValueError('Unexpected action')
    print('Monitoring', run, 'version', version, file=console, flush=True)
    collect(api, f'{owner}/{run}/{version}', run, cfg, read_api, console)
