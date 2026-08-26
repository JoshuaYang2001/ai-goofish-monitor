"""
新架构的主应用入口
整合所有路由和服务
"""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from src.api.routes import (
    auth,
    dashboard,
    logs,
    login_state,
    metrics,
    results,
    sellers,
    settings,
    tasks,
    websocket,
    accounts,
    listing_drafts,
    publish_batches,
    shop_imports,
)
from src.api.dependencies import (
    set_process_service,
    set_scheduler_service,
)
from src.services.task_service import TaskService
from src.services.process_service import ProcessService
from src.services.scheduler_service import SchedulerService
from src.services.task_log_cleanup_service import cleanup_task_logs
from src.services.monitoring_data_cleanup_service import cleanup_monitoring_data
from src.infrastructure.persistence.sqlite_bootstrap import bootstrap_sqlite_storage
from src.infrastructure.persistence.sqlite_task_repository import SqliteTaskRepository
from src.infrastructure.config.settings import settings as app_settings
from src.api.security import tenant_identity
from src.services.auth_service import bootstrap_control_storage, list_tenants
from src.tenancy import ensure_tenant_workspace, tenant_scope
from src.infrastructure.external.xianyu_publish_browser import publish_browser_manager
from fastapi import Depends


# 全局服务实例
process_service = ProcessService()
scheduler_service = SchedulerService(
    process_service,
    max_concurrent_tasks=app_settings.max_concurrent_tasks,
)


async def _sync_task_runtime_status(task_id: int, is_running: bool) -> None:
    task_service = TaskService(SqliteTaskRepository())
    task = await task_service.get_task(task_id)
    if not task or task.is_running == is_running:
        return
    await task_service.update_task_status(task_id, is_running)
    await websocket.broadcast_message(
        "task_status_changed",
        {"id": task_id, "is_running": is_running},
    )


async def _sync_task_queue_status(task_id: int, is_queued: bool) -> None:
    await websocket.broadcast_message(
        "task_queue_changed",
        {"id": task_id, "is_queued": is_queued},
    )


process_service.set_lifecycle_hooks(
    on_started=lambda task_id: _sync_task_runtime_status(task_id, True),
    on_stopped=lambda task_id: _sync_task_runtime_status(task_id, False),
)
scheduler_service.set_queue_status_hook(
    on_queue_changed=lambda task_id, is_queued: _sync_task_queue_status(
        task_id,
        is_queued,
    ),
)

# 设置全局 ProcessService 实例供依赖注入使用
set_process_service(process_service)
set_scheduler_service(scheduler_service)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # 启动时
    print("正在启动应用...")
    bootstrap_control_storage()
    for tenant in list_tenants():
        tenant_id = str(tenant["id"])
        ensure_tenant_workspace(tenant_id)
        with tenant_scope(tenant_id):
            bootstrap_sqlite_storage()
            cleanup_task_logs(keep_days=app_settings.task_log_retention_days)
            cleanup_monitoring_data(keep_days=app_settings.monitoring_data_retention_days)
            task_repo = SqliteTaskRepository()
            task_service = TaskService(task_repo)
            tasks_list = await task_service.get_all_tasks()
            for task in tasks_list:
                if task.is_running:
                    await task_service.update_task_status(task.id, False)
            try:
                await scheduler_service.reload_jobs(tasks_list, tenant_id=tenant_id)
            except TypeError as exc:
                if "tenant_id" not in str(exc):
                    raise
                await scheduler_service.reload_jobs(tasks_list)
    scheduler_service.start()

    print("应用启动完成")

    yield

    # 关闭时
    print("正在关闭应用...")
    scheduler_service.stop()
    await publish_browser_manager.close_all()
    await process_service.stop_all()
    print("应用已关闭")


# 创建 FastAPI 应用
app = FastAPI(
    title="闲鱼商品监控系统",
    description="支持多租户隔离的闲鱼商品监控系统",
    version="2.0.0",
    lifespan=lifespan
)

# 注册路由。业务 API 必须先通过认证依赖建立租户上下文。
tenant_dependencies = [Depends(tenant_identity)]
app.include_router(auth.router)
app.include_router(auth.admin_router)
app.include_router(tasks.router, dependencies=tenant_dependencies)
app.include_router(dashboard.router, dependencies=tenant_dependencies)
app.include_router(logs.router, dependencies=tenant_dependencies)
app.include_router(settings.router, dependencies=tenant_dependencies)
app.include_router(results.router, dependencies=tenant_dependencies)
app.include_router(login_state.router, dependencies=tenant_dependencies)
app.include_router(accounts.router, dependencies=tenant_dependencies)
app.include_router(metrics.router, dependencies=tenant_dependencies)
app.include_router(sellers.router, dependencies=tenant_dependencies)
app.include_router(listing_drafts.router, dependencies=tenant_dependencies)
app.include_router(publish_batches.router, dependencies=tenant_dependencies)
app.include_router(shop_imports.router, dependencies=tenant_dependencies)
app.include_router(websocket.router)

# 挂载静态文件
# 旧的静态文件目录（用于截图等）
app.mount("/static", StaticFiles(directory="static"), name="static")

# 挂载 Vue 3 前端构建产物
# 注意：需要在所有 API 路由之后挂载，以避免覆盖 API 路由
import os
if os.path.exists("dist"):
    app.mount("/assets", StaticFiles(directory="dist/assets"), name="assets")


# 健康检查端点
@app.get("/health")
async def health_check():
    """健康检查（无需认证）"""
    return {"status": "healthy", "message": "服务正常运行"}


# 认证状态检查端点
from fastapi import Request
from fastapi.responses import FileResponse
from pydantic import BaseModel

# 主页路由 - 服务 Vue 3 SPA
from fastapi.responses import JSONResponse

@app.get("/")
async def read_root(request: Request):
    """提供 Vue 3 SPA 的主页面"""
    if os.path.exists("dist/index.html"):
        return FileResponse("dist/index.html")
    else:
        return JSONResponse(
            status_code=500,
            content={"error": "前端构建产物不存在，请先运行 cd web-ui && npm run build"}
        )


# 提供 PWA manifest 文件
@app.get("/manifest.webmanifest")
async def get_manifest():
    """提供 PWA manifest 文件"""
    if os.path.exists("dist/manifest.webmanifest"):
        return FileResponse("dist/manifest.webmanifest", media_type="application/manifest+json")
    return JSONResponse(status_code=404, content={"error": "manifest 文件未找到"})


# Catch-all 路由 - 处理所有前端路由（必须放在最后）
@app.get("/{full_path:path}")
async def serve_spa(request: Request, full_path: str):
    """
    Catch-all 路由，将所有非 API 请求重定向到 index.html
    这样可以支持 Vue Router 的 HTML5 History 模式
    """
    # 未注册的 API 不能回退到 SPA，避免已移除接口看起来仍然可访问。
    if full_path.startswith(("api/", "auth/", "ws/")):
        return JSONResponse(status_code=404, content={"detail": "接口不存在"})

    # 如果请求的是静态资源（如 favicon.ico），返回 404
    if full_path.endswith(('.ico', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.css', '.js', '.json', '.webmanifest')):
        return JSONResponse(status_code=404, content={"error": "资源未找到"})

    # 其他所有路径都返回 index.html，让前端路由处理
    if os.path.exists("dist/index.html"):
        return FileResponse("dist/index.html")
    else:
        return JSONResponse(
            status_code=500,
            content={"error": "前端构建产物不存在，请先运行 cd web-ui && npm run build"}
        )


if __name__ == "__main__":
    import uvicorn
    from src.infrastructure.config.settings import settings

    print(f"启动新架构应用，端口: {app_settings.server_port}")
    uvicorn.run(app, host="0.0.0.0", port=app_settings.server_port)
