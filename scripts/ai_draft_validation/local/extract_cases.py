"""用纯中文合成需求测试模型抽取，不向模型提供验收答案。"""
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "core-backend"))
from llm_utils import llm_json, read_model_config

QUESTIONS = [
    "订单可以产生哪些排产任务？",
    "每张订单必须至少产生一个排产任务。订单产生哪些排产任务？",
    "供应商可以供应哪些原材料？原材料可以存放在哪些仓库？",
]
PROMPT = """从业务问题中自主抽取对象关系。只返回 JSON 数组，每项字段为
source、relation、target、required。前三项分别是原文的中文主体名词、动词、客体名词，
不要带量词或介词。required 为布尔值，仅在明确要求每个主体至少关联一个客体时为 true。
逐个提取，不推测逆向关系，不增加原文没有的业务约束。"""


async def generate(folder):
    folder.mkdir(parents=True, exist_ok=False)
    config = read_model_config()
    for i, question in enumerate(QUESTIONS, 1):
        rows, _ = await llm_json(PROMPT, question, temperature=0, max_tokens=900,
                                 timeout=90, model_config=config)
        data = dict(model=config.model, question=question, rows=rows)
        (folder / f"q{i}.json").write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf8")
        print(data, flush=True)


if __name__ == "__main__":
    asyncio.run(generate(Path(sys.argv[1])))
