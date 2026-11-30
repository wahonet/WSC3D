"""Serialize local GPU users and release idle weights before changing engines."""
from contextlib import contextmanager
import json
import threading
from urllib.request import Request, urlopen

_lock = threading.RLock()
_holder = None
LABELS = {"mineru": "MinerU 文献识别", "ollama": "本地问答模型", "sam3": "SAM3 分割", "sam3.1": "SAM3.1 分割", "mobilesam": "MobileSAM 分割"}


class Busy(RuntimeError):
    """The GPU stayed occupied for longer than the caller is willing to wait."""


def release_ollama():
    from .model_gateway import load_config
    base = load_config()["api_base"].removesuffix("/v1")
    try:
        with urlopen(base + "/api/ps", timeout=5) as response:
            models = json.load(response).get("models", [])
        for model in models:
            body = json.dumps({"model": model["name"], "keep_alive": 0}).encode()
            with urlopen(Request(base + "/api/generate", body, {"Content-Type": "application/json"}), timeout=30) as response:
                response.read()
    except (OSError, ValueError, KeyError):
        pass


def _make_room(owner):
    from . import segment
    from . import library
    if owner != "mineru":
        library.shutdown_worker("mineru")
    if owner in {"ollama", "mineru"}:
        for engine in segment.TEXT_ENGINES:
            if segment._engine_state[engine]["status"] == "ready":
                segment.unload_engine(engine)
        if owner == "mineru":
            release_ollama()
    else:
        release_ollama()
        for engine in segment.TEXT_ENGINES:
            if engine != owner and segment._engine_state[engine]["status"] == "ready":
                segment.unload_engine(engine)


@contextmanager
def lease(owner, timeout=None):
    """Hold the GPU for owner. Interactive callers pass a timeout and get Busy instead of
    queueing behind a long OCR batch; background jobs wait (timeout=None)."""
    global _holder
    if not _lock.acquire(timeout=-1 if timeout is None else timeout):
        raise Busy(f"本机显卡正由{LABELS.get(_holder, _holder or '其他任务')}使用，请稍后再试")
    previous, _holder = _holder, owner
    try:
        _make_room(owner)
        yield
    finally:
        _holder = previous
        _lock.release()
