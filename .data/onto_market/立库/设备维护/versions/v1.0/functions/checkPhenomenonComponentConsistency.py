def run(params: dict) -> dict:
    """
    校验故障现象定义中"声明部件"与"触发参数推导部件"的一致性。
    Params:
        phenomenonSet: list，故障现象记录列表，每条包含 phenomenonCode, componentId, triggerParameterId
        parameterSet: list，参数记录列表，每条包含 parameterId, sensorId
        sensorSet: list，传感器记录列表，每条包含 sensorId, installComponentId

    Returns:
        dict: 统一信封结构，data 含 pass, reason, checkedCount, invalidCount, invalidItems
    """
    phenomenon_set = params["phenomenonSet"]
    parameter_set = params["parameterSet"]
    sensor_set = params["sensorSet"]

    # 同一 parameterId 或 sensorId 出现多条时取靠前第一条
    parameter_index = {}
    for p in parameter_set:
        pid = p.get("parameterId")
        if pid is not None and pid not in parameter_index:
            parameter_index[pid] = p

    sensor_index = {}
    for s in sensor_set:
        sid = s.get("sensorId")
        if sid is not None and sid not in sensor_index:
            sensor_index[sid] = s

    checked_count = 0
    invalid_items = []
    violation_type_counts = {}

    for phenomenon in phenomenon_set:
        checked_count += 1

        phenomenon_code = phenomenon.get("phenomenonCode", "")
        declared_component_id = phenomenon.get("componentId", "")
        trigger_parameter_id = phenomenon.get("triggerParameterId", "")

        parameter = parameter_index.get(trigger_parameter_id)
        if parameter is None:
            invalid_items.append(
                {
                    "phenomenonCode": phenomenon_code,
                    "triggerParameterId": trigger_parameter_id,
                    "sensorId": "",
                    "declaredComponentId": declared_component_id,
                    "derivedComponentId": "",
                    "violationType": "触发参数未找到",
                }
            )
            violation_type_counts["触发参数未找到"] = (
                violation_type_counts.get("触发参数未找到", 0) + 1
            )
            continue

        sensor_id = parameter.get("sensorId", "")
        sensor = sensor_index.get(sensor_id)
        if sensor is None:
            invalid_items.append(
                {
                    "phenomenonCode": phenomenon_code,
                    "triggerParameterId": trigger_parameter_id,
                    "sensorId": sensor_id,
                    "declaredComponentId": declared_component_id,
                    "derivedComponentId": "",
                    "violationType": "传感器未找到",
                }
            )
            violation_type_counts["传感器未找到"] = (
                violation_type_counts.get("传感器未找到", 0) + 1
            )
            continue

        derived_component_id = sensor.get("installComponentId", "")
        if derived_component_id != declared_component_id:
            invalid_items.append(
                {
                    "phenomenonCode": phenomenon_code,
                    "triggerParameterId": trigger_parameter_id,
                    "sensorId": sensor_id,
                    "declaredComponentId": declared_component_id,
                    "derivedComponentId": derived_component_id,
                    "violationType": "部件不一致",
                }
            )
            violation_type_counts["部件不一致"] = (
                violation_type_counts.get("部件不一致", 0) + 1
            )
            continue

    invalid_count = len(invalid_items)
    pass_flag = invalid_count == 0

    if pass_flag:
        reason = (
            "全部故障现象的声明部件与触发参数推导部件一致（共检查%d条）" % checked_count
        )
    else:
        parts = []
        for vtype in ("触发参数未找到", "传感器未找到", "部件不一致"):
            if vtype in violation_type_counts:
                parts.append("%s%d条" % (vtype, violation_type_counts[vtype]))
        detail_txt = "；".join(
            "%s %s（%s），声明部件%s，推导部件%s"
            % (
                item["phenomenonCode"],
                item["violationType"],
                item["triggerParameterId"],
                item["declaredComponentId"],
                item["derivedComponentId"],
            )
            for item in invalid_items
        )
        reason = "存在%d条故障现象不合格（%s）：%s" % (
            invalid_count,
            "、".join(parts),
            detail_txt,
        )

    return {
        "success": True,
        "data": {
            "pass": pass_flag,
            "reason": reason,
            "checkedCount": checked_count,
            "invalidCount": invalid_count,
            "invalidItems": invalid_items,
        },
        "error": None,
    }