# Model Builder — local alpha
Independent project, provisional name. Run from this directory:
```
python -m pytest -q
python -m uvicorn modelbuilder.api:app --host 127.0.0.1 --port 8765
```
Open http://127.0.0.1:8765. No paid compute. Existing PyTorch, SafeTensors, FastAPI, Uvicorn and pytest dependencies are reused. Local SQLite is a temporary development adapter, not the planned PostgreSQL production database. The local-only server is not authenticated and must not be exposed publicly. One CPU job at a time; 100 run cap; built-in synthetic classification only. The architecture editor updates supported config parameters; no LLM, external compute, arbitrary architecture, user uploads, durable scheduler, production auth or public hosting. The earlier G1 source/history remains in the separate downloadable Git bundle; this working tree adapts the tested approach rather than pretending to preserve that history.
