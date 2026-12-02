"""Portable, user-operated notebook, no credentials or raw private data embedded."""
import json
from pathlib import Path

def build_notebook(config,revision,digest,source_dir):
    if config.get("method","scratch")!="scratch":
        raise ValueError("Notebook export currently supports the scratch encoder")
    cfg={k:config[k] for k in ("width","heads","layers","epochs")}
    if "encoder" in config: cfg["encoder"]=config["encoder"]
    cells=[]
    def markdown(text): cells.append({"cell_type":"markdown","metadata":{},"source":text.splitlines(True)})
    def code(text): cells.append({"cell_type":"code","metadata":{},"execution_count":None,"outputs":[],"source":text.splitlines(True)})
    markdown("# Tensoraft / portable training notebook\n\nModel revision "+str(revision)+". Run only in a permitted notebook environment. No account connection is established. If using your own labeled data, upload the exact original CSV yourself; it is not embedded. Select an available GPU using your notebook's runtime settings. Results are not automatically synchronized.")
    code("import importlib.util, subprocess, sys\nif importlib.util.find_spec('safetensors') is None:\n    subprocess.check_call([sys.executable, '-m', 'pip', 'install', 'safetensors'])\nimport torch\nprint('Available accelerator:', torch.cuda.get_device_name(0) if torch.cuda.is_available() else 'CPU')\n")
    code((source_dir/"datasets.py").read_text(encoding="utf-8"))
    code((source_dir/"engine.py").read_text(encoding="utf-8"))
    markdown("## Configure your data\nFor custom data, change DATASET_PATH to the uploaded CSV path. The digest must match the project dataset. Review the execution device before training.")
    code("CONFIG = "+repr(cfg)+"\nEXPECTED_DIGEST = "+repr(digest)+"\nDATASET_PATH = 'dataset.csv'\nDEVICE = 'cuda' if torch.cuda.is_available() else 'cpu'\nprint('Execution device:', DEVICE)\n")
    code("dataset = None\nif EXPECTED_DIGEST:\n    dataset, raw, digest = prepare(Path(DATASET_PATH).read_text(encoding='utf-8-sig'))\n    if digest != EXPECTED_DIGEST:\n        raise ValueError('Dataset differs from the pinned project revision')\n")
    markdown("## Train and verify\nThis is a bounded classifier, not a general language model. Training is initiated only when you run this cell.")
    code("import uuid, shutil\nout = Path('tensoraft-result-' + uuid.uuid4().hex[:10])\nmetrics = train(out, CONFIG, progress=lambda item: print(item), dataset=dataset, device=DEVICE)\nprint(json.dumps(metrics['test'], indent=2))\nprint('Reload check:', predict(out, 'test input'))\narchive = shutil.make_archive(str(out), 'zip', out)\nprint('Download the result archive:', archive)\n")
    return {"nbformat":4,"nbformat_minor":4,"metadata":{"kernelspec":{"display_name":"Python 3","language":"python","name":"python3"},"language_info":{"name":"python"}},"cells":cells}
