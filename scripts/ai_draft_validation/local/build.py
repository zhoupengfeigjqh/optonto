"""从固定提交构建独立的离线检查镜像。工作目录仅用于公开源码和依赖。"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REVISIONS = {"Themis": "c0f0d9c8b79cdc23ab347c177f3863c012ee064f",
             "OOPS": "11572ea6b31cba29dd3f8a443e24311652f059de"}
MAVEN = (HERE / "Dockerfile").read_text().splitlines()[0].split()[1]


def build(root, name):
    revision = REVISIONS[name]
    src = root / name
    run = subprocess.check_call
    if not src.exists():
        run(["git", "init", str(src)])
        run(["git", "-C", str(src), "fetch", "--depth=1",
             f"https://github.com/oeg-upm/{name}.git", revision])
        run(["git", "-C", str(src), "checkout", "--detach", revision])
    git = ["git", "-C", str(src)]
    if subprocess.check_output(git + ["rev-parse", "HEAD"]).decode().strip() != revision:
        raise ValueError("源码提交不匹配")
    # 上游插件会自动格式化源码，在独立副本构建，避免污染缓存或带入未跟踪文件。
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "src.zip"
        run(git + ["archive", "--format=zip", "-o", str(archive), revision])
        work = Path(tmp) / "source"
        shutil.unpack_archive(archive, work)
        run(["docker", "run", "--rm", "-v", f"{work}:/src", "-w", "/src",
             "-v", "optonto-validator-maven:/root/.m2", MAVEN, "mvn", "-B", "-ntp",
             "clean", "package", "-Dmaven.test.skip=true"])
        package(work, name)


def package(src, name):
    web, = (src / "target").glob("*/WEB-INF")
    with tempfile.TemporaryDirectory() as tmp:
        for folder in ("lib", "classes"):
            shutil.copytree(web / folder, Path(tmp) / folder)
        for file in ("Dockerfile", "Offline.java"):
            shutil.copy(HERE / file, tmp)
        shutil.copy(HERE / (name + ".java"), Path(tmp) / "Engine.java")
        if name == "Themis":
            shutil.copy(HERE.parent / "CheckOntology.java", tmp)
        subprocess.check_call(["docker", "build", "--network=none", "-t",
                               f"optonto-{name.lower()}:offline", tmp])


if __name__ == "__main__":
    for tool in sys.argv[2:] or REVISIONS:
        build(Path(sys.argv[1]).resolve(), tool)

