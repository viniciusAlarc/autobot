FROM python:3.12-slim

ENV DEBIAN_FRONTEND=noninteractive \
    DISPLAY=:99 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
    xvfb \
    fluxbox \
    x11vnc \
    novnc \
    websockify \
    chromium \
    xdotool \
    scrot \
    curl \
    ca-certificates \
    fonts-dejavu-core \
    fonts-liberation \
    procps \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir \
    fastapi>=0.115.0 \
    uvicorn[standard]>=0.32.0 \
    pydantic>=2.9.0

WORKDIR /opt/sandbox
COPY daemon.py ./daemon.py
COPY entrypoint.sh ./entrypoint.sh
RUN chmod +x /opt/sandbox/entrypoint.sh

RUN mkdir -p /data/workspace /data/profile

EXPOSE 7000 6080

ENTRYPOINT ["/opt/sandbox/entrypoint.sh"]
