#!/usr/bin/env bash
set -euo pipefail

mkdir -p /data/workspace /data/profile

export DISPLAY=:99

# 1. Display virtual 1280x800
Xvfb :99 -screen 0 1280x800x24 -ac +extension GLX +render -noreset &
sleep 1

# 2. Gerenciador de janelas leve
fluxbox >/tmp/fluxbox.log 2>&1 &
sleep 0.5

# 3. Servidor VNC interno (acessível apenas na rede Docker)
x11vnc -display :99 -forever -shared -nopw -rfbport 5900 -quiet >/tmp/x11vnc.log 2>&1 &

# 4. Ponte WebSocket noVNC na porta 6080 (servida via proxy do backend)
websockify --web=/usr/share/novnc 6080 localhost:5900 >/tmp/novnc.log 2>&1 &

# 5. Daemon interno do sandbox (porta 7000)
exec uvicorn daemon:app --host 0.0.0.0 --port 7000
