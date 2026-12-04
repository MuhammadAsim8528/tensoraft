"""Portable training notebook using the exact same versioned training engines."""
import hashlib
from .families import canonical_config,family

def build_notebook(config,revision,digest,source_dir):
    cfg=canonical_config({k:v for k,v in config.items() if k!="dataset_id"})
    method=cfg.get("method","scratch"); spec=family(cfg)
    if spec["requires_dataset"] and not digest:
        raise ValueError("Import a compatible dataset before exporting a notebook")
    files=["engine.py","encoder_spec.py","corpus.py" if method=="scratch_lm" else "datasets.py"]
    if method=="scratch_lm": files+=["families.py","language_model.py"]
    elif method=="pretrained_bert": files+=["pretrained.py","resources/apache-2.0.txt"]
    sources={name:(source_dir/name).read_text(encoding="utf-8") for name in files}
    hashes={name:hashlib.sha256(text.encode("utf-8")).hexdigest() for name,text in sources.items()}
    dependencies=["safetensors"]
    if method!="scratch":
        dependencies+=(source_dir.parent/"requirements-pretrained.txt").read_text(encoding="utf-8").splitlines()
        if method=="scratch_lm": dependencies+=["pydantic>=2,<3"]
    cells=[]
    def markdown(text): cells.append({"cell_type":"markdown","metadata":{},"source":text.splitlines(True)})
    def code(text): cells.append({"cell_type":"code","metadata":{},"execution_count":None,"outputs":[],"source":text.splitlines(True)})
    markdown("# Tensoraft / "+spec["name"]+" training notebook\n\nModel revision "+str(revision)+". Run only on a permitted notebook environment. No account connection or paid resource is provisioned. The notebook uses the same engine source as Tensoraft. Review the code and dependencies before running. The source and dataset digest are pinned, but the result is user-run and not server-attested. GPU execution is available in code but must be verified on your runtime.")
    code("""import importlib.metadata as md, importlib.util, subprocess, sys
from pathlib import Path
import os, json, hashlib, uuid, tempfile, zipfile, importlib
if importlib.util.find_spec("torch") is None:
    raise RuntimeError("Install a compatible PyTorch build for your runtime before continuing.")
import torch
REQUIREMENTS = """+repr(dependencies)+"""
needed = []
for requirement in REQUIREMENTS:
    name = requirement.split("==")[0].split(">=")[0]
    try:
        version = md.version(name)
        valid = ("==" not in requirement or version == requirement.split("==")[1]) and (name != "pydantic" or version.split(".")[0] == "2")
    except md.PackageNotFoundError:
        valid = False
    if not valid: needed.append(requirement)
if needed:
    print("Installing notebook dependencies:", needed)
    subprocess.check_call([sys.executable, "-m", "pip", "install", *needed])
    print("If previously imported libraries conflict, restart the runtime before training.")
print("Available accelerator:", torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU")
""")
    markdown("## Materialize the reviewed training source\nThe embedded source is written into a new temporary package, not over your existing files. Source hashes are checked before import.")
    code("SOURCES = "+repr(sources)+"\nSOURCE_HASHES = "+repr(hashes)+"""
source_temp = tempfile.TemporaryDirectory(prefix="tensoraft-source-")
package_dir = Path(source_temp.name)
package_name = "tensoraft_portable_" + uuid.uuid4().hex
(package_dir / "__init__.py").write_text("", encoding="utf-8")
for name, text in SOURCES.items():
    raw = text.encode("utf-8")
    if hashlib.sha256(raw).hexdigest() != SOURCE_HASHES[name]:
        raise ValueError("Training source checksum mismatch")
    target = package_dir / name
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(raw)
package_spec = importlib.util.spec_from_file_location(package_name, package_dir / "__init__.py", submodule_search_locations=[str(package_dir)])
package = importlib.util.module_from_spec(package_spec)
sys.modules[package_name] = package
package_spec.loader.exec_module(package)
engine = importlib.import_module(package_name + ".engine")
""")
    markdown("## Configure data and execution\nUpload the exact original dataset yourself. No raw private data or credentials are embedded. The canonical dataset digest must match. Select a GPU runtime if desired, then confirm DEVICE below. The BERT route downloads only the pinned public base checkpoint if it is not cached.")
    code("CONFIG = "+repr(cfg)+"\nEXPECTED_DIGEST = "+repr(digest)+"\nREVISION = "+repr(revision)+"\nMETHOD = "+repr(method)+"\nDATASET_PATH = "+repr("corpus.txt" if method=="scratch_lm" else "dataset.csv")+"""
DEVICE = "cuda" if torch.cuda.is_available() else "cpu"
HF_CACHE = Path(os.environ.get("TENSORAFT_HF_CACHE", "tensoraft-hf-cache"))
engine.validate_device(DEVICE)
print("Execution device:", DEVICE)
dataset = None
if EXPECTED_DIGEST:
    parser = importlib.import_module(package_name + (".corpus" if METHOD == "scratch_lm" else ".datasets"))
    prepare = parser.prepare_corpus if METHOD == "scratch_lm" else parser.prepare
    dataset, raw, actual_digest = prepare(Path(DATASET_PATH).read_text(encoding="utf-8-sig"))
    if actual_digest != EXPECTED_DIGEST:
        raise ValueError("Dataset differs from the pinned project revision")
""")
    markdown("## Train and independently reload\nThe following cell starts training. It is a bounded model, not a general-purpose assistant. Training runs only when you execute this cell. The reload uses CPU even when training uses CUDA.")
    code("""out = Path("tensoraft-result-" + uuid.uuid4().hex)
progress = lambda item: print(json.dumps(item))
if METHOD == "scratch_lm":
    lm = importlib.import_module(package_name + ".language_model")
    metrics = lm.train_lm(out, CONFIG, dataset, progress=progress, device=DEVICE)
    reload_check = lm.generate_lm(out, "test input", max_new_tokens=8)
elif METHOD == "pretrained_bert":
    bert = importlib.import_module(package_name + ".pretrained")
    metrics = bert.train_pretrained(out, CONFIG, dataset, HF_CACHE, progress=progress, device=DEVICE)
    reload_check = bert.predict_pretrained(out, "test input")
else:
    metrics = engine.train(out, CONFIG, progress=progress, dataset=dataset, device=DEVICE)
    reload_check = engine.predict(out, "test input")
print(json.dumps(metrics["test"], indent=2))
print("Reload check:", reload_check)
""")
    markdown("## Package the result\nThis archive contains the verified model files, a runtime-reported provenance record and the pinned training source. It does not contain raw training documents. Models may memorize data. Automatic result synchronization and production trust verification are not implemented.")
    code("""manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
provenance = {"schema_version": 1, "trust": "user_runner_reported", "revision": REVISION, "config": CONFIG, "dataset_digest": EXPECTED_DIGEST, "source_sha256": SOURCE_HASHES, "device": DEVICE, "python": sys.version.split()[0], "torch": torch.__version__, "dependencies": {r.split("==")[0].split(">=")[0]: md.version(r.split("==")[0].split(">=")[0]) for r in REQUIREMENTS}}
archive = str(out) + ".zip"
with zipfile.ZipFile(archive, "x", zipfile.ZIP_DEFLATED) as z:
    for name, digest in manifest["sha256"].items():
        if Path(name).name != name or engine.sha(out / name) != digest:
            raise ValueError("Model file checksum mismatch")
        z.write(out / name, name)
    z.write(out / "manifest.json", "manifest.json")
    z.writestr("notebook-provenance.json", json.dumps(provenance, indent=2))
    z.writestr("requirements-ml.txt", "\\n".join(REQUIREMENTS) + "\\n")
    for name, source in SOURCES.items():
        z.writestr("training-source/" + name, source)
    if METHOD == "scratch":
        z.writestr("engine.py", SOURCES["engine.py"])
        z.writestr("encoder_spec.py", SOURCES["encoder_spec.py"])
    z.writestr("README.txt", "Tensoraft portable model. Review metrics.json and notebook-provenance.json. Install compatible PyTorch and requirements-ml.txt. Training source is embedded. Scratch classifier: engine.predict('.', text). BERT: AutoModelForSequenceClassification + AutoTokenizer, use metrics.json bert.sequence_length. GPT2: GPT2LMHeadModel + tokenizers.Tokenizer, see recipe.json and config.json. SafeTensors only; local_files_only=True for HF reload. No raw dataset included. User-run provenance is not proof of training.")
print("Download result archive:", archive)
""")
    return {"nbformat":4,"nbformat_minor":4,"metadata":{"kernelspec":{"display_name":"Python 3","language":"python","name":"python3"},"language_info":{"name":"python"},"tensoraft":{"revision":revision,"method":method,"source_sha256":hashes}},"cells":cells}
