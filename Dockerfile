# 阶段 1：构建 Vue 3 前端
FROM node:20-alpine AS frontend
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
ARG VITE_SOURCE_CODE_URL=""
ENV VITE_SOURCE_CODE_URL=$VITE_SOURCE_CODE_URL
RUN npm run build

# 阶段 2：FastAPI 运行镜像，同时托管 API 与前端构建产物
FROM python:3.12-slim

WORKDIR /app

# mysqldump 用于启动备份与定时备份；tzdata 保证容器内时间与国内时区一致
RUN apt-get update \
    && apt-get install -y --no-install-recommends default-mysql-client tzdata \
    && rm -rf /var/lib/apt/lists/*

# 先拷贝依赖清单，利用层缓存
COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --no-cache-dir -r /app/backend/requirements.txt

COPY backend/ /app/backend/
COPY --from=frontend /app/web/dist/ /app/web/dist/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8010 \
    TZ=Asia/Shanghai \
    MYSQLDUMP_PATH=/usr/bin/mysqldump

# 录像、上传文件与 SQL 备份通过 Compose 命名卷持久化；数据库在独立 MySQL 服务中。
VOLUME ["/app/backend/data"]

EXPOSE 8010

WORKDIR /app/backend
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010"]
