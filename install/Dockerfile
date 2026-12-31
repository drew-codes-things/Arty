ARG ARTY_PYTHON_DIGEST
FROM docker.io/library/python:3.13-slim-trixie@${ARTY_PYTHON_DIGEST}

WORKDIR /opt/arty/current
COPY LICENSE NOTICE ./
COPY brain/*.py brain/system-prompt.md brain/safety-prompt.md brain/persona.example.md brain/brain.json brain/fail_case_seeds.json brain/crisis-examples.txt brain/
COPY mcp/*.py mcp/
COPY apps/start/ apps/start/
COPY apps/authorise/ apps/authorise/

ARG ARTY_PARTS=""
RUN set -eu; \
    packages=$(python3 -B -c 'import sys; sys.path.insert(0, "brain"); import setup_parts; print(*(package for name in sys.argv[1:] for package in setup_parts.named(name).packages[setup_parts.DEBIAN]))' $ARTY_PARTS); \
    if [ -n "$packages" ]; then \
      apt-get update; \
      apt-get install --yes --no-install-recommends $packages; \
      rm -rf /var/lib/apt/lists/*; \
    fi

RUN set -eu; \
    chmod -R u=rwX,go=rX /opt/arty; \
    groupadd --system --gid 10001 arty; \
    useradd --system --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin arty; \
    install -d -m 0755 /srv/ai /srv/ai/brain /srv/ai/secrets; \
    for folder in brain/state brain/files brain/shares brain/live-settings memory secrets/brain; do \
      install -d -m 0700 -o arty -g arty "/srv/ai/$folder"; \
    done

ENV HOME=/tmp \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    BRAIN_HOST=0.0.0.0 \
    BRAIN_PORT=8081 \
    BRAIN_CONFIG=/srv/ai/brain/live-settings/brain.json \
    BRAIN_GPU_LOCK=/tmp/gpu-lock \
    ONLINE_MODELS_FILE=/srv/ai/secrets/brain/online-models.json \
    RECALL_KEY_FILE=/srv/ai/secrets/brain/recall-left-out.key \
    DOCS_LIBRARY_URL= \
    ARTY_SETUP_HOST=0.0.0.0 \
    ARTY_IN_A_CONTAINER=1 \
    ARTY_SHOWS_SETUP_CODE=1 \
    ARTY_HOME_ENGINE_NAMES=host.docker.internal

USER 10001:10001
VOLUME /srv/ai
EXPOSE 8081
STOPSIGNAL SIGTERM
HEALTHCHECK --interval=30s --timeout=6s --start-period=60s --retries=3 \
  CMD ["python3", "-I", "-c", "import json, urllib.request as u; assert json.load(u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:8081/health', timeout=5))['ok'] is True"]
CMD ["python3", "brain/easy_start.py"]
