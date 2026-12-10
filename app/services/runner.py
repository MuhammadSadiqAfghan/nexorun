import re, uuid, shutil, subprocess, json
from pathlib import Path
import docker
from docker.errors import NotFound, ImageNotFound
from app.core.config import settings
from app.services.github import DATA_ROOT
from app.core.security import decrypt_secret

RUNTIMES = {
 "terminal": {"image":"nexorun-terminal:local", "command":"sleep infinity", "port":8000},
 "python": {"image":"python:3.12-slim", "command":"python main.py", "port":8000},
 "node": {"image":"node:22-bookworm-slim", "command":"npm start", "port":3000},
 "bun": {"image":"oven/bun:1", "command":"bun run start", "port":3000},
 "php": {"image":"php:8.3-cli", "command":"php -S 0.0.0.0:8080 -t .", "port":8080},
 "go": {"image":"golang:1.23-bookworm", "command":"go run .", "port":8080},
 "ruby": {"image":"ruby:3.3-slim", "command":"bundle exec ruby app.rb", "port":3000},
 "java": {"image":"maven:3.9-eclipse-temurin-21", "command":"mvn -q -DskipTests package && java -jar target/*.jar", "port":8080},
 "gradle": {"image":"gradle:8.10-jdk21", "command":"gradle --no-daemon build && java -jar build/libs/*.jar", "port":8080},
 "rust": {"image":"rust:1.83-slim", "command":"cargo run --release", "port":8080},
 "dotnet": {"image":"mcr.microsoft.com/dotnet/sdk:8.0", "command":"dotnet run --urls http://0.0.0.0:8080", "port":8080},
 "static": {"image":"python:3.12-slim", "command":"python -m http.server 8000 --bind 0.0.0.0", "port":8000},
}

def docker_client(): return docker.from_env()

def slugify(value: str) -> str:
    result = re.sub(r"[^a-z0-9-]+", "-", value.lower()).strip("-")[:48]
    return result or f"project-{uuid.uuid4().hex[:8]}"

def project_network_name(project_id: int) -> str:
    return f"{settings.project_network}-{project_id}"

def ensure_project_network(project_id: int, attach_proxy: bool = True):
    client = docker_client()
    name=project_network_name(project_id)
    try: network=client.networks.get(name)
    except NotFound: network=client.networks.create(name,driver="bridge",check_duplicate=True,labels={"nexorun.project_id":str(project_id)})
    # Only web projects attach the reverse proxy. Shell workspaces have no ingress.
    if attach_proxy:
        proxies=client.containers.list(filters={"label":"com.docker.compose.service=traefik"})
        if not proxies: raise RuntimeError("Traefik container is not running. Start the full Docker Compose stack first.")
        try: network.connect(proxies[0],aliases=["traefik"])
        except docker.errors.APIError as exc:
            if "already exists" not in str(exc).lower(): raise
    return name

def _labels(project):
    labels={"nexorun.project_id":str(project.id),"nexorun.user_id":str(project.user_id)}
    # A shell workspace has no HTTP service and must never receive a public route.
    if project.runtime != "terminal":
        router=f"nexorun-{project.id}"
        host=f"{project.slug}.{settings.public_base_domain}"
        labels.update({
          "traefik.enable":"true", "traefik.docker.network":project_network_name(project.id),
          f"traefik.http.routers.{router}.rule":f"Host(`{host}`)",
          f"traefik.http.routers.{router}.entrypoints":"websecure",
          f"traefik.http.routers.{router}.tls.certresolver":"le",
          f"traefik.http.services.{router}.loadbalancer.server.port":str(project.app_port),
        })
    return labels

def start_project_container(project):
    if project.runtime not in RUNTIMES: raise ValueError("Unsupported runtime")
    source = DATA_ROOT / str(project.id)
    if not source.exists(): raise ValueError("Project source not found. Import a GitHub repository first.")
    if project.disk_mb > settings.default_disk_mb * 16: raise ValueError("Disk quota exceeds platform limit")
    network_name=ensure_project_network(project.id, attach_proxy=(project.runtime != "terminal"))
    client = docker_client()
    spec = RUNTIMES[project.runtime]
    try: client.images.get(spec["image"])
    except ImageNotFound: client.images.pull(spec["image"])
    # Workloads execute as an unprivileged UID. The project directory is writable only to that UID.
    for path in [source, *source.rglob("*")]:
        if path.is_symlink(): continue
        try: path.chown(10001, 10001, follow_symlinks=False)
        except (AttributeError, PermissionError, OSError):
            try: path.chmod(0o777 if path.is_dir() else 0o666)
            except OSError: pass
    name = f"nexorun-{project.id}-{uuid.uuid4().hex[:6]}"
    source_files={x.name for x in source.iterdir()}
    install_prefix=""
    if project.runtime=="python" and ("requirements.txt" in source_files or "pyproject.toml" in source_files):
        install_prefix="python -m pip install --user --disable-pip-version-check -r requirements.txt && " if "requirements.txt" in source_files else "python -m pip install --user --disable-pip-version-check . && "
    elif project.runtime=="node" and "package.json" in source_files:
        install_prefix=("npm ci --no-audit --no-fund && " if "package-lock.json" in source_files else "npm install --no-audit --no-fund && ")
    elif project.runtime=="php" and "composer.json" in source_files:
        install_prefix="php -r \"copy(\'https://getcomposer.org/installer\', \'/tmp/composer-setup.php\');\" && php /tmp/composer-setup.php --install-dir=/workspace/.nexorun-home --filename=composer && /workspace/.nexorun-home/composer install --no-interaction --no-dev && "
    elif project.runtime=="go" and "go.mod" in source_files:
        install_prefix="go mod download && "
    elif project.runtime=="bun" and ("bun.lock" in source_files or "bun.lockb" in source_files or "package.json" in source_files):
        install_prefix="bun install --no-save && "
    elif project.runtime=="ruby" and "Gemfile" in source_files:
        install_prefix="bundle install && "
    elif project.runtime=="rust" and "Cargo.toml" in source_files:
        install_prefix="cargo build --release && "
    elif project.runtime=="gradle" and ("build.gradle" in source_files or "build.gradle.kts" in source_files):
        install_prefix="gradle --no-daemon build && "
    # Build a shell prelude for per-project package caches and user-level installs.
    prelude="export HOME=/workspace/.nexorun-home; export PATH=$HOME/.local/bin:$PATH; mkdir -p \"$HOME\"; "
    command=prelude+install_prefix+project.start_command
    env={
      "HOME":"/workspace/.nexorun-home",
      "PATH":"/workspace/.nexorun-home/.local/bin:/workspace/.nexorun-home/.cargo/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
      "BUNDLE_PATH":"/workspace/.nexorun-home/.bundle",
      "BUNDLE_APP_CONFIG":"/workspace/.nexorun-home/.bundle/config",
      "CARGO_HOME":"/workspace/.nexorun-home/.cargo",
      "GOPATH":"/workspace/.nexorun-home/go",
      "GOCACHE":"/workspace/.nexorun-home/.cache/go-build",
      "MAVEN_CONFIG":"/workspace/.nexorun-home/.m2",
      "GRADLE_USER_HOME":"/workspace/.nexorun-home/.gradle",
      "DOTNET_CLI_HOME":"/workspace/.nexorun-home/.dotnet",
      "NUGET_PACKAGES":"/workspace/.nexorun-home/.nuget/packages",
      "COMPOSER_HOME":"/workspace/.nexorun-home/.composer",
      "PIP_CACHE_DIR":"/workspace/.nexorun-home/.cache/pip",
      "npm_config_cache":"/workspace/.nexorun-home/.cache/npm",
    }
    if project.encrypted_env:
        env.update(json.loads(decrypt_secret(project.encrypted_env)))
    container = client.containers.run(
      spec["image"], command=["/bin/sh","-lc",command],
      name=name, detach=True, tty=False, working_dir="/workspace",
      user="10001:10001", environment=env, volumes={str(source):{"bind":"/workspace","mode":"rw"}},
      network=network_name, labels=_labels(project),
      mem_limit=f"{project.memory_mb}m", nano_cpus=int(project.cpu_limit*1_000_000_000),
      pids_limit=128, cap_drop=["ALL"], security_opt=["no-new-privileges:true"],
      read_only=True, tmpfs={"/tmp":"rw,nosuid,size=128m"},
      shm_size="32m", init=True, restart_policy={"Name":"unless-stopped"},
      log_config=docker.types.LogConfig(type="json-file", config={"max-size":"5m","max-file":"2"}),
    )
    return container

def remove_project_network(project_id: int):
    client=docker_client()
    try:
        network=client.networks.get(project_network_name(project_id))
    except NotFound:
        return
    # The shared reverse proxy is attached only for ingress. Disconnect it before
    # deleting this project's otherwise isolated network.
    for proxy in client.containers.list(filters={"label":"com.docker.compose.service=traefik"}):
        try: network.disconnect(proxy,force=True)
        except docker.errors.APIError: pass
    try: network.remove()
    except docker.errors.APIError: pass

def stop_project_container(container_id: str, project_id: int | None = None):
    client=docker_client()
    if container_id:
        try:
            c=client.containers.get(container_id)
            project_id=project_id or int(c.labels.get("nexorun.project_id",0) or 0)
            c.stop(timeout=10)
            c.remove(force=True)
        except NotFound:
            pass
    if project_id:
        remove_project_network(project_id)


def remove_project_source(project_id: int):
    remove_project_network(project_id)
    shutil.rmtree(DATA_ROOT / str(project_id), ignore_errors=True)

def project_logs(container_id: str, tail: int = 200) -> str:
    if not container_id: return "No container is running."
    try:
        c=docker_client().containers.get(container_id)
        return c.logs(tail=max(1,min(tail,1000)), timestamps=True).decode(errors="replace")
    except NotFound: return "Container not found."

def container_stats(container_id: str) -> dict:
    c = docker_client().containers.get(container_id)
    s = c.stats(stream=False)
    cpu = s.get("cpu_stats",{}); precpu=s.get("precpu_stats",{})
    cpu_delta=cpu.get("cpu_usage",{}).get("total_usage",0)-precpu.get("cpu_usage",{}).get("total_usage",0)
    sys_delta=cpu.get("system_cpu_usage",0)-precpu.get("system_cpu_usage",0)
    online=cpu.get("online_cpus") or len(cpu.get("cpu_usage",{}).get("percpu_usage",[]) or [1])
    cpu_percent=(cpu_delta/sys_delta*online*100) if sys_delta>0 and cpu_delta>0 else 0.0
    mem=s.get("memory_stats",{}).get("usage",0)/1024/1024
    networks=s.get("networks",{}).values()
    rx=sum(n.get("rx_bytes",0) for n in networks); tx=sum(n.get("tx_bytes",0) for n in networks)
    return {"cpu_percent":max(0,min(cpu_percent,online*100)),"memory_mb":mem,"network_rx_bytes":rx,"network_tx_bytes":tx}

def open_terminal_exec(container_id: str, width: int = 120, height: int = 32):
    """Open an interactive PTY inside a single project's container."""
    c = docker_client().containers.get(container_id)
    try:
        exec_info = c.client.api.exec_create(
            c.id, cmd=["/bin/bash"], stdin=True, stdout=True, stderr=True, tty=True,
            user="10001:10001", workdir="/workspace", environment={"TERM":"xterm-256color"},
        )
    except docker.errors.APIError:
        exec_info = c.client.api.exec_create(
            c.id, cmd=["/bin/sh"], stdin=True, stdout=True, stderr=True, tty=True,
            user="10001:10001", workdir="/workspace", environment={"TERM":"xterm-256color"},
        )
    c.client.api.exec_resize(exec_info["Id"], height=max(10,min(height,100)), width=max(40,min(width,300)))
    sock = c.client.api.exec_start(exec_info["Id"], detach=False, tty=True, socket=True)
    return {"socket":sock,"exec_id":exec_info["Id"],"client":c.client}


def is_container_running(container_id: str) -> bool:
    if not container_id: return False
    try:
        return docker_client().containers.get(container_id).status == "running"
    except NotFound:
        return False
