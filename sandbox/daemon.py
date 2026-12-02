from __future__ import annotations

import asyncio
import base64
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

WORKSPACE_ROOT = Path("/data/workspace").resolve()
PROFILE_ROOT = Path("/data/profile").resolve()
DISPLAY = os.environ.get("DISPLAY", ":99")
SCREEN_WIDTH = 1280
SCREEN_HEIGHT = 800

app = FastAPI(title="Autobot Sandbox Daemon", version="0.1.0")

_browser_proc: subprocess.Popen[bytes] | None = None


def _env_with_display() -> dict[str, str]:
    env = os.environ.copy()
    env["DISPLAY"] = DISPLAY
    return env


def _safe_workspace_path(rel_path: str) -> Path:
    WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
    cleaned = rel_path.lstrip("/")
    target = (WORKSPACE_ROOT / cleaned).resolve()
    if target != WORKSPACE_ROOT and WORKSPACE_ROOT not in target.parents:
        raise HTTPException(status_code=400, detail="Caminho fora de /data/workspace não é permitido.")
    return target


def _is_browser_running() -> bool:
    global _browser_proc
    if _browser_proc is not None and _browser_proc.poll() is None:
        return True
    res = subprocess.run(["pgrep", "-f", "chromium"], capture_output=True)
    return res.returncode == 0


def _start_browser(initial_url: str = "about:blank") -> None:
    global _browser_proc
    PROFILE_ROOT.mkdir(parents=True, exist_ok=True)
    cmd = [
        "chromium",
        "--no-sandbox",
        "--disable-dev-shm-usage",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        f"--user-data-dir={PROFILE_ROOT}",
        f"--window-size={SCREEN_WIDTH},{SCREEN_HEIGHT}",
        "--window-position=0,0",
        initial_url,
    ]
    _browser_proc = subprocess.Popen(
        cmd,
        env=_env_with_display(),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _stop_browser() -> None:
    global _browser_proc
    if _browser_proc is not None and _browser_proc.poll() is None:
        try:
            os.killpg(os.getpgid(_browser_proc.pid), signal.SIGTERM)
            _browser_proc.wait(timeout=5)
        except Exception:
            pass
    subprocess.run(["pkill", "-TERM", "-f", "chromium"], capture_output=True)
    time.sleep(0.5)
    subprocess.run(["pkill", "-KILL", "-f", "chromium"], capture_output=True)
    _browser_proc = None


def _capture_screenshot_b64() -> str:
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp_path = tmp.name
    try:
        res = subprocess.run(
            ["scrot", "-o", tmp_path],
            env=_env_with_display(),
            capture_output=True,
            text=True,
            timeout=10,
        )
        if res.returncode != 0:
            raise HTTPException(status_code=500, detail=f"Falha ao capturar tela: {res.stderr.strip()}")
        data = Path(tmp_path).read_bytes()
        return base64.b64encode(data).decode("ascii")
    finally:
        try:
            os.remove(tmp_path)
        except OSError:
            pass


def _browser_ram_mb() -> float:
    res = subprocess.run(
        ["bash", "-lc", "ps -C chromium -o rss= | awk '{s+=$1} END {printf \"%.1f\", s/1024}'"],
        capture_output=True,
        text=True,
    )
    try:
        return float(res.stdout.strip() or 0.0)
    except ValueError:
        return 0.0


class ShellRequest(BaseModel):
    command: str = Field(..., min_length=1, max_length=4000)
    timeout_seconds: int = Field(default=30, ge=1, le=120)


class FileReadRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=500)


class FileWriteRequest(BaseModel):
    path: str = Field(..., min_length=1, max_length=500)
    content: str = Field(..., max_length=500_000)


class BrowserOpenRequest(BaseModel):
    url: str = Field(..., min_length=1, max_length=2000)


class BrowserClickRequest(BaseModel):
    x: int = Field(..., ge=0, le=SCREEN_WIDTH)
    y: int = Field(..., ge=0, le=SCREEN_HEIGHT)
    button: str = Field(default="left", pattern="^(left|right|double)$")


class BrowserTypeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)
    press_enter: bool = False


class BrowserKeyRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=64)


class BrowserScrollRequest(BaseModel):
    x: int = Field(default=640, ge=0, le=SCREEN_WIDTH)
    y: int = Field(default=400, ge=0, le=SCREEN_HEIGHT)
    clicks: int = Field(default=-3, ge=-20, le=20)


@app.get("/health")
def health() -> dict[str, object]:
    return {
        "status": "ok",
        "display": DISPLAY,
        "resolution": f"{SCREEN_WIDTH}x{SCREEN_HEIGHT}",
        "browser_running": _is_browser_running(),
        "browser_ram_mb": _browser_ram_mb(),
    }


@app.post("/shell")
async def run_shell(payload: ShellRequest) -> dict[str, object]:
    WORKSPACE_ROOT.mkdir(parents=True, exist_ok=True)
    proc = await asyncio.create_subprocess_exec(
        "bash",
        "-lc",
        payload.command,
        cwd=str(WORKSPACE_ROOT),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        env=_env_with_display(),
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(),
            timeout=payload.timeout_seconds,
        )
    except asyncio.TimeoutError:
        proc.kill()
        return {
            "exit_code": -1,
            "stdout": "",
            "stderr": f"Comando excedeu o tempo limite de {payload.timeout_seconds}s.",
        }

    return {
        "exit_code": proc.returncode or 0,
        "stdout": stdout_b.decode("utf-8", errors="replace")[:16000],
        "stderr": stderr_b.decode("utf-8", errors="replace")[:8000],
    }


@app.get("/files")
def list_files(path: str = "") -> dict[str, object]:
    target = _safe_workspace_path(path)
    if not target.exists():
        return {"path": path, "entries": []}
    if target.is_file():
        return {
            "path": path,
            "entries": [{"name": target.name, "type": "file", "size": target.stat().st_size}],
        }
    entries = []
    for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:200]:
        entries.append(
            {
                "name": child.name,
                "type": "dir" if child.is_dir() else "file",
                "size": 0 if child.is_dir() else child.stat().st_size,
            }
        )
    return {"path": path, "entries": entries}


@app.post("/files/read")
def read_file(payload: FileReadRequest) -> dict[str, object]:
    target = _safe_workspace_path(payload.path)
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Arquivo não encontrado.")
    content = target.read_text(encoding="utf-8", errors="replace")[:32000]
    return {"path": payload.path, "content": content}


@app.post("/files/write")
def write_file(payload: FileWriteRequest) -> dict[str, object]:
    target = _safe_workspace_path(payload.path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(payload.content, encoding="utf-8")
    return {"path": payload.path, "bytes": len(payload.content.encode("utf-8"))}


@app.post("/browser/open")
def browser_open(payload: BrowserOpenRequest) -> dict[str, object]:
    url = payload.url.strip()
    if not url.startswith(("http://", "https://", "about:")):
        url = f"https://{url}"

    if not _is_browser_running():
        _start_browser(url)
        time.sleep(2.5)
    else:
        subprocess.Popen(
            [
                "chromium",
                "--no-sandbox",
                f"--user-data-dir={PROFILE_ROOT}",
                url,
            ],
            env=_env_with_display(),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(2.0)

    return {
        "ok": True,
        "url": url,
        "screenshot_base64": _capture_screenshot_b64(),
    }


@app.get("/browser/screenshot")
def browser_screenshot() -> dict[str, object]:
    return {
        "width": SCREEN_WIDTH,
        "height": SCREEN_HEIGHT,
        "screenshot_base64": _capture_screenshot_b64(),
    }


@app.post("/browser/click")
def browser_click(payload: BrowserClickRequest) -> dict[str, object]:
    cmd = ["xdotool", "mousemove", "--sync", str(payload.x), str(payload.y)]
    if payload.button == "right":
        cmd += ["click", "3"]
    elif payload.button == "double":
        cmd += ["click", "--repeat", "2", "--delay", "80", "1"]
    else:
        cmd += ["click", "1"]
    subprocess.run(cmd, env=_env_with_display(), check=False, timeout=10)
    time.sleep(0.6)
    return {"ok": True, "screenshot_base64": _capture_screenshot_b64()}


@app.post("/browser/type")
def browser_type(payload: BrowserTypeRequest) -> dict[str, object]:
    subprocess.run(
        ["xdotool", "type", "--delay", "20", payload.text],
        env=_env_with_display(),
        check=False,
        timeout=15,
    )
    if payload.press_enter:
        subprocess.run(["xdotool", "key", "Return"], env=_env_with_display(), check=False, timeout=5)
    time.sleep(0.5)
    return {"ok": True, "screenshot_base64": _capture_screenshot_b64()}


@app.post("/browser/key")
def browser_key(payload: BrowserKeyRequest) -> dict[str, object]:
    subprocess.run(
        ["xdotool", "key", payload.key],
        env=_env_with_display(),
        check=False,
        timeout=5,
    )
    time.sleep(0.4)
    return {"ok": True, "screenshot_base64": _capture_screenshot_b64()}


@app.post("/browser/scroll")
def browser_scroll(payload: BrowserScrollRequest) -> dict[str, object]:
    direction = "4" if payload.clicks > 0 else "5"
    repeat = max(1, abs(payload.clicks))
    subprocess.run(
        [
            "xdotool",
            "mousemove",
            "--sync",
            str(payload.x),
            str(payload.y),
            "click",
            "--repeat",
            str(repeat),
            "--delay",
            "50",
            direction,
        ],
        env=_env_with_display(),
        check=False,
        timeout=10,
    )
    time.sleep(0.4)
    return {"ok": True, "screenshot_base64": _capture_screenshot_b64()}


@app.post("/browser/recycle")
def browser_recycle() -> dict[str, object]:
    """Recicla o Chromium liberando RAM e preservando o perfil/cookies em /data/profile."""
    _stop_browser()
    _start_browser("about:blank")
    time.sleep(1.5)
    return {
        "ok": True,
        "browser_running": _is_browser_running(),
        "browser_ram_mb": _browser_ram_mb(),
    }
