def run(params: dict) -> dict:
    """
    按当前工况标签对参数记录集逐条做阈值越限判定（只判定，不回写、不生成事件）。

    函数功能：该函数按当前工况标签筛选匹配的参数记录，执行严格的上下限越限判定，并只读返回越限明细、统计数量及因工况不匹配而被排除的参数编号。

    Params:
        parameterSet: list，参数记录列表，每条记录为字典，包含 parameterId、parameterName、
                      currentValue、normalLowerLimit、normalUpperLimit、conditionTag、unit
        currentConditionTag: str，当前工况标签，用于与记录的 conditionTag 做完全相等比较；
                             缺失/null/空串时无记录参与比较，全部记录进入 excludedParameterIds

    Returns:
        dict: {"success": True, "data": {"exceededItems": [...], "exceededCount": int,
              "comparedCount": int, "excludedParameterIds": [...]}, "error": None}
    """
    parameter_set = params["parameterSet"]
    current_condition_tag = params.get("currentConditionTag")

    if parameter_set is None:
        parameter_set = []

    tag_valid = isinstance(current_condition_tag, str) and current_condition_tag != ""

    exceeded_items = []
    excluded_parameter_ids = []
    compared_count = 0

    for record in parameter_set:
        parameter_id = record.get("parameterId")

        if not tag_valid:
            excluded_parameter_ids.append(parameter_id)
            continue

        record_tag = record.get("conditionTag")
        if record_tag is None or record_tag == "" or record_tag != current_condition_tag:
            excluded_parameter_ids.append(parameter_id)
            continue

        compared_count += 1
        current_value = record.get("currentValue")
        normal_lower = record.get("normalLowerLimit")
        normal_upper = record.get("normalUpperLimit")

        if current_value > normal_upper:
            exceed_direction = "越上限"
            deviation = current_value - normal_upper
        elif current_value < normal_lower:
            exceed_direction = "越下限"
            deviation = normal_lower - current_value
        else:
            continue

        exceeded_items.append({
            "parameterId": parameter_id,
            "parameterName": record.get("parameterName"),
            "currentValue": current_value,
            "normalLowerLimit": normal_lower,
            "normalUpperLimit": normal_upper,
            "unit": record.get("unit"),
            "exceedDirection": exceed_direction,
            "deviation": deviation,
        })

    return {
        "success": True,
        "data": {
            "exceededItems": exceeded_items,
            "exceededCount": len(exceeded_items),
            "comparedCount": compared_count,
            "excludedParameterIds": excluded_parameter_ids,
        },
        "error": None,
    }