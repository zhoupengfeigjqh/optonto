# 快速验证指南：阶段分片与阶段状态机

**Feature**: `018-stage-sharding` | **Date**: 2026-12-31

> 本指南用于实现完成后的本地验证（tasks 阶段执行后运行）。命令均在仓库根目录下的对应子目录执行。

## 1. 自动化验证

### 后端（core-backend）

```bash
cd core-backend
python -m pytest tests/test_stage_state.py tests/test_stage_flow.py tests/test_stage_prompt.py tests/test_stage_api.py -q
python -m pytest tests/ -q
```

预期：
- 新增测试全绿；接口集成测试覆盖 `/stage` 三动作（200/400/409/幂等）、`/chat` 说明未展示 400、`/export` 成功字段与各类 400、失败不改阶段状态。
- 既有测试（更新后）全绿：`test_chat_system_prompt.py`、`test_draft_refs.py`、`test_ontology_prompt.py`、`test_context_compactor.py`。
- 覆盖率检查（如项目有既有后端覆盖率命令则沿用）不得低于 80%。

### 前端（frontend）

```bash
cd frontend
npx vitest run src/components/Design/conversation-stage.test.ts src/components/Design/StageStepper.test.tsx \
  src/components/Design/StageIntroCard.test.tsx src/components/Design/StageNoticeCard.test.tsx \
  src/components/Design/ConversationMessages.test.tsx src/components/Design/ConversationExportModal.test.tsx \
  src/components/Design/ConversationValidateModal.test.tsx src/components/Design/ConversationChat.test.tsx
npx vitest run
```

预期：新增与既有组件测试全绿；`ConversationChat.tsx` 行数 ≤500；`frontend/vitest.config.ts` include 已登记全部新增模块且覆盖率阈值（80%）仍满足。

### 静态检查

```bash
cd frontend
npx tsc --noEmit
```

预期：无类型错误，无 `any` 新增；后端无新增 `open(` / 直连存储的 router 代码（按宪章 II 自查）。

## 2. 手工验收路径（启动 core-backend 与 frontend 后）

1. **新建线程 / 阶段说明**：进入人机定稿新建会话 → 阶段条显示 11 阶段，当前为「阶段0」，其余锁定；展示阶段说明（要做啥 / 进入条件 / 单元划分 / 退出条件）；输入框、发送、导出需求禁用并提示需先开始本阶段对话；直接调 `/chat` 返回 400。
2. **开始本阶段对话**：点击「开始本阶段对话」→ 输入解锁；发送消息 → 助手回复落盘且消息带 `阶段0` 归属；刷新页面后不再要求重新开始。
3. **导出与推进**：未选中助手回复时「导出需求」「验证」禁用并提示「请先点击助手回复右下角的 ○ 选中内容」；选中一条助手回复 → 导出弹窗字段与提示正确；分别尝试空内容、`data`、超长内容 → 报错且阶段不结束；合法导出 → 提示 `文档已生成: 订单排程_行为.md`、选中清空、当前阶段显示已导出结束、弹窗「需求已导出 · 是否进入下一阶段？」。
4. **取消停留与手动推进**：弹窗选「留在当前阶段」→ 输入保持锁定、出现「进入下一阶段」入口；此时点击已完成阶段（若有）提示需先进入下一阶段；点「进入下一阶段」→ 进入阶段1A 并展示阶段说明。
5. **顺序约束**：在阶段1A 尝试点击后续未解锁阶段 → 仅提示不可跳跃；直接请求跨阶段 `advance` / `modify` 未解锁目标 → 400，状态不变。
6. **查看 / 修改**：推进并完成到阶段2A 后，点击阶段0 → 弹窗二选一（取消 / 仅查看 / 修改（后续阶段失效））；仅查看 → 输入与导出锁定、出现「返回当前阶段」「修改本阶段」，刷新后自动回到当前阶段；修改 → 确认弹窗列出 阶段1A~阶段6，确认后立即回到阶段0、阶段1A~阶段6 全部失效不可点击，归属失效阶段的消息从聊天区消失、这些阶段导出的需求文档从需求汇总消失（目标阶段及之前阶段保留）；从阶段0 逐阶段重做，进入阶段1A 时自动解除其失效并展示说明。
7. **最终阶段回看**：逐阶段推进导出到阶段6 并导出 → 提示全流程结束；点击任意已完成阶段仍可仅查看或修改；修改阶段0 → 阶段1A~阶段6（含阶段6）再次失效。
8. **并发与幂等**：两个浏览器窗口打开同一线程；窗口 A 推进成功后窗口 B 用旧 `revision` 推进另一动作 → 409 提示「线程阶段状态已变化，请刷新后重试」；对同一已完成动作重复提交（相同 `from_stage`/目标）→ 200 且不重复推进。
9. **存量线程归一**：构造一份无 `stage_state`、消息无 `stage` 的旧 `.data.json` 打开 → 自动归一为阶段0 初始状态并落盘，界面无旧模式分支，可直接按阶段流程操作。
10. **提示词核对**（后端日志或单测）：在阶段1B 与阶段4A 分别发起一轮对话，检查系统提示词只含稳定前缀 + 该阶段片段 + 当前焦点 + 引用/摘要；阶段4A 片段含公共函数目录，阶段1B 不含；上下文压缩估算值随阶段变化；阶段1B/阶段4B 组装后系统提示词估算 ≤ 6,500 tokens 且相对基线 14,042 tokens 下降 ≥ 50%（SC-001）。

## 3. 回归检查

- 现有功能不回退：多选？本次仍为单选导出；清空对话、删除轮次、定稿验证、导出文档生成本体、需求汇总列表均正常。
- 旧提示词符号检索（应无结果）：

```bash
cd core-backend
rg "ANALYSIS_SYSTEM_PROMPT|阶段定稿|定稿轮" prompts services routers config.py
```
