"""Entry point embedded into the generated private Kaggle script. No account information."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def launch(run, files):
    destination = Path.cwd()
    if destination.as_posix() != '/kaggle/working':
        raise RuntimeError('Hosted Kaggle session required')
    with tempfile.TemporaryDirectory(prefix='cp09-') as temp:
        root = Path(temp)
        for name, code in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open('x', encoding='utf-8') as stream:
                stream.write(code)
        # Load the native CUDA stack before installing packages or downloading data.
        sys.path.insert(0, str(root))
        from training.job import run_job
        run_job(run, destination, install_packages)


def install_packages(root):
    # Keep extra dependencies private to this session.
    packages = root / 'packages'
    subprocess.run([sys.executable, '-m', 'pip', 'install', '--disable-pip-version-check',
                    '--no-input', '--retries', '2', '--quiet', '--no-deps', '--target', str(packages),
                    'ultralytics==8.4.262', 'ultralytics-thop==2.2.7', 'ultralytics-platform==0.2.24',
                    'httpx2==2.18.2', 'httpcore2==2.18.2', 'truststore==0.10.5', 'h11==0.16.0',
                    'idna==3.22', 'anyio==4.16.0', 'nvidia-ml-py==13.620.70'],
                   check=True, timeout=420, cwd=root)
    sys.path.insert(0, str(packages))
    os.environ.update(YOLO_CONFIG_DIR=str(root / 'settings'), YOLO_AUTOINSTALL='false',
                      YOLO_OFFLINE='true', WANDB_DISABLED='true', MPLCONFIGDIR=str(root / 'mpl'))
