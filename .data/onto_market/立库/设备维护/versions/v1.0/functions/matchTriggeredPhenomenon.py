def run(params: dict) -> dict:
    """
    将越限参数编号与故障现象定义集按触发参数匹配，返回匹配到的现象明细及数量，并标记未匹配和有歧义（一对多）的参数编号

    Params:
        exceededParameterIds: list，越限参数编号数组，元素为字符串；函数内部按值去重并保持输入顺序
        phenomenonSet: list，故障现象定义集，每条记录为字典，包含 phenomenonCode, phenomenonName, componentId, triggerParameterId

    Returns:
        dict: 统一信封结构，data 包含 matchedItems, matchedCount, unmatchedParameterIds, ambiguousParameterIds
    """
    exceeded_ids_raw = params["exceededParameterIds"]
    phenomenon_set = params["phenomenonSet"]

    if not isinstance(exceeded_ids_raw, list):
        return {
            "success": False,
            "data": None,
            "error": {"code": "INVALID_PARAMETER", "message": "exceededParameterIds 必须为数组"},
        }
    if not isinstance(phenomenon_set, list):
        return {
            "success": False,
            "data": None,
            "error": {"code": "INVALID_PARAMETER", "message": "phenomenonSet 必须为数组"},
        }

    for pid in exceeded_ids_raw:
        if not isinstance(pid, str):
            return {
                "success": False,
                "data": None,
                "error": {"code": "INVALID_PARAMETER", "message": "exceededParameterIds 元素必须为字符串"},
            }

    required_fields = ("phenomenonCode", "phenomenonName", "componentId", "triggerParameterId")
    for idx, rec in enumerate(phenomenon_set):
        if not isinstance(rec, dict):
            return {
                "success": False,
                "data": None,
                "error": {"code": "INVALID_PARAMETER", "message": "phenomenonSet 第 %d 条记录必须为对象" % idx},
            }
        for field in required_fields:
            if field not in rec or not isinstance(rec[field], str):
                return {
                    "success": False,
                    "data": None,
                    "error": {
                        "code": "INVALID_PARAMETER",
                        "message": "phenomenonSet 第 %d 条记录缺少或非法字段：%s" % (idx, field),
                    },
                }

    # 对越限参数编号按值去重并保持输入顺序
    seen = set()
    exceeded_ids = []
    for pid in exceeded_ids_raw:
        if pid not in seen:
            seen.add(pid)
            exceeded_ids.append(pid)

    # 按 triggerParameterId 分组，保持 phenomenonSet 中的原始顺序
    grouped = {}
    for rec in phenomenon_set:
        trigger_id = rec["triggerParameterId"]
        grouped.setdefault(trigger_id, []).append(rec)

    matched_items = []
    unmatched_parameter_ids = []
    ambiguous_parameter_ids = []

    for pid in exceeded_ids:
        recs = grouped.get(pid, [])
        if not recs:
            unmatched_parameter_ids.append(pid)
            continue
        if len(recs) >= 2:
            ambiguous_parameter_ids.append(pid)
        for rec in recs:
            matched_items.append(
                {
                    "phenomenonCode": rec["phenomenonCode"],
                    "phenomenonName": rec["phenomenonName"],
                    "componentId": rec["componentId"],
                    "triggerParameterId": rec["triggerParameterId"],
                }
            )

    data = {
        "matchedItems": matched_items,
        "matchedCount": len(matched_items),
        "unmatchedParameterIds": unmatched_parameter_ids,
        "ambiguousParameterIds": ambiguous_parameter_ids,
    }
    return {"success": True, "data": data, "error": None}