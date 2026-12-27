"""Private, version-pinned Kaggle submission and bounded collection."""
import json
import os
import re
import shutil
import time
from uuid import uuid4

from training.job import FILES, assess, check_samples
from training.sources import BASELINE_SHA, ROOT, check, digest, load_json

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
    if any(token and token in code for token in (os.environ.get('KAGGLE_KEY'), 'KAGGLE_USERNAME',
                                                 'KAGGLE_API_TOKEN', 'kaggle.json', 'store_assistant/')):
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


def verify_output(stage, run, cfg):
    manifest = load_json(stage / 'manifest.json')
    lock = load_json(ROOT / 'configs/cp09-sources.json')
    if (manifest['run'] != run or manifest['config'] != cfg or set(manifest['files']) != set(FILES)
            or manifest['pretrained_sha256'] != BASELINE_SHA or manifest['synthetic'] is not True
            or any(manifest[k] != lock[k] for k in ('revision', 'source', 'license', 'attribution'))):
        raise ValueError('Run provenance mismatch')
    for name in FILES:
        check(stage / name, manifest['files'][name])
    check_samples(load_json(stage / 'samples.json'))
    audit = load_json(stage / 'audit.json')
    metrics = load_json(stage / 'metrics.json')
    if (set(audit['splits']) != {'train', 'val'} or audit['samples_sha256'] != digest(stage / 'samples.json')
            or metrics['curve'] != assess(stage / 'results.csv') or not metrics['cuda']
            or metrics['training_seconds'] <= 0 or metrics['train_peak_torch_mib'] <= 0
            or metrics['candidate']['sha256'] != digest(stage / 'best.pt')
            or metrics['baseline']['sha256'] != BASELINE_SHA):
        raise ValueError('GPU or checkpoint verification failed')
    for name in ('baseline', 'candidate'):
        if metrics[name]['device'] != '0' or metrics[name]['person_class'] != 0:
            raise ValueError('Expected GPU person detection')
        for key in ('precision', 'recall', 'mAP50', 'mAP50-95'):
            if not 0 <= metrics[name]['validation'][key] <= 1:
                raise ValueError('Invalid validation metrics')


def collect(api, ref, run, cfg, read_api, console):
    target = ROOT / 'models/cp09' / run
    if target.exists():
        raise FileExistsError('Preserve previous artifacts')
    deadline = time.monotonic() + cfg['timeout_seconds'] + 900
    previous = None
    for _ in range(150):
        status = read_api(lambda: api.kernels_status(ref)).status.name
        if status == 'COMPLETE':
            break
        if status not in ('NEW_SCRIPT', 'QUEUED', 'RUNNING') or time.monotonic() >= deadline:
            raise RuntimeError('Session failed or exceeded monitoring budget')
        if status != previous:
            print(run, status, file=console, flush=True)
        previous = status
        time.sleep(60)
    else:
        raise TimeoutError('Session still pending')
    pattern = r'\A(?:' + '|'.join(map(re.escape, OUTPUT)) + r')\Z'

    def pull():
        # Each retry has a new destination. Never overwrite a prior artifact or log.
        stage = ROOT / '.cache/cp09/downloads' / run / uuid4().hex
        stage.mkdir(parents=True)
        api.kernels_output(ref, str(stage), file_pattern=pattern, quiet=True)
        return stage

    stage = read_api(pull)
    verify_output(stage, run, cfg)
    target.mkdir(parents=True, exist_ok=False)
    for name in OUTPUT:
        shutil.copyfile(stage / name, target / name)
    verify_output(target, run, cfg)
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
        print('Submitting private GPU job', run, file=console, flush=True)
        # A lost response may have started a paid/quota-consuming session. Never replay a push.
        with api.build_kaggle_client() as client:
            result = client.kernels.kernels_api_client.save_kernel(request)
        if result.error or result.version_number < 1:
            raise RuntimeError('Job submission rejected')
        version = result.version_number
    elif len(args) == 3 and args[0] == 'collect' and RUN_ID.fullmatch(args[1]) and args[2].isdigit():
        run, version = args[1], int(args[2])
    else:
        raise ValueError('Unexpected action')
    print('Monitoring', run, 'version', version, file=console, flush=True)
    collect(api, f'{owner}/{run}/{version}', run, cfg, read_api, console)
