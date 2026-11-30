# -*- coding: utf-8 -*-
"""分割服务：管理 SAM 工作进程（sidecar）。

真实推理在 app/sam_worker.py 子进程中进行，默认复用主 Python 环境中的
CUDA torch / sam3 / mobile_sam；可用 STONELAB_SAM_PYTHON 指定其他解释器。

引擎：
- mobilesam : 交互点选分割（CPU，秒级）
- sam3      : facebook/sam3 官方 checkpoint，文本概念分割（GPU）
- sam3.1    : SAM-3.1 multiplex fp16 safetensors（detector 部分），文本概念分割（GPU）

协议：stdin/stdout 每行一个 JSON，一问一答；支持加载与卸载（卸载释放显存）。
"""
from __future__ import annotations

import json
import logging
import queue
import subprocess
import threading
from pathlib import Path
from typing import Any, Optional

from ..config import settings, model_path
from .process_tree import start_worker

log = logging.getLogger("stonelab.segment")

WORKER_SCRIPT = Path(__file__).resolve().parents[1] / "sam_worker.py"

MOBILESAM_WEIGHT = model_path("mobilesam", "weight")
SAM3_WEIGHT = model_path("sam3", "weight")


def _find_sam31() -> Optional[Path]:
    weight = model_path("sam3.1", "weight")
    return weight if weight.is_file() else None


SAM31_WEIGHT = _find_sam31()

ENGINES = ("mobilesam", "sam3", "sam3.1")
TEXT_ENGINES = ("sam3", "sam3.1")
SEGMENT_TIMEOUT = 180     # 工作进程启动、单次加载或分割的无响应上限（秒）
GPU_WAIT = 30             # 交互分割等待显卡的上限（秒）；OCR 批处理占用时直接提示，不让请求挂起

_lock = threading.RLock()
_proc: Optional[subprocess.Popen] = None
_lines: Optional[queue.Queue] = None
_boot_info: dict[str, Any] = {}
_engine_state: dict[str, dict] = {e: {"status": "idle", "detail": ""} for e in ENGINES}


def worker_python() -> Optional[str]:
    for p in settings.sam_python_candidates:
        if p and Path(p).exists():
            return p
    return None


def _alive() -> bool:
    return _proc is not None and _proc.poll() is None


def _worker_lost(detail: str) -> None:
    """The worker exited: every engine it had loaded is gone with it. Caller holds _lock."""
    global _proc
    log.warning("sam worker lost: %s", detail)
    old, _proc = _proc, None
    if old is not None:
        try:   # it may still be exiting; never leave it holding GPU memory
            from .process_tree import stop_worker
            stop_worker(old)
        except Exception:
            log.exception("stopping lost sam worker failed")
    for e in ENGINES:
        _engine_state[e] = {"status": "idle", "detail": detail}


def _ensure_worker() -> Optional[str]:
    """确保工作进程在跑；返回错误信息或 None。调用方须持有 _lock。"""
    global _proc, _lines, _boot_info
    if _alive():
        return None
    if _proc is not None:
        # A restarted worker has no engines loaded; show that instead of a stale "ready".
        _worker_lost(f"分割工作进程意外退出（exit={_proc.poll()}），请重新加载引擎")
    py = worker_python()
    if py is None:
        return ("找不到分割工作环境（需含 CUDA torch、sam3、mobile_sam 的 Python）。"
                "请设置环境变量 STONELAB_SAM_PYTHON 指向该解释器")
    command = [py, "-X", "utf8", str(WORKER_SCRIPT), "--mobilesam", str(MOBILESAM_WEIGHT),
               "--sam3", str(SAM3_WEIGHT), "--sam31", str(SAM31_WEIGHT or "")]
    try:
        _proc, _lines, _boot_info = start_worker(command, settings.worker_log, SEGMENT_TIMEOUT)
    except TimeoutError as e:
        return f"分割工作进程{e}，详见 {settings.worker_log.name}"
    except Exception as e:
        return f"工作进程启动失败：{type(e).__name__}: {e}，详见 {settings.worker_log.name}"
    log.info("sam worker started pid=%s gpu=%s", _proc.pid, _boot_info.get("gpu"))
    return None


def _request(payload: dict) -> dict:
    with _lock:
        err = _ensure_worker()
        if err:
            return {"ok": False, "error": err}
        assert _proc and _proc.stdin and _lines
        try:
            _proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            _proc.stdin.flush()
            line = _lines.get(timeout=SEGMENT_TIMEOUT)
            if not line:
                detail = f"工作进程中断（exit={_proc.poll()}），已加载的引擎需重新加载，详见 {settings.worker_log.name}"
                _worker_lost(detail)
                return {"ok": False, "error": detail}
            return json.loads(line)
        except queue.Empty:
            shutdown_worker()
            return {"ok": False, "error": f"工作进程超过 {SEGMENT_TIMEOUT} 秒无响应，已停止，详见 {settings.worker_log.name}"}
        except Exception as e:
            if not _alive():   # e.g. a broken pipe after the worker crashed
                _worker_lost(f"工作进程中断，已加载的引擎需重新加载，详见 {settings.worker_log.name}")
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}


def shutdown_worker() -> None:
    """应用退出时终止工作进程，释放显存。"""
    global _proc
    if _proc is None:
        return
    try:
        from .process_tree import stop_worker
        stop_worker(_proc)
    except Exception:
        try:
            _proc.kill()
        except Exception:
            pass
    _proc = None
    for e in ENGINES:
        _engine_state[e] = {"status": "idle", "detail": ""}


# ------------------------------------------------------------------ 对外接口
def models_status() -> dict:
    py = worker_python()

    def w(p: Optional[Path]) -> dict:
        exists = p is not None and p.exists()
        return {"file": str(p.relative_to(settings.models_root.resolve())) if p else None,
                "exists": exists,
                "bytes": p.stat().st_size if exists else 0}

    return {
        "worker": {"python": py, "available": py is not None, "alive": _alive(),
                   "gpu": _boot_info.get("gpu"), "cuda": _boot_info.get("cuda"),
                   "torch": _boot_info.get("torch"),
                   "vram_used_mb": _boot_info.get("vram_used_mb"),
                   "log": str(settings.worker_log)},
        "weights": {"mobilesam": w(MOBILESAM_WEIGHT), "sam3": w(SAM3_WEIGHT),
                    "sam3.1": w(SAM31_WEIGHT)},
        "engines": _engine_state,
    }


def load_engine(engine: str) -> dict:
    if engine not in ENGINES:
        return {"ok": False, "error": f"未知引擎：{engine}", "engines": _engine_state}
    if _engine_state[engine]["status"] in ("ready", "loading"):
        return {"ok": True, "engines": _engine_state}

    # 每次请求全程持有 _lock；工作进程已在运行时不必排队等待。
    if not _alive():
        with _lock:
            err = _ensure_worker()
        if err:
            _engine_state[engine] = {"status": "error", "detail": err}
            return {"ok": False, "error": err, "engines": _engine_state}

    _engine_state[engine] = {
        "status": "loading",
        "detail": "首次加载约 1 分钟内（GPU）" if engine.startswith("sam3") else "加载中",
    }

    def run() -> None:
        from .gpu import lease
        with lease(engine):
            r = _request({"cmd": "load", "engine": engine})
            if r.get("ok"):
                _engine_state[engine] = r.get("engines", {}).get(engine, {"status": "ready", "detail": ""})
            else:
                detail = r.get("error") or r.get("engines", {}).get(engine, {}).get("detail", "未知错误")
                _engine_state[engine] = {"status": "error", "detail": str(detail)}
        log.info("engine %s -> %s", engine, _engine_state[engine]["status"])

    threading.Thread(target=run, name=f"sam-load-{engine}", daemon=True).start()
    return {"ok": True, "engines": _engine_state}


def unload_engine(engine: str) -> dict:
    """卸载引擎，释放显存/内存。"""
    global _boot_info
    if engine not in ENGINES:
        return {"ok": False, "error": f"未知引擎：{engine}", "engines": _engine_state}
    if not _alive():
        _engine_state[engine] = {"status": "idle", "detail": ""}
        return {"ok": True, "engines": _engine_state}
    r = _request({"cmd": "unload", "engine": engine})
    if r.get("ok"):
        _engine_state[engine] = {"status": "idle", "detail": "已卸载"}
        if "vram_used_mb" in r:
            _boot_info = {**_boot_info, "vram_used_mb": r["vram_used_mb"]}
            _engine_state[engine]["detail"] = f"已卸载（显存占用 {r['vram_used_mb']} MB）"
    return {"ok": bool(r.get("ok")), "error": r.get("error"), "engines": _engine_state}


def point_segment(image_path: Path, points: list, labels: list) -> dict:
    if _engine_state["mobilesam"]["status"] != "ready":
        return {"ok": False, "error": "MobileSAM 未就绪，请先在分割面板点「加载」"}
    return _request({"cmd": "point_segment", "image": str(image_path),
                     "points": points, "labels": labels})


def text_segment(engine: str, image_path: Path, prompt: str, threshold: float, max_results: int,
                 boxes: list[dict] | None = None, preprocess: str = "none", invert: bool = False,
                 tiling: str = "none") -> dict:
    """SAM3 / SAM3.1 概念分割：文字提示 和/或 示例框；可选预处理与切块。"""
    if engine not in TEXT_ENGINES:
        return {"ok": False, "error": f"文本分割不支持引擎：{engine}"}
    if _engine_state[engine]["status"] != "ready":
        return {"ok": False, "error": f"{engine} 未就绪，请先在分割面板点「加载」"}
    from .gpu import Busy, lease
    try:   # only acquiring the lease raises Busy
        with lease(engine, timeout=GPU_WAIT):
            if _engine_state[engine]['status'] != 'ready':
                loaded = _request({'cmd': 'load', 'engine': engine})
                if not loaded.get('ok'):
                    return loaded
                _engine_state[engine] = loaded.get('engines', {}).get(engine, {'status': 'ready', 'detail': ''})
            return _request({"cmd": "text_segment", "engine": engine, "image": str(image_path),
                             "prompt": prompt, "threshold": threshold, "max_results": max_results,
                             "boxes": boxes or [], "preprocess": preprocess, "invert": invert,
                             "tiling": tiling})
    except Busy as exc:
        return {"ok": False, "error": str(exc)}


def preprocess_image(image_path: Path, mode: str, invert: bool, out_path: Path) -> dict:
    """由工作进程生成预处理图（enhance / rubbing）到 out_path。不需要加载任何引擎。"""
    return _request({"cmd": "preprocess", "image": str(image_path), "mode": mode,
                     "invert": invert, "out": str(out_path)})
