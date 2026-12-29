"""只在断网容器内执行本地引擎。stdout 仅输出结构化结果。"""
import json
import subprocess
import sys
from pathlib import Path


def scan(tool, xml, *args):
    if tool not in ("oops", "themis"):
        raise ValueError("未知工具")
    command = ["docker", "run", "--rm", "--pull=never", "-i", "--network=none",
               "--read-only", "--tmpfs", "/tmp:rw,nosuid,nodev,size=128m",
               "--cap-drop=ALL", "--security-opt=no-new-privileges", "--memory=1536m",
               "--pids-limit=128", "--cpus=2", "--log-driver=none",
               f"optonto-{tool}:offline", *args]
    result = subprocess.run(command, input=xml, capture_output=True, timeout=125)
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, command, stderr=result.stderr)
    return json.loads(result.stdout)


if __name__ == "__main__":
    print(json.dumps(scan(sys.argv[1], Path(sys.argv[2]).read_bytes(), *sys.argv[3:]),
                     ensure_ascii=False))
