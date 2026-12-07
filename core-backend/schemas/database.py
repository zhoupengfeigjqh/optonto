"""数据库连接的落盘模型。

独立模块：``schemas/__init__.py`` 已远超章程 II 的 500 行上限，新增模型不再堆进去。

只有落盘元素需要模型（读取清单时校验并丢弃损坏记录）；请求体按平台既有约定
以 ``dict`` 传入业务层，由 ``services.database_connections`` 校验并抛领域异常（400），
这样非法参数与业务规则的错误体完全同构，不会一半 422 一半 400。
"""

from pydantic import BaseModel, Field


class DatabaseConnection(BaseModel):
    """一条已保存的数据库连接（落盘形态，含 ``password``）。

    对外一律经 ``services.database_connections.public_view`` 投影，天然不含密码
    （spec FR-023：密码不出现在任何响应里）。
    """

    name: str = Field(..., description="连接名称（唯一，资源标识）")
    db_type: str = Field("mysql", description="数据库类型（当前仅 mysql）")
    host: str = Field(..., description="主机地址或域名")
    port: int = Field(3306, description="端口（1-65535）")
    username: str = Field(..., description="用户名")
    password: str = Field("", description="密码：仅用于建连，不对外回传")
    database: str = Field(..., description="已选定的数据库名")
    allow_custom_sql: bool = Field(False, description="是否允许在该连接上创建自定义 SQL 接口（默认关闭）")
    created_at: str = Field("", description="创建时间（UTC ISO8601）")
    updated_at: str = Field("", description="最后更新时间（UTC ISO8601）")
