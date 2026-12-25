def run(params: dict) -> dict:
    """
    以时间窗为界，检查待生成故障事件是否与已有事件同编号或同设备/现象/原因且时间差在窗口内重复

    Params:
        candidateEvent: dict，待生成事件，包含 eventId、occurredAt、deviceId、phenomenonCode、causeCode
        existingEventSet: list，已有故障事件集，每条记录包含 eventId、occurredAt、deviceId、phenomenonCode、causeCode
        windowMinutes: int，时间窗（分钟），必须为非负整数

    Returns:
        dict: 统一信封结构，data 内包含 pass、reason、conflictCount、checkedCount、windowStart、windowEnd、unparsableEventIds、conflictingItems
    """
    import datetime

    candidate_event = params["candidateEvent"]
    existing_event_set = params["existingEventSet"]
    window_minutes = params["windowMinutes"]

    checked_count = len(existing_event_set)
    unparsable_event_ids = []
    conflicting_items = []
    window_start = ""
    window_end = ""

    time_format = "%Y-%m-%d %H:%M:%S"

    def parse_time(value):
        try:
            return datetime.datetime.strptime(value, time_format)
        except Exception:
            return None

    def format_time(dt):
        return dt.strftime(time_format)

    # ① 时间窗参数必须为非负整数（布尔值不视为合法整数）
    if isinstance(window_minutes, bool) or not isinstance(window_minutes, int) or window_minutes < 0:
        return {
            "success": True,
            "data": {
                "pass": False,
                "reason": "时间窗参数非法",
                "conflictCount": 0,
                "checkedCount": checked_count,
                "windowStart": "",
                "windowEnd": "",
                "unparsableEventIds": [],
                "conflictingItems": [],
            },
            "error": None,
        }

    # ② 待生成事件发生时间解析
    candidate_occurred_at_str = candidate_event.get("occurredAt")
    candidate_dt = parse_time(candidate_occurred_at_str)
    if candidate_dt is None:
        return {
            "success": True,
            "data": {
                "pass": False,
                "reason": "待生成事件发生时间无法解析",
                "conflictCount": 0,
                "checkedCount": checked_count,
                "windowStart": "",
                "windowEnd": "",
                "unparsableEventIds": [],
                "conflictingItems": [],
            },
            "error": None,
        }

    # 候选事件时间可解析且时间窗合法时，给出字面时间窗口边界
    window_start_dt = candidate_dt - datetime.timedelta(minutes=window_minutes)
    window_end_dt = candidate_dt + datetime.timedelta(minutes=window_minutes)
    window_start = format_time(window_start_dt)
    window_end = format_time(window_end_dt)

    # ③ 已有事件发生时间解析
    parsed_existing_events = []
    for item in existing_event_set:
        existing_occurred_at_str = item.get("occurredAt")
        existing_dt = parse_time(existing_occurred_at_str)
        if existing_dt is None:
            unparsable_event_ids.append(item.get("eventId", ""))
        else:
            parsed_existing_events.append((item, existing_dt))

    if unparsable_event_ids:
        return {
            "success": True,
            "data": {
                "pass": False,
                "reason": "存在{}条事件发生时间无法解析".format(len(unparsable_event_ids)),
                "conflictCount": 0,
                "checkedCount": checked_count,
                "windowStart": window_start,
                "windowEnd": window_end,
                "unparsableEventIds": unparsable_event_ids,
                "conflictingItems": [],
            },
            "error": None,
        }

    # ④ 已有事件集为空数组（且参数合法）直接通过
    if len(existing_event_set) == 0:
        return {
            "success": True,
            "data": {
                "pass": True,
                "reason": "已有事件集为空，未发现重复",
                "conflictCount": 0,
                "checkedCount": 0,
                "windowStart": window_start,
                "windowEnd": window_end,
                "unparsableEventIds": [],
                "conflictingItems": [],
            },
            "error": None,
        }

    # ⑤ 逐条比较
    candidate_event_id = candidate_event.get("eventId")
    candidate_device_id = candidate_event.get("deviceId")
    candidate_phenomenon_code = candidate_event.get("phenomenonCode")
    candidate_cause_code = candidate_event.get("causeCode")

    for item, existing_dt in parsed_existing_events:
        diff_seconds = abs((existing_dt - candidate_dt).total_seconds())
        diff_minutes = round(diff_seconds / 60.0, 2)

        conflict_type = None

        # 同编号优先，不受时间窗限制
        if item.get("eventId") == candidate_event_id:
            conflict_type = "同编号"
        else:
            same_device = item.get("deviceId") == candidate_device_id
            same_phenomenon = item.get("phenomenonCode") == candidate_phenomenon_code
            same_cause = item.get("causeCode") == candidate_cause_code
            if same_device and same_phenomenon and same_cause and diff_seconds <= window_minutes * 60:
                conflict_type = "时间窗内重复"

        if conflict_type is not None:
            conflicting_items.append({
                "eventId": item.get("eventId"),
                "occurredAt": item.get("occurredAt"),
                "deviceId": item.get("deviceId"),
                "phenomenonCode": item.get("phenomenonCode"),
                "causeCode": item.get("causeCode"),
                "timeDiffMinutes": diff_minutes,
                "conflictType": conflict_type,
            })

    if conflicting_items:
        parts = []
        for conflict in conflicting_items:
            parts.append(
                "{}（{}，相差{:.2f}分钟）".format(
                    conflict["eventId"],
                    conflict["conflictType"],
                    conflict["timeDiffMinutes"],
                )
            )
        reason = "存在{}条冲突事件：{}".format(len(conflicting_items), "、".join(parts))
        return {
            "success": True,
            "data": {
                "pass": False,
                "reason": reason,
                "conflictCount": len(conflicting_items),
                "checkedCount": checked_count,
                "windowStart": window_start,
                "windowEnd": window_end,
                "unparsableEventIds": [],
                "conflictingItems": conflicting_items,
            },
            "error": None,
        }

    return {
        "success": True,
        "data": {
            "pass": True,
            "reason": "未发现冲突事件",
            "conflictCount": 0,
            "checkedCount": checked_count,
            "windowStart": window_start,
            "windowEnd": window_end,
            "unparsableEventIds": [],
            "conflictingItems": [],
        },
        "error": None,
    }