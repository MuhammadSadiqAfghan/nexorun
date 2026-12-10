import re, subprocess, os, shutil
from pathlib import Path
from app.core.config import settings
from app.core.security import encrypt_secret, decrypt_secret
from app.models.entities import GitHubConnection

DATA_ROOT = Path("/var/lib/nexorun/projects")
DATA_ROOT.mkdir(parents=True, exist_ok=True)

def validate_repo_url(url: str) -> tuple[str, str]:
    m = re.fullmatch(r"https://github\.com/([A-Za-z0-9_.-]{1,100})/([A-Za-z0-9_.-]{1,100})(?:\.git)?/?", url.strip())
    if not m:
        raise ValueError("Only a canonical https://github.com/owner/repository URL is accepted")
    return m.group(1), m.group(2).removesuffix(".git")

def connection_token(db, user_id: int) -> str | None:
    row = db.query(GitHubConnection).filter_by(user_id=user_id).first()
    return decrypt_secret(row.encrypted_token) if row else None

def clone_repo(project_id: int, url: str, branch: str, token: str | None = None) -> Path:
    """Clone into a temporary sibling and swap only after a successful checkout."""
    validate_repo_url(url)
    if not re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", branch) or branch.startswith("-") or ".." in branch:
        raise ValueError("Invalid Git branch")
    target = DATA_ROOT / str(project_id)
    temporary = DATA_ROOT / f".{project_id}.clone-{os.urandom(5).hex()}"
    backup = DATA_ROOT / f".{project_id}.backup-{os.urandom(5).hex()}"
    temporary.mkdir(parents=True, mode=0o770)
    env = os.environ.copy()
    env.update({"GIT_TERMINAL_PROMPT":"0", "GIT_CONFIG_NOSYSTEM":"1", "GIT_CONFIG_GLOBAL":"/dev/null",
                "GIT_LFS_SKIP_SMUDGE":"1", "GIT_OPTIONAL_LOCKS":"0"})
    cmd = ["git", "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=never"]
    if token:
        import base64
        auth = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        # Keep OAuth credentials out of the process argument list.
        env["GIT_CONFIG_COUNT"] = "1"
        env["GIT_CONFIG_KEY_0"] = "http.https://github.com/.extraheader"
        env["GIT_CONFIG_VALUE_0"] = f"AUTHORIZATION: basic {auth}"
    cmd += ["clone", "--depth", "1", "--single-branch", "--no-tags", "--branch", branch, url, str(temporary)]
    try:
        result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=240, check=False)
        if result.returncode != 0:
            raise RuntimeError((result.stderr or result.stdout or "git clone failed")[-1500:])
        # Do not follow repository-provided symlinks while preparing ownership/modes.
        for path in temporary.rglob("*"):
            if path.is_symlink():
                continue
            try:
                path.chmod(0o775 if path.is_dir() else 0o664)
            except OSError:
                pass
        if target.exists():
            os.replace(target, backup)
        os.replace(temporary, target)
        shutil.rmtree(backup, ignore_errors=True)
        return target
    except Exception:
        shutil.rmtree(temporary, ignore_errors=True)
        if backup.exists() and not target.exists():
            os.replace(backup, target)
        raise


def analyze_repository(project_id: int) -> dict:
    """Inspect a cloned repository and suggest a supported runtime and start command."""
    root = DATA_ROOT / str(project_id)
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError("Repository has not been imported")
    names = {item.name for item in root.iterdir()}
    result = {
        "root_files": sorted(names)[:100],
        "runtime": "python",
        "start_command": "python main.py",
        "port": 8000,
        "detected_files": [],
        "confidence": "low",
        "notes": [],
    }
    if "bun.lock" in names or "bun.lockb" in names:
        result.update({"runtime":"bun","start_command":"bun run start","port":3000,"confidence":"high","detected_files":[x for x in names if x in {"bun.lock","bun.lockb","package.json"}]})
    elif "package.json" in names:
        import json
        try:
            package = json.loads((root / "package.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            package = {}
        scripts = package.get("scripts") if isinstance(package, dict) else {}
        result.update({"runtime": "node", "start_command": "npm start", "port": 3000,
                       "confidence": "high", "detected_files": ["package.json"]})
        if isinstance(scripts, dict) and scripts.get("start"):
            result["start_command"] = "npm start"
        else:
            result["notes"].append("package.json does not declare scripts.start; set a valid command before deployment.")
    elif "composer.json" in names or any(x.endswith(".php") for x in names):
        result.update({"runtime": "php", "start_command": "php -S 0.0.0.0:8080 -t .", "port": 8080,
                       "confidence": "high", "detected_files": [x for x in names if x.endswith(".php")][:20]})
        if "composer.json" in names:
            result["detected_files"].append("composer.json")
    elif "go.mod" in names:
        result.update({"runtime": "go", "start_command": "go run .", "port": 8080,
                       "confidence": "high", "detected_files": ["go.mod"]})
    elif "Gemfile" in names:
        result.update({"runtime": "ruby", "start_command": "bundle exec ruby app.rb", "port": 3000,
                       "confidence": "high", "detected_files": ["Gemfile"]})
    elif "pom.xml" in names:
        result.update({"runtime": "java", "start_command": "mvn -q -DskipTests package && java -jar target/*.jar", "port": 8080,
                       "confidence": "high", "detected_files": [x for x in names if x in {"pom.xml", "mvnw"}]})
    elif "build.gradle" in names or "build.gradle.kts" in names or "gradlew" in names:
        result.update({"runtime": "gradle", "start_command": "gradle --no-daemon build && java -jar build/libs/*.jar", "port": 8080,
                       "confidence": "high", "detected_files": [x for x in names if x in {"build.gradle", "build.gradle.kts", "gradlew"}]})
    elif "Cargo.toml" in names:
        result.update({"runtime": "rust", "start_command": "cargo run --release", "port": 8080,
                       "confidence": "high", "detected_files": ["Cargo.toml"]})
    elif any(x.endswith(".csproj") or x.endswith(".sln") for x in names):
        result.update({"runtime": "dotnet", "start_command": "dotnet run --urls http://0.0.0.0:8080", "port": 8080,
                       "confidence": "high", "detected_files": [x for x in names if x.endswith((".csproj", ".sln"))][:20]})
    elif any(x in names for x in ("requirements.txt", "pyproject.toml", "Pipfile", "main.py", "app.py", "manage.py")):
        command = "python main.py" if "main.py" in names else "python app.py" if "app.py" in names else "python manage.py runserver 0.0.0.0:8000" if "manage.py" in names else "python -m uvicorn main:app --host 0.0.0.0 --port 8000"
        result.update({"runtime": "python", "start_command": command, "port": 8000,
                       "confidence": "high", "detected_files": [x for x in names if x in {"requirements.txt", "pyproject.toml", "Pipfile", "main.py", "app.py", "manage.py"}]})
    elif "index.html" in names and not any(x in names for x in ("package.json", "requirements.txt", "pyproject.toml", "go.mod", "Gemfile", "Cargo.toml")):
        result.update({"runtime":"static","start_command":"python -m http.server 8000 --bind 0.0.0.0","port":8000,"confidence":"high","detected_files":["index.html"]})
    if "Dockerfile" in names:
        result["notes"].append("Dockerfile detected. Arbitrary Dockerfile builds are not enabled by this runner; choose a supported runtime or configure a trusted build service.")
    if not result["detected_files"]:
        result["notes"].append("No supported project manifest found. Choose a runtime and provide a start command.")
    return result
