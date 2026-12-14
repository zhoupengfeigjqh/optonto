"""手动集成验证。只使用临时 MySQL 8 容器和临时配置，禁止传入现有数据库。"""
import asyncio
import json
import socket
from contextlib import contextmanager
import os
import secrets
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import mysql.connector
import yaml
import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / p) for p in ("business-mcp", "core-backend", "mcp-shared", "data-engine-executor")]
from services.transaction_script import build_script_tool
from decls import load_interface_decls
from sql_common import connect
from tx_exec import TransactionDeadline, execute


def docker(*args, **kwargs):
    return subprocess.check_output(["docker", *args], text=True, **kwargs).strip()


@contextmanager
def local_engine(cfg):
    """使用本地动态端口启动与部署相同的 MCP 应用，不挂载项目数据。"""
    os.environ["BUSINESS_CONFIG_DIR"] = str(cfg)
    os.environ["NO_PROXY"] = "localhost,127.0.0.1"
    from server import starlette_app
    from executor import _call_engine_mcp

    with socket.socket() as sock, ThreadPoolExecutor(1) as pool:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        app = uvicorn.Server(uvicorn.Config(starlette_app, log_level="warning"))
        job = pool.submit(app.run, sockets=[sock])
        try:
            for _ in range(100):
                if app.started:
                    break
                if job.done():
                    job.result()
                time.sleep(.05)
            if not app.started:
                raise RuntimeError("临时 MCP 启动失败")
            engine = {
                "target": {"server_url": f"http://127.0.0.1:{port}/mcp", "tool_name": "move_stock"},
                "input_mapping": {"units": "qty"},
                "output_mapping": {"result[*].changed": "result[*].affected_rows"},
            }
            yield lambda: asyncio.run(_call_engine_mcp(engine, {"units": 2}))
        finally:
            app.should_exit = True
            job.result(timeout=10)


def verify(cfg, info, db):
    path = cfg / "database"
    path.mkdir()
    (path / "connections.json").write_text(json.dumps([info]), encoding="utf8")
    tool, _ = build_script_tool(SimpleNamespace(name="demo", allow_custom_sql=True), {
        "tool_name": "move_stock", "title": "调整库存", "tables": ["stock"],
        "sql_params": [{"name": "qty", "type": "integer", "required": True}],
        "steps": [
            {"op": "update", "statement": "UPDATE stock SET n=n-:qty WHERE id=1", "expect_affected": 1},
            {"op": "update", "statement": "UPDATE stock SET n=n+:qty WHERE id=2", "expect_affected": 1},
        ],
    })
    declaration = cfg / "business_interfaces" / "interfaces.yaml"
    declaration.parent.mkdir()
    declaration.write_text(yaml.safe_dump({"tools": [tool]}), encoding="utf8")
    decl = load_interface_decls(declaration)["move_stock"]
    cur = db.cursor()
    cur.execute("CREATE TABLE stock(id INT PRIMARY KEY, n INT) ENGINE=InnoDB")
    cur.execute("INSERT INTO stock VALUES(1,10)")
    def balances():
        cur.execute("SELECT n FROM stock ORDER BY id")
        return [row[0] for row in cur.fetchall()]
    with local_engine(cfg) as call:
        result = call()
        assert result["error"]["rolled_back"] and result["error"]["step"] == 2, result
        assert balances() == [10]
        cur.execute("INSERT INTO stock VALUES(2,0)")
        result = call()
        assert result["success"] and balances() == [8, 2], result
        assert result["data"] == {"result": [{"changed": 1}]}, result
    # 第二行由独立连接锁住，先确认第一步已写入未提交数据，再放行。
    with connect(info, autocommit=False) as blocker:
        lock = blocker.cursor()
        lock.execute("SELECT n FROM stock WHERE id=2 FOR UPDATE")
        lock.fetchall()
        cur.execute("SET SESSION TRANSACTION ISOLATION LEVEL READ UNCOMMITTED")
        with ThreadPoolExecutor(1) as workers:
            deadline = TransactionDeadline(2)
            job = workers.submit(execute, decl, {"qty": 1}, cfg, deadline=deadline)
            try:
                for _ in range(80):
                    if balances() == [7, 2]:
                        break
                    time.sleep(.02)
                else:
                    raise AssertionError("第一步未按预期执行")
                time.sleep(2.1)
            finally:
                blocker.rollback()
            try:
                job.result(timeout=8)
            except TimeoutError:
                pass
            else:
                raise AssertionError("超时后未中止提交")
        assert balances() == [8, 2]
    print("PASS MySQL 8: MCP HTTP, input/output mapping, declaration, commit, failed assertion rollback, deadline rollback")


def main():
    env = dict(os.environ, MYSQL_PASSWORD=secrets.token_hex(24))
    cid = docker("run", "--rm", "-d", "--pull=never", "-p", "127.0.0.1::3306",
                 "-e", "MYSQL_RANDOM_ROOT_PASSWORD=yes", "-e", "MYSQL_DATABASE=demo",
                 "-e", "MYSQL_USER=demo", "-e", "MYSQL_PASSWORD", "mysql:8.0", env=env)
    try:
        port = int(docker("port", cid, "3306/tcp").split(":")[-1])
        info = dict(name="demo", host="127.0.0.1", port=port, username="demo",
                    password=env["MYSQL_PASSWORD"], database="demo")
        for attempt in range(60):
            try:
                db = connect(info)
                break
            except mysql.connector.Error:
                if attempt == 59:
                    raise
                time.sleep(1)
        with db, tempfile.TemporaryDirectory() as directory:
            verify(Path(directory), info, db)
    finally:
        docker("stop", "--time", "5", cid)


if __name__ == "__main__":
    main()
