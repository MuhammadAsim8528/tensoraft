"""Capabilities reported by the running local backend, not guessed from UI."""
import importlib.util, shutil, platform, sys
import torch

def capabilities(root):
    cuda=torch.cuda.is_available()
    devices=[{"name":torch.cuda.get_device_name(i),"memory_bytes":torch.cuda.get_device_properties(i).total_memory} for i in range(torch.cuda.device_count())] if cuda else []
    disk=shutil.disk_usage(root)
    return {"local":{"state":"available","execution":"CPU","system":platform.system(),"python":sys.version.split()[0],"torch":torch.__version__,"cuda_detected":cuda,"devices":devices,"disk_free_bytes":disk.free,"disk_total_bytes":disk.total,"pretrained_dependencies":all(importlib.util.find_spec(n) is not None for n in ("transformers","huggingface_hub"))},"providers":[
        {"id":"colab","name":"Google Colab","state":"not_connected","mode":"notebook_export","url":"https://colab.research.google.com/","docs":"https://developers.google.com/colab/api/reference/rest","detail":"Download and open a notebook. Direct OAuth runtime access requires an enabled Google Cloud project, registered OAuth client and consent; not implemented."},
        {"id":"kaggle","name":"Kaggle","state":"not_connected","mode":"notebook_export","url":"https://www.kaggle.com/code","docs":"https://www.kaggle.com/docs/notebooks","detail":"Import a notebook for permitted personal research. No automated account connection or commercial workload dispatch."},
        {"id":"molab","name":"MoLab","state":"not_connected","mode":"convert_notebook","url":"https://molab.marimo.io/","docs":"https://docs.marimo.io/guides/molab/","detail":"Convert the exported .ipynb using marimo convert, then open the .py notebook. No remote dispatch or automatic sync."},
        {"id":"managed","name":"Managed GPU","state":"not_configured","mode":"unavailable","detail":"No production provider connected. No paid jobs can launch."}]}
