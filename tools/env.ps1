# Source this file in PowerShell before working on AI Store Assistant.
# All writable paths are on D: only.
$env:PIP_CONFIG_FILE = 'D:\CF\tools\pip.ini'
$env:PIP_CACHE_DIR = 'D:\CF\cache\pip'
$env:HF_HOME = 'D:\CF\cache\huggingface'
$env:TORCH_HOME = 'D:\CF\cache\torch'
$env:YOLO_CONFIG_DIR = 'D:\CF\cache\ultralytics'
$env:MPLCONFIGDIR = 'D:\CF\cache\matplotlib'
$env:XDG_CACHE_HOME = 'D:\CF\cache'
$env:PYTHONPYCACHEPREFIX = 'D:\CF\cache\pycache'
$env:PYTHONUTF8 = '1'
$env:TEMP = 'D:\CF\ai-store-assistant\.cache\tmp'
$env:TMP = $env:TEMP
$env:STORE_ASSISTANT_DATA_DIR = 'D:\CF\ai-store-assistant\data'
$env:STORE_ASSISTANT_CONFIG_DIR = 'D:\CF\ai-store-assistant\config'
$env:STORE_ASSISTANT_LOG_DIR = 'D:\CF\ai-store-assistant\logs'
New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
