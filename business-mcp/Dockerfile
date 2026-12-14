# optonto-business-mcp —— 数据库型业务系统适配器（MCP）
# build context = 仓库根（要带 mcp-shared）
# 注意：本服务是业务侧集成边缘，不进前端启停白名单之外的任何编排；
# 接口声明由 core 写入 .data/business_interfaces/interfaces.yaml（compose 只读挂载）。
FROM python:3.12-slim

WORKDIR /app

COPY business-mcp/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

COPY mcp-shared /app/
COPY business-mcp/server.py business-mcp/decls.py business-mcp/sql_exec.py \
     business-mcp/sql_common.py business-mcp/tx_exec.py /app/

EXPOSE 8004
CMD ["python", "-m", "uvicorn", "server:starlette_app", "--host", "0.0.0.0", "--port", "8004"]
