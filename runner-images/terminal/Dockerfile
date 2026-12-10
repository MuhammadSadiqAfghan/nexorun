hereFROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive \
    HOME=/home/nexorun \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8
RUN apt-get update && apt-get install -y --no-install-recommends \
    bash ca-certificates curl wget git jq nano vim-tiny procps htop \
    iproute2 iputils-ping net-tools dnsutils tree less file zip unzip \
    python3 python3-pip python3-venv python-is-python3 build-essential pkg-config \
    nodejs npm php-cli composer ruby-full golang-go cargo rustc openjdk-21-jdk-headless \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 nexorun \
    && useradd --uid 10001 --gid 10001 --create-home --shell /bin/bash nexorun \
    && mkdir -p /workspace /home/nexorun/.local/bin /home/nexorun/.cache \
    && chown -R 10001:10001 /workspace /home/nexorun
USER 10001:10001
WORKDIR /workspace
CMD ["sleep", "infinity"]
