# syntax=docker/dockerfile:1
# 智慧自习室预约与管理系统 · 后端镜像（API 与独立调度器共用同一镜像）
# 构建上下文：backend/；不复制 .env（配置全部由运行环境变量注入，见 .env.production.example）

# ---- 构建阶段：把依赖装进独立虚拟环境 ----
FROM python:3.12-slim AS builder

ENV PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

WORKDIR /build
COPY requirements.txt ./
RUN pip install -r requirements.txt

# ---- 运行阶段：仅携带虚拟环境与后端代码，非 root 运行 ----
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    TZ=Asia/Shanghai \
    PATH="/opt/venv/bin:$PATH"

# tzdata 让 TZ=Asia/Shanghai 在 slim 镜像内生效；curl 供手工探活/排查使用
RUN apt-get update \
    && apt-get install -y --no-install-recommends tzdata curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --shell /usr/sbin/nologin appuser

WORKDIR /app
COPY --from=builder /opt/venv /opt/venv
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY scripts ./scripts
RUN chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

# 默认启动 Web 服务；数据库迁移由 docker-compose 的 api 启动命令先执行 alembic upgrade head
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
