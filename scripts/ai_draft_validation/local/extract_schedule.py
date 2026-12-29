"""只向模型发送固定的合成调度需求。"""
import asyncio
import json
import sys
from pathlib import Path
from extract_cases import llm_json, read_model_config

QUESTIONS = [
    "生产订单（简称工单）必须至少生成一个排产任务。",
    "紧急工单是一种生产订单。",
    "工单的订单编号为字符串，计划数量为整数。",
    "排产任务可以占用哪些设备？",
    "机床是一种设备。设备的额定功率为十进制数。",
    "每个排产任务必须至少分配一名操作员。",
    "排产任务禁止分配任何操作员。",
    "操作员可以操作哪些机床？",
]
PROMPT = """提取每一条需求，保留矛盾双方，不裁决。返回 JSON 数组，每项固定五列
[题号整数,类型,主体,谓词,客体]。类型只能为 alias、subclass、attribute、optional、required、forbidden。
alias 主体为简称，客体为全称；subclass 主体为子类；这两种谓词均为空串。
attribute 主体仅填所属实体名，谓词仅填属性名（不填“为”，不含所属实体及“的”），客体为 string、integer 或 decimal。后三类分别是可以、至少一个、禁止，谓词用原文动词。
实体及属性名使用原文中文，明确的简称统一用全称，包含简称的其他名词保留原文。每行只写一条事实。"""


async def generate(path):
    config = read_model_config()
    rows, _ = await llm_json(PROMPT, json.dumps(dict(enumerate(QUESTIONS, 1)), ensure_ascii=False),
                             temperature=0, max_tokens=2200, timeout=120, model_config=config)
    with path.open("x", encoding="utf8") as output:
        json.dump(dict(model=config.model, questions=QUESTIONS, rows=rows), output,
                  ensure_ascii=False, indent=2)
    print(rows)


if __name__ == "__main__":
    asyncio.run(generate(Path(sys.argv[1])))

