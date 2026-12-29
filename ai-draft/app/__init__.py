"""AI 初稿引擎包初始化：把引擎根目录加入 sys.path 以便 import 共享契约 contract。"""
import sys
from pathlib import Path

_ENGINE_ROOT = Path(__file__).resolve().parents[1]
if str(_ENGINE_ROOT) not in sys.path:
    sys.path.insert(0, str(_ENGINE_ROOT))
