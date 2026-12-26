"""核对离线 P11 结果，避免把 HTTP 200 或空响应当作检查通过。"""
import json
import sys
from pathlib import Path


def check(directory):
    expected = {"hasPriority", "drivesScheduling", "hasDetail", "priorityScore", "orderCode"}
    for name, wanted in [("clean", set()), ("missing", expected)]:
        data = json.loads((directory / (name + ".txt")).read_text("utf8"))
        if data["exceptions"] or data["numClasses"] != 8 or data["numPitfalls"] != len(wanted):
            raise ValueError(f"{name}: 无效报告或数量不符")
        if set(data["pitfalls"]) != ({"P11"} if wanted else set()):
            raise ValueError(f"{name}: 校验范围不符")
        actual = set()
        for item in data["pitfalls"].get("P11", []):
            if item["info"]["importance"] != "IMPORTANT":
                raise ValueError("P11 严重度不符")
            actual.update(r["uri"] for r in item["resources"])
        if actual != {"http://www.semanticweb.org/order-scheduling#" + key for key in wanted}:
            raise ValueError(f"{name}: P11 受影响属性与预期不符")
        print(name, "P11", len(actual), "OK")
    log = (directory / "tomcat.log").read_text("utf8", errors="replace")
    if not log or any(s in log for s in ["UnknownHostException", "ERROR ", "SEVERE", "Network is unreachable"]):
        raise ValueError("需检查 Tomcat 日志")


if __name__ == "__main__":
    check(Path(sys.argv[1]))
