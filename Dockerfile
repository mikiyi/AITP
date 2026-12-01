# AITP 单容器镜像：前端在构建阶段编译进 static，运行时只保留 Python 与预构建产物。
# 数据目录（/app/data）与知识库（/app/knowledge）挂卷持久化，容器本身无状态。
#
#   docker compose up -d --build          # 推荐
#   docker build -t aitp:latest . && docker run --rm -p 127.0.0.1:8760:8760 \
#     -v "$PWD/data:/app/data" -v "$PWD/knowledge:/app/knowledge" aitp:latest

# ---- 前端构建 ----
FROM node:20-slim AS web
WORKDIR /web
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# vite 的 outDir 固定为 ../backend/aitp/static，这里先把目标目录建出来
RUN mkdir -p /backend/aitp/static && npm run build:only

# ---- 运行时 ----
FROM python:3.11-slim AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 \
    AITP_HOST=0.0.0.0 \
    AITP_ALLOW_PUBLIC_BIND=1 \
    AITP_PORT=8760 \
    AITP_DB_PATH=/app/data/aitp.db \
    AITP_LOG_PATH=/app/data/aitp.log \
    AITP_DEPLOY_LOG_PATH=/app/logs/deploy.log \
    AITP_SECRET_KEY_PATH=/app/data/.secret_key \
    AITP_PROMPTS_DIR=/app/backend/prompts \
    AITP_STATIC_DIR=/app/backend/aitp/static

# 报告 PDF 导出按黑体类字体逐级探测，容器里没有中文字体会降级成英文占位
RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-noto-cjk \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/ ./backend/
COPY README.md README.en.md LICENSE DEMO.md ./
COPY --from=web /backend/aitp/static ./backend/aitp/static/

RUN mkdir -p /app/data /app/logs /app/knowledge
EXPOSE 8760
VOLUME ["/app/data", "/app/knowledge"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8760/api/v1/health', timeout=4)"

CMD ["python", "backend/run.py"]
