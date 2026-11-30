# -*- coding: utf-8 -*-
"""StoneLab 后端入口。

开发：cd src/backend && python -m uvicorn app.main:app --host 127.0.0.1 --port 8030 --reload
生产：先 `npm run build` 生成 build/web，再启动后端即可在同一端口访问前端（单进程）。

接口文档：http://127.0.0.1:8030/docs
"""
from __future__ import annotations

import ipaddress
import logging
import secrets
import socket
import traceback
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import APP_NAME, APP_VERSION, settings
from .db import Base, SessionLocal, checkpoint, engine
from .migrations import migrate
from .routers import api
from .routers.archive import router as archive_api, files as archive_files
from .routers.workspace import protect_workspace_writes
from .services import library, scanner, seeds, segment
from .services import local_llm, retrieval, video_jobs, creative_jobs, creative_themes, seedream

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("stonelab")


@asynccontextmanager
async def run_lifespan(_: FastAPI):
    Base.metadata.create_all(engine)
    migrate(engine)
    log.info("%s %s · assets=%s · db=%s", APP_NAME, APP_VERSION, settings.assets_root, settings.db_path)
    with SessionLocal() as db:
        try:
            seeds.seed_concepts(db)
        except Exception as e:  # 播种失败不应阻止服务启动
            log.exception("概念播种失败：%s", e)
    if settings.scan_on_startup:
        with SessionLocal() as db:
            try:
                scanner.scan(db)
            except Exception as e:  # 扫描失败不应阻止服务启动
                log.exception("启动扫描失败：%s", e)
            try:
                library.scan(db)
            except Exception as e:
                log.exception("文献库扫描失败：%s", e)
    ollama = None
    try:
        ollama = local_llm.start()
    except Exception:
        log.exception("本地问答服务启动失败")
    retrieval.start_refresh()
    video_jobs.recover()
    creative_jobs.recover()
    seedream.recover()
    creative_themes.recover()
    try:
        yield
    finally:
        video_jobs.shutdown()
        segment.shutdown_worker()
        library.shutdown_workers()
        local_llm.stop(ollama)
        retrieval.close()
        try:
            checkpoint()
        except Exception:
            log.exception("数据库日志回写失败；请连同 stonelab.db-wal 一起复制 data 目录")


@asynccontextmanager
async def lifespan(application: FastAPI):
    from .workspace_lock import workspace_lock
    with workspace_lock(settings.data_dir):
        async with run_lifespan(application):
            yield


app = FastAPI(
    title=APP_NAME,
    version=APP_VERSION,
    description="汉画像石研究平台后端：素材入库、预览、结构化标注（结构树 / 概念 / 图像志）、"
                "SAM 分割、统一坐标系对齐、图文关联。",
    lifespan=lifespan,
    dependencies=[Depends(protect_workspace_writes)],
    openapi_tags=[
        {"name": "系统", "description": "健康检查、统计、素材扫描"},
        {"name": "石头", "description": "石头树、详情、元数据与释文编辑、主图、结构骨架与自动归类"},
        {"name": "资产", "description": "预览、缩略图、模型文件、跨图投影"},
        {"name": "标注", "description": "结构节点 CRUD、图文关联、父级建议、候选并入"},
        {"name": "概念", "description": "分类骨架与概念词表"},
        {"name": "文献库", "description": "PDF 入库、页图、OCR 作业（MinerU / NDL）、文段与插图校订、全文检索"},
        {"name": "分割", "description": "MobileSAM / SAM3 / SAM3.1"},
        {"name": "对齐", "description": "对应点配准与坐标链"},
    ],
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)
from .routers import xcl_layout, rear_layout, reconstruction
app.include_router(xcl_layout.router)
app.include_router(rear_layout.router)
app.include_router(reconstruction.router)
app.include_router(api)
app.include_router(archive_api)
app.include_router(archive_files)


_host_names = {"localhost", "testserver", *(n.lower() for n in settings.allowed_hosts)}   # testserver: Starlette TestClient
_host_names |= {socket.gethostname().lower(), socket.gethostname().lower() + ".local"}


def host_allowed(host: str) -> bool:
    """Reject DNS-rebinding requests: a foreign domain resolving to this machine must not reach the API."""
    host = host.strip().lower()
    name = host[1:host.find("]")] if host.startswith("[") and "]" in host else host.rsplit(":", 1)[0] if host.count(":") == 1 else host
    name = name.rstrip(".")
    if not name:
        return False
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    if name in _host_names:
        return True
    try:   # a venue address configured by name, e.g. http://wsc-museum.local
        return urlsplit(creative_themes.venue().get("base_url") or "").hostname == name
    except Exception:
        log.exception("读取场馆地址失败")
        return False


class TrustedHost:
    """Plain ASGI middleware, so large model and image files keep streaming untouched."""

    def __init__(self, application):
        self.app = application

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            host = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"host"), "")
            if not host_allowed(host):
                response = JSONResponse(status_code=400, content={
                    "detail": "不受信任的访问地址；请用本机 IP 或计算机名访问，或在环境变量 STONELAB_ALLOWED_HOSTS 中登记域名"})
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


app.add_middleware(TrustedHost)


@app.exception_handler(Exception)
async def _unhandled(request: Request, exc: Exception):
    if isinstance(exc, HTTPException):
        raise exc
    ref = secrets.token_hex(4)
    log.error("未处理异常 [%s] %s %s\n%s", ref, request.method, request.url.path, traceback.format_exc())
    # Exception text can contain local paths and internals; keep it in the log only.
    return JSONResponse(status_code=500, content={"detail": f"服务器内部错误（编号 {ref}），详情见 logs/platform.log"})


# ---------------------------------------------------------------- 托管前端构建产物（可选）
_dist = settings.web_dist
if (_dist / "index.html").is_file():
    if (_dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="web-assets")

    # Pages are not content-hashed: without this, browsers heuristically reuse an old
    # index.html after a rebuild and keep loading the previous build's assets.
    _revalidate = {"Cache-Control": "no-cache"}

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "接口不存在")
        target = (_dist / path).resolve() if path else _dist / "index.html"
        if path and _dist.resolve() in target.parents and target.is_file():
            # Windows MIME registrations may not include WebP.
            return FileResponse(target, media_type="image/webp" if target.suffix.lower() == ".webp" else None,
                                headers=_revalidate if target.suffix.lower() == ".html" else None)
        return FileResponse(_dist / "index.html", headers=_revalidate)

    log.info("serving build/web at http://%s:%s/", settings.host, settings.port)
