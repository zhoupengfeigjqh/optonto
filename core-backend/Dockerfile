FROM python:3.12-slim

COPY --from=docker:29-cli /usr/local/bin/docker /usr/local/bin/docker
WORKDIR /app

# Install system deps
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Copy and install Python dependencies (use Aliyun mirror for China)
COPY core-backend/requirements.txt .
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

# Copy backend source (container 内仍保持 /app/backend 结构，PYTHONPATH/config.py 路径不变)
COPY core-backend/ ./backend/

# mcp-shared：动态发布面复用其 tool_contract（约束编译的唯一权威实现，见 services/mcp_contract_bridge.py）
COPY mcp-shared /app/mcp-shared

# AI 初稿跨服务共享契约（唯一权威定义 ai-draft/contract.py；core 的 services/draft_contract.py 从 /app/ai-draft/contract.py 加载）
COPY ai-draft/contract.py /app/ai-draft/contract.py

# Create data directories
RUN mkdir -p onto_market config

ENV PYTHONPATH=/app/backend:$PYTHONPATH

EXPOSE 8001

CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8001"]
