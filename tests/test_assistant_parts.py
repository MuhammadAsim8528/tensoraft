"""Contract tests for server-owned in-chat design previews."""
import copy
from fastapi.testclient import TestClient
from modelbuilder import api

def test_preview_is_revision_bound_read_only_and_deterministic(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DATA", tmp_path)
    monkeypatch.setattr(api, "DB", tmp_path / "state.db")
    with TestClient(api.app) as c:
        p = c.post("/api/projects", json={"title": "Preview test"}).json()
        pid = p["id"]
        url = f"/api/projects/{pid}/assistant/design-preview"
        request = {"expected_revision": 1, "candidate": {
            "method": "scratch", "width": 64, "heads": 4, "layers": 1, "epochs": 8}}
        baseline = c.get(f"/api/projects/{pid}/revisions").json()
        health = c.get("/api/health").json()["run_counts"]
        response = c.post(url, json=request)
        assert response.status_code == 200, response.text
        part = response.json()
        assert part["kind"] == "model_design_preview"
        assert part["status"] == "draft" and part["origin"] == "deterministic_server"
        assert part["evidence"] == "estimate" and part["allowed_action_ids"] == []
        assert part["base_revision"] == 1 and part["project_id"] == pid
        assert part["payload"]["dataset_policy"] == "optional_fixture"
        assert part["payload"]["changes"] == [
            {"path": ["width"], "operation": "replace", "before": 32, "after": 64}]
        assert part["payload"]["estimated_max_parameters"] > 0
        assert c.post(url, json=request).json() == part
        assert c.get(f"/api/projects/{pid}/revisions").json() == baseline
        assert c.get("/api/health").json()["run_counts"] == health
        assert c.get(f"/api/projects/{pid}/runs").json() == []
        assert c.post(url, json={**request, "expected_revision": 2}).status_code == 409
        bad = copy.deepcopy(request); bad["candidate"]["width"] = 999
        assert c.post(url, json=bad).status_code == 422
        bad = copy.deepcopy(request); bad["candidate"]["tool"] = "shell"
        assert c.post(url, json=bad).status_code == 422
        assert c.post(url, json={"expected_revision": 1, "candidate": {}}).status_code == 422

def test_preview_preserves_options_and_flags_dataset_detachment(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "DATA", tmp_path)
    monkeypatch.setattr(api, "DB", tmp_path / "state.db")
    with TestClient(api.app) as c:
        config = {"method": "scratch", "width": 16, "heads": 2, "layers": 2, "epochs": 1,
                  "encoder": {"sequence_length": 48, "pooling": "max",
                              "blocks": [{"activation": "relu"}, {"activation": "gelu", "ffn_multiplier": 4}]}}
        p = c.post("/api/projects", json={"title": "Dataset preview", "config": config}).json()
        pid = p["id"]
        csv = "text,label\n" + "\n".join(
            f"{label} example {word},{label}" for label in ("fruit", "vehicle")
            for word in "red blue green orange yellow violet brown black white silver gold pink".split())
        imported = c.post(f"/api/projects/{pid}/dataset",
                          json={"expected_revision": 1, "csv_text": csv})
        assert imported.status_code == 201, imported.text
        url = f"/api/projects/{pid}/assistant/design-preview"
        same = {k: v for k, v in config.items() if k != "encoder"}
        same["epochs"] = 2
        r = c.post(url, json={"expected_revision": 2, "candidate": same})
        assert r.status_code == 200, r.text
        assert r.json()["payload"]["candidate"]["encoder"]["sequence_length"] == 48
        assert r.json()["payload"]["candidate"]["encoder"]["blocks"][1]["ffn_multiplier"] == 4
        assert r.json()["payload"]["dataset_policy"] == "retain"
        lm = {**same, "method": "scratch_lm"}
        r = c.post(url, json={"expected_revision": 2, "candidate": lm})
        assert r.status_code == 200, r.text
        assert r.json()["payload"]["dataset_policy"] == "detach_required"
        assert "dataset_id" not in r.json()["payload"]["candidate"]
        assert c.get(f"/api/projects/{pid}/dataset").json()["format"] == "classification"
        assert c.get(f"/api/projects/{pid}/revisions").json()[0]["revision"] == 2
