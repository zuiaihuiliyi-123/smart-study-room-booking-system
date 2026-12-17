from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.health import router as health_router
from app.api.router import api_router
from app.core.cache import clear_dashboard_cache
from app.core.config import settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.services.event_subscribers import register_subscribers
from app.tasks.runtime import touch_scheduler_heartbeat
from app.tasks.scheduler import shutdown_scheduler, start_scheduler


@asynccontextmanager
async def lifespan(_: FastAPI):
    # 启动期安全校验：JWT 密钥不得为公开占位符（§2.1 不得绕过身份认证）
    settings.validate_security()
    scheduler_started = start_scheduler()
    if scheduler_started:
        # 启动即写一条心跳，避免 /health/ready 在首个定时任务触发前误报调度停摆
        touch_scheduler_heartbeat("应用内调度器已启动")
    yield
    shutdown_scheduler()


def create_app() -> FastAPI:
    """构建 FastAPI 应用；生产环境（APP_ENV=production）关闭接口文档。"""
    configure_logging()
    # X2：领域事件订阅者在 API 进程启动时完成注册（独立调度进程在 run_scheduler 中同样注册）
    register_subscribers()
    is_production = settings.app_env.strip().lower() == "production"
    application = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        description="智慧自习室预约与管理系统 API",
        docs_url=None if is_production else "/docs",
        openapi_url=None if is_production else "/openapi.json",
        redoc_url=None if is_production else "/redoc",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # 后注册的中间件在外层：RequestContextMiddleware 包住 CORS 与业务路由
    application.add_middleware(RequestContextMiddleware)

    register_exception_handlers(application)
    return application


app = create_app()


@app.middleware("http")
async def clear_dashboard_cache_after_writes(request, call_next):
    """写请求成功后清掉看板短缓存，避免管理操作后仍返回旧统计。"""
    response = await call_next(request)
    if request.method not in {"GET", "HEAD", "OPTIONS"} and response.status_code < 500:
        clear_dashboard_cache()
    return response


app.include_router(api_router, prefix=settings.api_v1_prefix)
app.include_router(health_router)
