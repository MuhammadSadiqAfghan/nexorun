import json
from app.services import github

def test_repository_runtime_detection_python(tmp_path, monkeypatch):
    monkeypatch.setattr(github, "DATA_ROOT", tmp_path)
    root=tmp_path/"12";root.mkdir()
    (root/"requirements.txt").write_text("fastapi\n")
    (root/"main.py").write_text("app = None\n")
    result=github.analyze_repository(12)
    assert result["runtime"]=="python"
    assert result["start_command"]=="python main.py"
    assert result["port"]==8000

def test_repository_runtime_detection_node(tmp_path, monkeypatch):
    monkeypatch.setattr(github, "DATA_ROOT", tmp_path)
    root=tmp_path/"22";root.mkdir()
    (root/"package.json").write_text(json.dumps({"scripts":{"start":"node server.js"}}))
    result=github.analyze_repository(22)
    assert result["runtime"]=="node"
    assert result["start_command"]=="npm start"

def test_repository_analysis_requires_import(tmp_path, monkeypatch):
    monkeypatch.setattr(github, "DATA_ROOT", tmp_path)
    try:
        github.analyze_repository(999)
    except FileNotFoundError:
        pass
    else:
        raise AssertionError("expected missing repository error")
