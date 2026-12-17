# syntax=docker/dockerfile:1
# 智慧自习室预约与管理系统 · 前端镜像（Node 构建静态资源 → Nginx 托管 + 反向代理 /api）
# 注意：构建上下文为仓库根目录（见 docker-compose.yml 的 web.build.context: .），
#       这样才能同时 COPY frontend/ 源码与 deploy/nginx.conf。

# ---- 构建阶段：Node 构建生产静态资源 ----
FROM node:22-alpine AS builder

WORKDIR /app

# 生产构建默认与页面同源访问 /api/v1（由 Nginx 反代到 api:8000），不启用 MSW mock、不展示演示账号
ARG VITE_API_BASE_URL=/api/v1
ARG VITE_USE_MOCK=false
ARG VITE_SHOW_DEMO_ACCOUNTS=false
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL} \
    VITE_USE_MOCK=${VITE_USE_MOCK} \
    VITE_SHOW_DEMO_ACCOUNTS=${VITE_SHOW_DEMO_ACCOUNTS}

COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- 运行阶段：Nginx 托管 dist 并反向代理后端 ----
FROM nginx:1.27-alpine AS runtime

COPY --from=builder /app/dist /usr/share/nginx/html
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80
