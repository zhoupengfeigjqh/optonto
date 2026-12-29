"""交付图只取已写入 Turtle 的事实。"""

from services.draft_preview import preview

TTL = """
@prefix : <https://example.org/demo#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
:Device a owl:Class ; rdfs:label "设备"@zh ; rdfs:subClassOf :Asset, [a owl:Restriction; owl:onProperty :in; owl:someValuesFrom :Plant] .
:in a owl:ObjectProperty; rdfs:domain :Device; rdfs:range :Plant .
:code a owl:DatatypeProperty; rdfs:domain :Device .
"""


def test_delivery_graph_and_sources():
    q = {
        "id": "Q1",
        "terms": {
            "classes": [{"local_name": "Ghost"}],
            "object_properties": [{"local_name": "in"}, {"local_name": "candidate"}],
        },
    }
    result = preview(TTL, [q])
    assert [n["label"] for n in result["nodes"]] == ["Asset", "设备", "Plant"]
    assert result["objectCount"] == result["dataCount"] == 1
    assert result["nodes"][1]["dataProperties"][0]["label"] == "code"
    assert result["nodes"][1]["constraints"]
    assert {e["label"] for e in result["edges"]} == {"继承自", "in"}
    assert next(e for e in result["edges"] if e["label"] == "in")["questionIds"] == [
        "Q1"
    ]
    assert all(not e["questionIds"] for e in preview(TTL, [])["edges"])
