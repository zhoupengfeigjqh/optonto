"""AI 初稿输入解析（全部本地处理，不联网、不外发内容）。

支持格式与限额来自共享契约（contract），预检与提交运行共用同一套解析规则：
- 问题：.json / .csv / .txt / .md 或在线粘贴文本，保留 original_id，内部 ID ASCII 开头并去重；
- 业务参考资料：按 glossary / reference / doc / constraints 分类解析，超长截断并给出警告；
- 输入指纹：规范化问题 + 业务参考资料文本 + base_uri 的规范化摘要，用于预检一致性、幂等与修改稿校验。
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from io import StringIO
from pathlib import Path
from urllib.parse import quote

from defusedxml import ElementTree
from rdflib import Graph, OWL, RDF, RDFS, URIRef

from errors import PayloadTooLargeError, UnprocessableError
from services.draft_contract import contract

ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
QUESTION_KEYS = ("value", "cq", "question", "competency_question", "text")
AUX_KEYS = ("glossary", "reference", "doc", "constraints")


def decode_original(filename: str, raw: bytes) -> str:
    """读取上传原件文本（用于 inputs/ 留存与重跑；解析失败由调用方按格式报错）。"""
    return _decode(raw, filename)


def _ext(filename: str) -> str:
    return Path(str(filename or "")).suffix.lower().lstrip(".")


def _decode(raw: bytes, filename: str = "") -> str:
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UnprocessableError(f"文件「{filename or '未命名'}」不是有效的 UTF-8 文本") from None
    if "\x00" in text:
        raise UnprocessableError(f"文件「{filename or '未命名'}」包含二进制内容，无法解析")
    return text


# ─── 问题解析 ────────────────────────────────────────────────────────────────


def _clean_text(value) -> str:
    if not isinstance(value, str):
        return ""
    # 展示文本保留原始标点（不做 NFKC，避免中文问号等被改写）；仅压缩空白
    return re.sub(r"\s+", " ", value).strip()


def _json_items(text: str) -> list[dict]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        raise UnprocessableError("JSON 问题文件无法解析，请检查 JSON 语法") from None
    if isinstance(data, dict):
        if "cqs" in data:
            data = data["cqs"]
        else:
            raise UnprocessableError("JSON 问题文件需为数组或包含 cqs 数组的对象")
    if not isinstance(data, list):
        raise UnprocessableError("JSON 问题文件格式不正确，应为问题数组")
    items = []
    for index, entry in enumerate(data, 1):
        if isinstance(entry, str):
            items.append({"original_id": None, "text": entry, "line": index})
        elif isinstance(entry, dict):
            value = next((entry.get(k) for k in QUESTION_KEYS if isinstance(entry.get(k), str)), None)
            if value is None:
                raise UnprocessableError(f"JSON 第 {index} 条问题缺少 value/cq/question 字段")
            original = entry.get("id", entry.get("original_id"))
            items.append({
                "original_id": str(original).strip() if original not in (None, "") else None,
                "text": value, "line": index,
            })
        else:
            raise UnprocessableError(f"JSON 第 {index} 条问题格式不正确")
    return items


def _csv_items(text: str) -> list[dict]:
    try:
        reader = csv.DictReader(StringIO(text), strict=True)
        fields = [str(name or "").strip() for name in (reader.fieldnames or [])]
        names = {name.lower(): name for name in fields}
        value_key = next((names[k] for k in QUESTION_KEYS if k in names), None)
        if not value_key:
            raise UnprocessableError("CSV 首行需包含 value/cq/question/competency_question 列")
        id_key = next((names[k] for k in ("id", "original_id") if k in names), None)
        items = []
        for row in reader:
            if not any(str(v or "").strip() for v in row.values()):
                continue
            items.append({
                "original_id": (str(row.get(id_key) or "").strip() or None) if id_key else None,
                "text": str(row.get(value_key) or ""),
                "line": reader.line_num,
            })
        return items
    except csv.Error:
        raise UnprocessableError("CSV 问题文件无法解析，请检查文件格式") from None


def _line_items(text: str) -> list[dict]:
    items = []
    for line_no, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        # 编辑稿使用显式题号，普通文本中的冒号和业务前缀仍属于题文。
        tagged = re.fullmatch(r"\[CQ:([^\]\r\n]+)\]\s+(.+)", stripped)
        items.append({"original_id": tagged.group(1) if tagged else None,
                      "text": tagged.group(2) if tagged else stripped, "line": line_no})
    return items


def _normalize(items: list[dict]) -> tuple[list[dict], list[str]]:
    warnings: list[str] = []
    if not items:
        raise UnprocessableError("未解析到有效问题，请至少提供 1 条问题")
    if len(items) > contract.MAX_QUESTIONS * 3:
        raise UnprocessableError(f"问题数量超过 {contract.MAX_QUESTIONS} 条上限")
    seen_texts: dict[str, int] = {}
    used_ids: set[str] = set()
    accepted: list[dict] = []
    for index, item in enumerate(items, 1):
        text = _clean_text(item.get("text"))
        line = item.get("line")
        where = f"第 {line} 行" if line else f"第 {index} 条"
        if not text:
            continue
        if len(text) > contract.MAX_QUESTION_CHARS:
            raise UnprocessableError(f"{where}问题超过 {contract.MAX_QUESTION_CHARS} 字符上限")
        key = contract.question_fingerprint(text)
        if key in seen_texts:
            warnings.append(f"{where}与第 {seen_texts[key]} 行问题重复，已忽略")
            continue
        seen_texts[key] = line or index
        original = item.get("original_id")
        if original is not None:
            original = str(original).strip() or None
        candidate = original if original and ID_RE.match(original) else None
        if candidate and candidate in used_ids:
            candidate = None
        if not candidate:
            seq = index
            while f"CQ{seq}" in used_ids:
                seq += 1
            candidate = f"CQ{seq}"
            if original:
                warnings.append(f"{where}原题标识「{original}」不符合 ASCII 标识或已重复，内部编号使用 {candidate}")
        used_ids.add(candidate)
        accepted.append({
            "id": candidate, "original_id": original or candidate,
            "line": line, "text": text,
            "fingerprint": key,
        })
        if len(accepted) > contract.MAX_QUESTIONS:
            raise UnprocessableError(f"问题数量超过 {contract.MAX_QUESTIONS} 条上限，请精简后再提交")
    if not accepted:
        raise UnprocessableError("未解析到有效问题，请至少提供 1 条问题")
    return accepted, warnings


def parse_question_file(filename: str, raw: bytes) -> tuple[list[dict], list[str]]:
    ext = _ext(filename)
    if ext not in contract.QUESTION_FORMATS:
        raise UnprocessableError(f"问题文件格式不支持：.{ext or '未知'}（支持 txt、md、csv、json）")
    text = _decode(raw, filename)
    if ext == "json":
        items = _json_items(text)
    elif ext == "csv":
        items = _csv_items(text)
    else:
        items = _line_items(text)
    return _normalize(items)


def parse_questions_text(text: str) -> tuple[list[dict], list[str]]:
    if not isinstance(text, str) or not text.strip():
        raise UnprocessableError("问题文本不能为空")
    if len(text) > contract.MAX_QUESTIONS * contract.MAX_QUESTION_CHARS * 2:
        raise UnprocessableError("问题文本过长，请使用文件上传")
    return _normalize(_line_items(text))


# ─── 业务参考资料解析 ────────────────────────────────────────────────────────────


def extract_reference_terms(text: str, ext: str) -> str:
    """本地解析参考本体，提取类/属性 IRI 与 label（作为优先复用候选，不联网）。"""
    fmt = "turtle" if ext == "ttl" else "xml"
    try:
        if fmt == "xml":
            ElementTree.fromstring(text, forbid_dtd=True)
        graph = Graph().parse(data=text, format=fmt, publicID="https://example.invalid/reference/")
    except Exception:
        raise UnprocessableError("参考本体无法解析，请检查 RDF/XML 或 Turtle 格式") from None
    terms = set()
    for kind in (OWL.Class, OWL.ObjectProperty, OWL.DatatypeProperty):
        short = str(kind).rsplit("#", 1)[-1]
        for entity in graph.subjects(RDF.type, kind):
            if isinstance(entity, URIRef):
                labels = sorted(str(v) for v in graph.objects(entity, RDFS.label))
                terms.add(f"{short} {entity} {' / '.join(labels)}".strip())
    if not terms:
        raise UnprocessableError("参考本体中未提取到类或属性声明")
    return "\n".join(sorted(terms))


def parse_aux_file(category: str, filename: str, raw: bytes) -> str:
    meta = contract.AUX_CATEGORIES.get(category)
    if not meta:
        raise UnprocessableError(f"未知的业务参考资料分类：{category}")
    ext = _ext(filename)
    if ext not in meta["formats"]:
        allowed = "、".join(sorted(meta["formats"]))
        raise UnprocessableError(f"{meta['label']}「{filename}」格式不支持：.{ext or '未知'}（支持 {allowed}）")
    text = _decode(raw, filename).strip()
    if not text:
        raise UnprocessableError(f"{meta['label']}「{filename}」内容为空")
    if category == "reference":
        return extract_reference_terms(text, ext)
    return text


def _validate_file_limits(files: list[tuple[str, str, bytes]]) -> None:
    if len(files) > contract.MAX_UPLOAD_FILES:
        raise PayloadTooLargeError(f"上传文件数量不能超过 {contract.MAX_UPLOAD_FILES} 个（含问题文件）")
    total = 0
    for _, filename, raw in files:
        if len(raw) > contract.MAX_FILE_BYTES:
            raise PayloadTooLargeError(f"文件「{filename or '未命名'}」超过 5 MiB 单文件上限")
        total += len(raw)
    if total > contract.MAX_TOTAL_BYTES:
        raise PayloadTooLargeError("上传文件总大小超过 40 MiB 上限")


def compute_input_fingerprint(questions: list[dict], aux: dict, base_uri: str = "") -> str:
    canonical = {
        "base_uri": str(base_uri or "").strip(),
        "questions": [[q["id"], q.get("original_id"), q["text"]] for q in questions],
        "aux": {key: str((aux or {}).get(key) or "") for key in AUX_KEYS},
    }
    raw = json.dumps(canonical, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def build_inputs(payload: dict, *, parse_file=None, cached_text=None) -> dict:
    """解析提交/预检载荷（已由路由层读取为普通字节/文本参数）。"""
    cqs_file = payload.get("cqs_file")
    cqs_text = (payload.get("cqs_text") or "").strip() if isinstance(payload.get("cqs_text"), str) else ""
    aux_uploads = list(payload.get("aux_files") or [])
    if cqs_file and cqs_text:
        raise UnprocessableError("问题文件与在线粘贴文本只能二选一")
    if not cqs_file and not cqs_text:
        raise UnprocessableError("请上传问题文件或粘贴问题文本")
    files_for_limit: list[tuple[str, str, bytes]] = []
    if cqs_file:
        files_for_limit.append(("questions", cqs_file[0], cqs_file[1]))
    for item in aux_uploads:
        files_for_limit.append((item["category"], item["filename"], item["bytes"]))
    _validate_file_limits(files_for_limit)

    if cqs_file:
        questions, warnings = (parse_file("questions", *cqs_file) if parse_file else parse_question_file(*cqs_file))
        warnings = list(warnings)
        source = {"kind": "file", "filename": cqs_file[0]}
    else:
        questions, warnings = cached_text or parse_questions_text(cqs_text)
        warnings = list(warnings)
        source = {"kind": "text", "filename": None}

    question_warnings = warnings.copy()
    aux_texts: dict[str, str] = {}
    aux_info: dict[str, dict] = {}
    stored_files: list[dict] = []
    if cqs_file:
        stored_files.append({"category": "questions", "filename": cqs_file[0],
                             "size": len(cqs_file[1])})
    by_category: dict[str, list[dict]] = {key: [] for key in AUX_KEYS}
    for item in aux_uploads:
        category = item["category"]
        if category not in by_category:
            raise UnprocessableError(f"未知的业务参考资料分类：{category}")
        parsed = (parse_file or parse_aux_file)(category, item["filename"], item["bytes"])
        by_category[category].append({"filename": item["filename"], "text": parsed,
                                      "size": len(item["bytes"])})
        stored_files.append({"category": category, "filename": item["filename"],
                             "size": len(item["bytes"])})
    for category in AUX_KEYS:
        entries = by_category[category]
        label = contract.AUX_CATEGORIES[category]["label"]
        if not entries:
            continue
        joined = "\n\n".join(f"【{entry['filename']}】\n{entry['text']}" for entry in entries)
        if category == "constraints":
            try:
                contract.build_aux_context({category: joined})
            except ValueError as error:
                raise UnprocessableError(str(error)) from None
        original_chars = len(joined)
        truncated = original_chars > contract.MAX_AUX_CHARS
        if truncated:
            joined = joined[:contract.MAX_AUX_CHARS]
            warnings.append(
                f"{label}共 {original_chars} 字符，超过 {contract.MAX_AUX_CHARS} 字符上限，"
                f"已截断（后 {original_chars - contract.MAX_AUX_CHARS} 字符不会发送给模型）")
        aux_texts[category] = joined
        aux_info[category] = {
            "label": label, "chars": len(joined), "original_chars": original_chars,
            "truncated": truncated, "files": [entry["filename"] for entry in entries],
        }
    base_uri = str(payload.get("base_uri") or "").strip()
    usage = {}
    preview = contract.build_aux_context(aux_texts, usage=usage)
    for category, omitted in usage.items():
        info = aux_info[category]
        info["prompt_omitted_chars"] = omitted
        if omitted:
            warnings.append(f"{info['label']}受模型输入预算限制，有 {omitted} 字符未纳入。")
    fingerprint = compute_input_fingerprint(questions, aux_texts, base_uri)
    return {
        "questions": questions, "warnings": warnings, "aux": aux_texts,
        "aux_preview": preview, "question_warnings": question_warnings,
        "aux_info": aux_info, "source": source, "stored_files": stored_files,
        "base_uri": base_uri, "input_fingerprint": fingerprint,
    }


def precheck_payload(parsed: dict, *, compact=False) -> dict:
    """预检响应：规范化题号、原行号、警告、可发送材料预览、输入指纹与限额。"""
    result = {
        "questions": parsed["questions"],
        "warnings": parsed["warnings"],
        "aux": parsed["aux_info"],
        "base_uri": parsed["base_uri"],
        "input_fingerprint": parsed["input_fingerprint"],
        "sendable": {
            "aux_preview": parsed["aux_preview"],
            "aux_prompt_budget_chars": contract.AUX_PROMPT_BUDGET_CHARS,
            "note": "提交后将把以上有效问题与业务参考资料发送至所选模型服务（按调用预算截断）；预检和本地检查不会外发内容。",
        },
        "limits": {
            "max_questions": contract.MAX_QUESTIONS,
            "max_question_chars": contract.MAX_QUESTION_CHARS,
            "max_aux_chars": contract.MAX_AUX_CHARS,
            "aux_prompt_budget_chars": contract.AUX_PROMPT_BUDGET_CHARS,
            "max_upload_files": contract.MAX_UPLOAD_FILES,
            "max_file_bytes": contract.MAX_FILE_BYTES,
            "max_total_bytes": contract.MAX_TOTAL_BYTES,
        },
    }
    if not compact:
        result["sendable"].update(
            questions=[{key: q[key] for key in ("id", "original_id", "line", "text")}
                       for q in parsed["questions"]], aux=parsed["aux_info"])
    return result


def default_base_uri(ontology_id: str) -> str:
    """按稳定本体 ID 生成默认命名空间（改名不变）；可在高级设置中被受控绝对 IRI 替换。"""
    return f"https://example.org/optonto/ontology/{quote(str(ontology_id), safe='')}#"


def validate_base_uri(value: str) -> str:
    text = str(value or "").strip()
    if not re.match(r"^https?://[^\s<>\"'#]+/?(?:#)?$", text):
        raise UnprocessableError("Base URI 必须是受控的绝对 IRI（http:// 或 https:// 开头，不含空白）")
    if len(text) > 300:
        raise UnprocessableError("Base URI 过长")
    return text
