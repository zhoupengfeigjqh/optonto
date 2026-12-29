"""仅向项目已配置模型发送固定的合成问题，输出暂存于独立目录。"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "core-backend"))
from llm_utils import llm_text, read_model_config


async def generate():
    config = read_model_config()
    xml, _ = await llm_text(
        "仅输出自包含 OWL 2 DL RDF/XML 文档，含 owl:Ontology、中文 rdfs:label、定义域和值域。"
        "仅 TBox，不写实例、导入、DTD 或外部实体。使用 http://www.semanticweb.org/order-scheduling# "
        "命名空间，订单 Order，排产任务 SchedTask，产生 drivesScheduling。不要增加未明确的强制规则。",
        "订单可以产生哪些排产任务？", temperature=0, max_tokens=1800, timeout=90, model_config=config)
    if not xml:
        raise RuntimeError("模型未返回初稿")
    with Path(sys.argv[1]).open("x", encoding="utf8") as output:
        output.write(xml)
    print(config.model, "OK")


if __name__ == "__main__":
    asyncio.run(generate())

