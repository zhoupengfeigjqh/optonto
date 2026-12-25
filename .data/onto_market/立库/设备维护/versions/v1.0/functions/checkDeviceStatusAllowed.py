def run(params: dict) -> dict:
    """
    判断目标设备的当前状态是否与场景配置的允许状态清单精确匹配
    Params:
        device: dict，设备记录，含 deviceId（设备编号）与 status（当前设备状态，取自 QueryDevice）
        allowedStatuses: list，状态字符串数组，由场景配置的允许判定的设备状态清单（如 ["运行"]），按完全相等匹配，区分大小写

    Returns:
        dict: 统一信封结构 {"success": True, "data": {"pass": bool, "reason": str, "deviceId": ..., "status": ..., "allowedStatuses": ...}, "error": None}
    """
    device = params["device"]
    allowed_statuses = params["allowedStatuses"]

    if not isinstance(device, dict):
        device = {}

    device_id = device.get("deviceId")
    status = device.get("status")

    def _build(pass_value: bool, reason: str) -> dict:
        return {
            "success": True,
            "data": {
                "pass": pass_value,
                "reason": reason,
                "deviceId": device_id,
                "status": status,
                "allowedStatuses": allowed_statuses,
            },
            "error": None,
        }

    # ① allowedStatuses 为空数组（或非数组/缺失均按空清单防御处理）
    if not isinstance(allowed_statuses, list) or len(allowed_statuses) == 0:
        return _build(False, "允许清单为空")

    # ② device.status 缺失、为 null 或为空字符串（非字符串同样视为不可用）
    if status is None or not isinstance(status, str) or status == "":
        return _build(False, "设备状态为空")

    # ③ 与 allowedStatuses 中某元素字符串完全相等（区分大小写，不做别名或模糊匹配）
    if any(isinstance(item, str) and item == status for item in allowed_statuses):
        return _build(True, f"设备状态“{status}”在允许清单内，允许判定")

    return _build(False, "当前状态不在允许清单内")