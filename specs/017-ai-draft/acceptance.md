# AI 初稿验收对照与实测记录

- 日期：2026-12-26
- 依据：`方案.md`（285 行修订版，唯一开发与验收依据）与 `ai-draft-demo.html`（交互与视觉基准）；验证工具参考 MASEO（https://github.com/oeg-upm/maseo）本地化路线。
- 结论范围：八阶段引擎、`terms` 三个独立子调用、core 服务/路由/队列/归档、前端工作区与部署配置均已完成并通过对应用例；真实在线模型（`deepseek-flash`）的完整流程已通过 nginx 实际入口实测成功，Ollama 与剩余边界项、业务人员试用（门槛 A）尚未执行，见第 4、7 节。

## 1. 交付物清单

| 层 | 位置 | 职责 |
|---|---|---|
| 共享契约 | `ai-draft/contract.py` | 8 阶段键、terms 三个子调用、任务/交付状态、可行下载清单、ZIP 清单、限额、OOPS! 白名单、摘要与指纹的唯一权威定义；core 通过 `services/draft_contract.py` 加载同一文件 |
| 引擎（Python 3.11 隔离服务） | `ai-draft/app/`（`main.py` 内部 HTTP、`workflow.py` LangGraph 状态图、`agents.py` 八角色、`tools.py` 六项本地检查适配、`axioms.py`、`rules.py`、`compiler.py`、`coverage.py`、`claro.py` + `claro_templates_zh.txt` / `claro_templates_en.txt`、`report.py`、`package.py`、`workspace.py`、`context.py`、`normalizers.py`、`llm.py`、`prompts.py`、`engine_checks.py`、`config.py`） | 只写任务工作区；断点恢复、inflight 中断判定、修正上限与全量复检、交付状态判定；CLaRO 双语（中文默认/英文 MASEO 原文）模板加载与原子模板注入 |
| OOPS! 隔离执行单元 | `ai-draft/oops/server.py` | 仅内网 HTTP；规则白名单校验；在断网一次性容器运行 `optonto-oops:offline` |
| core 服务层 | `core-backend/services/ai_draft.py`、`ai_draft_views.py`、`ai_draft_local.py`、`ai_draft_payload.py`、`ai_draft_queue.py`、`draft_store.py`、`draft_inputs.py`、`draft_model.py`、`draft_engine_client.py`、`draft_contract.py` | 归属校验、写侧业务规则、读侧视图、单执行队列与恢复、本地终态落盘、引擎/模型边界适配 |
| core 路由 | `core-backend/routers/ai_draft.py`（`main.py` 注册、`lifespan` 启动队列） | 只收参、调用服务、返回响应；multipart 与旧版 JSON 兼容 |
| 前端 | `frontend/src/components/Design/AiDraft.tsx`（容器）、`ai-draft/` 下 `RunView.tsx`、`ComposeForm.tsx`、`ModeSelector.tsx`、`RunHeader.tsx`、`RunProgress.tsx`、`ReviewPanel.tsx`、`ArtifactsPanel.tsx`、`ConceptMap.tsx`、`HistorySidebar.tsx`、`ui.tsx`、`types.ts`、`constants.ts`、`format.ts`、`model.ts`、`api.ts`、`sse.ts`、`compose.ts` | 表单、生成模式、审阅、关系图、历史、过程与产物、SSE 订阅分离实现 |
| 入口接线 | `frontend/src/app/design/[id]/page.tsx`（入口与 `buildTab` 白名单）、`DesignContent.tsx`（在 `hasVersion` 版本判断外渲染） | 无版本与已部署本体都可使用 |
| 部署 | `docker-compose.yml`（`optonto-ai-draft`、`optonto-oops`、core 的 `AI_DRAFT_URL`）、`ai-draft/Dockerfile`、`ai-draft/oops/Dockerfile`、`core-backend/Dockerfile`（复制共享契约）、`nginx/nginx.conf`（仅 AI 初稿路径 `client_max_body_size 45m`，SSE 保持关闭缓冲） | 引擎与 OOPS 仅内网、不发布宿主端口；工作区独立卷持久化 |
| 离线检查镜像 | `scripts/ai_draft_validation/local/build.py`、`local/Dockerfile`、`local/README.md` | 固定提交构建 `optonto-oops:offline`、`optonto-themis:offline`（Java 17）；仅本地断网容器运行 |
| 覆盖率门禁 | `frontend/vitest.config.ts`（AI 初稿 16 个模块进 include，阈值 80）、`core-backend/.coveragerc.ai-draft`、`ai-draft/.coveragerc`、`core-backend/requirements-dev.txt`、`ai-draft/requirements-dev.txt` | 三个可执行层各有配置文件与阈值 |

## 2. 方案条目 → 实现 → 测试对照

### §1 用户路径

| 方案条目 | 实现 | 测试（用例） |
|---|---|---|
| 输入业务问题：每行一题、示例、TXT/CSV/JSON/MD、空行注释不计数、错误定位、保留输入 | `draft_inputs.py`、`ComposeForm.tsx`、`ai-draft/model.ts`（`parseDataBlock` 等） | `tests/test_ai_draft.py::test_parse_question_formats`、`ai-draft/model.test.ts`（解析数据块/规则/差异）、`ComposeForm.test.tsx`（下载模板、上传问题、校验） |
| 预检：本地列出有效问题/重复/截断/发送范围，不调用模型，点击生成才入队 | `draft_inputs.py`（`build_inputs`/`precheck_payload`）、`ComposeForm.tsx` 预检区块、`POST /precheck` | `test_precheck_endpoint`、`test_limits_and_reference`、`ComposeForm.test.tsx`（预检展示、幂等键重试、上游失败禁用提交） |
| 生成：排队显示、八阶段步骤条、展开详情与工具报告、离开/取消/刷新/恢复/重试 | `ai_draft_queue.py`、`RunHeader.tsx`、`RunProgress.tsx`、`AiDraft.tsx`、SSE + 3 秒快照兜底 | `test_queue_execute_mirrors_engine`、`test_recover_enqueues_active_runs`、`test_execute_job_cancel_heartbeat_and_workspace_lost`、`RunProgress.test.tsx`、`RunHeader.test.tsx`、`AiDraft.test.tsx`（运行中 SSE/取消/重跑） |
| 审阅：待确认项优先、原题→子题→术语→公理→测试可追溯、技术通过与业务确认分开 | `ReviewPanel.tsx`、`ConceptMap.tsx`、`ai-draft/model.ts` | `ReviewPanel.test.tsx`、`ConceptMap.test.tsx`、`model.test.ts` |
| 修改后重新生成：改动标明未生效、禁止导出旧摘要、新建任务、旧任务不可变、失败保留草稿、允许“暂不确定” | `ReviewPanel.tsx`（`onDirtyChange`/差异）、`AiDraft.tsx`（`handleRevise`）、`ai_draft.py`（`parse_decisions`/父任务复用） | `ReviewPanel.test.tsx`（未生效禁用摘要/回传决定/失败保留）、`AiDraft.test.tsx`（改选提交父任务决定并切新任务）、`test_parent_revision_reuses_inputs`、`test_create_run_parent_errors_and_reuse` |
| 继续使用：复制摘要含题号/结论/待确认/验证范围、只导航不自动发送；合规下载；包内无原件日志 | `ai-draft/format.ts`（`buildSummary`）、`ArtifactsPanel.tsx`、`ai_draft_views.py`（`file_content`/`download_zip`） | `format.test.ts`（生成验证范围摘要）、`ArtifactsPanel.test.tsx`、`test_download_whitelist_by_delivery`、`test_views_boundaries` |

### §2 业务语义与必测案例

| 方案条目 | 实现 | 测试 |
|---|---|---|
| 订单排程与数量约束：可选/至少一个/暂不确定、不得隐式删除强制规则 | `ai-draft/axioms.py`（`derive_axioms`）、`ai-draft/rules.py`、`core-backend/services/draft_inputs.py` | `app/test_rules.py::test_derive_axioms_default_optional_and_decisions`、`test_derive_axioms_mandatory_forbidden_and_clarifications`、`app/test_engine.py::test_constraints_kept_blocks_locked_relation_removal_or_weak_atomic_change` |
| 设备故障与订单延期：拆解候选子问题、区分原文/推断/确认、澄清入口、无有效内容进入“需要澄清”且不虚报通过 | `app/agents.py::stage_atomize`、`app/compiler.py`、`app/coverage.py`、`app/workflow.py`、`ReviewPanel.tsx`、`ConceptMap.tsx` | `app/test_engine.py::test_workflow_needs_clarification_without_effective_content`、`app/test_rules.py::test_normalize_atoms_and_tests`、`app/test_rules.py::test_compiler_answer_coverage_and_statuses`、`ConceptMap.test.tsx`（空图澄清提示）、`ReviewPanel.test.tsx`（澄清项确认/否认/暂不确定/补充） |
| 术语与证据：稳定标识与映射、逐题区分“已提取/待确认/已确认/已写入/已验证”、模型推断不能替用户确认 | `app/agents.py::stage_terms`（三子调用）、`app/coverage.py`、`ReviewPanel.tsx` | `app/test_rules.py::test_terms_normalization_and_binding`、`app/test_engine.py::test_custom_options_disable_term_subcalls_and_tests`、`RunProgress.test.tsx`（terms 展开三子调用）、`ReviewPanel.test.tsx` |
| 具体订单实时状态需实例数据、不得把编号建成类、空谓词可补充上下文 | `app/agents.py`、`app/compiler.py`、`app/rules.py`、`ReviewPanel.tsx`（可补充） | `app/test_rules.py`（澄清与默认规则）、`ReviewPanel.test.tsx`（澄清项补充说明） |

### §3 工程契约

| 方案条目 | 实现 | 测试 |
|---|---|---|
| 归属校验 `include_pending=True`、引擎只写工作区、core 归档 `ai_drafts/`、不写 versions/部署 | `draft_store.py`、`ai_draft_queue.py`、`ai-draft/app/workspace.py`、`app/package.py` | `test_submit_snapshot_cancel_delete_flow`、`test_queue_execute_mirrors_engine`、`test_recover_enqueues_active_runs` |
| 在线模型复用 `llm_utils.read_model_config`；Ollama 需 `AI_DRAFT_OLLAMA_URL` + `AI_DRAFT_OLLAMA_MODEL`；不静默切换；不记录密钥 | `draft_model.py`、`llm_utils.py`、`ai-draft/app/llm.py` | `test_draft_model_online_and_invalid`、`test_draft_model_ollama_status`、`app/test_llm.py`（四条：提供方错误/在线路径/Ollama 路径与无 Authorization）、`test_model_not_configured` |
| 阶段枚举/状态映射/交付判定唯一权威；禁止按中文提示文本判断下载 | `ai-draft/contract.py`、`app/package.py`、`ai_draft_views.py` | `app/test_rules.py::test_contract_delivery_matrix`、`test_download_whitelist_by_delivery`、`test_failed_run_only_report` |
| POST /precheck 返回规范化题号/原行号/警告/可发送预览/指纹，提交重校验 | `draft_inputs.py`、`routers/ai_draft.py`、`ai_draft.py` | `test_precheck_endpoint`、`test_idempotency_and_fingerprint`、`test_parse_options_and_decisions_edges` |
| GET /runs/{id}/editable-input 返回可编辑问题/规则/可复用附件/需重传清单，不暴露磁盘路径 | `ai_draft_views.py::editable_input`、`AiDraft.tsx::handleEditInput` | `test_submit_snapshot_cancel_delete_flow`、`test_views_boundaries`、`AiDraft.test.tsx`（载入原问题预填与提示） |
| POST /runs 支持 parent_run_id/decisions/指纹/幂等键；决定绑定稳定 ID/指纹/规则 | `ai_draft.py`、`ai_draft_payload.py` | `test_parent_revision_reuses_inputs`、`test_create_run_parent_errors_and_reuse`、`test_idempotency_and_fingerprint`、`test_decisions_and_options_validation` |
| 快照含 last_event_id/artifact_status/checks/questions；统计只读最终文件 | `ai_draft_views.py::decorate_snapshot`、`app/package.py`、`app/report.py` | `test_download_whitelist_by_delivery`、`test_views_boundaries`、`app/test_rules.py::test_contract_delivery_matrix` |
| SSE 按游标补发、Last-Event-ID、按序号去重、切换清空、取消与终态互斥、排队/运行期间阻止改名与删除 | `ai_draft_views.py::iter_events`、`routers/ai_draft.py`、`sse.ts`、`ai_draft.py`、`routers/ontologies.py`、`routers/scenarios.py` | `test_sse_replay_and_cursor`、`test_router_rerun_body_variants_and_cursor`、`sse.test.ts`、`test_rerun_and_guard`、`test_delete_and_guards`、`AiDraft.test.tsx`（SSE 终态刷新） |

### §4 质量与数据边界

| 方案条目 | 实现 | 测试 |
|---|---|---|
| 必须通过才能导出主文件：最终解析、公理/个体检查、OWL2 DL、逻辑一致性、OWL/TTL 图等价；修正后全量复检 | `app/workflow.py::stage_validate`、`app/tools.py`（syntax_check/tbox_guard/hermit/themis）、`app/execution` 校验前快照与工作副本（`app/agents.py::stage_generate`） | `test_workflow_happy_path_passed_auto`、`test_workflow_not_compliant_when_mandatory_tool_fails`、`test_validate_correction_applies_and_runs_full_verify`、`app/test_tools.py::test_syntax_check_and_tbox_guard_pass_and_equivalent`、`test_syntax_and_tbox_reject_imports_and_individuals`、`test_tbox_guard_rejects_invalid_axioms_and_dangling_refs`、`test_hermit_consistency_status_mapping`、`test_hermit_consistency_expectations` |
| 允许出稿并提示：可选工具不可用、无有效测试、部分语法、中文缺词、覆盖缺失；无测试不算通过；逐题核对术语、绑定关系和子题，零术语题仅有来源引用不算覆盖 | `app/coverage.py`、`app/package.py`、`app/tools.py`（`themis_test`）、`ai-draft/contract.py` | `test_themis_test_disabled_and_unsupported`、`test_themis_test_pass_and_verdict_mapping`、`test_themis_test_batch_failure_isolated_per_expression`、`test_themis_test_unsupported_mixed_with_passed`、`app/test_rules.py::test_compiler_answer_coverage_and_statuses`、`test_coverage_zero_term_fallback_and_tool_verdict` |
| 离线验证：固定版本与校验值、仅本地 Themis、Absent/Undefined/空响应/异常不算通过 | `scripts/ai_draft_validation/local/`（固定提交、`Offline.java`/`Themis.java`/`OOPS.java`）、`app/tools.py`、`ai-draft/app/config.py`（`AI_DRAFT_THEMIS_ENABLED`） | `test_themis_supported_syntax_and_markers`、`test_themis_test_pass_and_verdict_mapping`、`test_hermit_consistency_expectations` |
| OOPS! 白名单 29 条、禁 P37/39/40/41/未知/空集、断网本地执行；Critical/Important 判 `fail` 触发修正、Minor 仅 `pass` 提示；P10 按业务域降级为仅提示（明细标 `→提示`）；`code` 保留 flavor、`rule` 为纯编号、保留 `accomp`；结构畸形/`exceptions` 判 `tool_error`；建议不改强制公理 | `ai-draft/contract.py`（`OOPS_ALLOWED/OOPS_FORBIDDEN/OOPS_ADVISORY_RULES`）、`ai-draft/oops/server.py`、`app/tools.py` | `app/test_tools.py::test_validate_oops_rules_whitelist`、`test_oops_scan_rejects_unavailable_and_maps_findings`、`app/test_chain_validate.py`（严重度/降级/flavor/accomp/畸形负载/截断边界）、`oops/test_server.py` |
| 网络隔离：断网容器、禁公网出站、联网尝试终止并记未验证 | `app/tools.py`（`--network=none`、`--pull=never`、`--read-only`、`--cap-drop=ALL`）、`oops/server.py` | `test_scan_runs_offline_container_and_maps_errors`、`RunHeader`/`RunProgress`/`ArtifactsPanel` 的跳过原因与不可用展示 |
| 数据管理：上传 8 个、单文件 5 MiB、合计 40 MiB，中文超限提示；只给模型适配层密钥；草稿目录不入 Git | `draft_inputs.py`、`routers/ai_draft.py`（`_read_upload`）、`nginx/nginx.conf`（45 MiB）、`.gitignore`（`ai_drafts/`）、`draft_model.py`/`ai-draft/app/llm.py` | `test_limits_and_reference`、`test_router_preview_input_compat`、`test_precheck_endpoint`（大文件/非法格式） |

### §5 交付与验收门槛

| 门槛 | 状态 | 依据 |
|---|---|---|
| A 业务验证（5 位业务人员试用） | **未实测**（需真实业务人员） | 见第 7 节 |
| B 技术验证（离线正反例、缺词、空测试、个体断言、强制关系误加） | 自动化用例通过；真实模型/Ollama 烟测未实测 | `app/test_tools.py`、`app/test_rules.py`、`app/test_engine.py`、`tests/test_ai_draft*` |
| C 最小贯通（core/路由/设计页/输入/审阅/历史/无版本可用/不重复/历史可恢复） | 自动化用例通过；Docker 端到端待复跑 | 第 5 节测试；`test_router_json_and_form_errors`、`AiDraft.test.tsx`、`test_recover_enqueues_active_runs`、`test_parent_revision_reuses_inputs` |
| D 文件与上线（nginx 余量、预检、附件、下载、清理、隔离、取消、重启、覆盖率 ≥80%） | 配置与自动化用例已就绪；经实际入口的端到端待复跑；覆盖率达标 | 第 4、5 节；`nginx/nginx.conf`、`test_download_whitelist_by_delivery`、`test_cancel_run_branches`、`test_worker_loop_and_lifespan` |

### §6 结果页与可用性

| 方案条目 | 实现 |
|---|---|
| 历史任务、新建表单、当前工作区分离；选中历史显示原始输入/模型/时间/状态 | `HistorySidebar.tsx`、`ComposeForm.tsx`、`AiDraft.tsx`、`RunView.tsx`（`InputPreview` 展示提交时保存的原题、预检提示与说明）、`RunHeader.tsx` |
| 步骤条对应 8 阶段，`terms` 一格展开三子调用；记录起止/耗时/重试/告警/失败或跳过原因；复用显示来源不伪造次数 | `RunProgress.tsx`、`RunHeader.tsx`（外层四阶段 `PhaseProgress`）、`format.ts`（`PHASES`/`phaseState`） |
| 详情：逐题覆盖、术语绑定、公理与测试、六项校验矩阵、时间线、OWL/TTL/报告预览；键盘可用列表视图；候选关系统一用文字/线型 | `ReviewPanel.tsx`、`RunProgress.tsx`（矩阵与事件）、`ArtifactsPanel.tsx`（预览页签与下载）、`ConceptMap.tsx`（文字+线型+列表）、`ui.tsx`（焦点可见/Btn） |
| 默认展示结构图和待确认问题；节点/问题互定位；图与列表共享结构化映射 | `ConceptMap.tsx`、`ai-draft/model.ts`（`buildGraph`） |
| 修改独立记录、父任务/差异/中文说明；历史按主题/时间/状态；失败保留输入；提交前披露发送范围；复制用户主动 | `ReviewPanel.tsx`（差异与草稿）、`HistorySidebar.tsx`、`RunHeader.tsx`、`ComposeForm.tsx`（披露文案）、`AiDraft.tsx`（复制仅点击触发） |
| 生成模式：标准 / 快速 / 自定义 + 5 个环节开关（`atomic`/`identification`/`refinement`/`axioms`/`tests`）+ CLaRO 模板语言（中文默认 / English），预检与提交携带 `mode`/`options`/`claro_lang`，编辑输入可还原 | `ModeSelector.tsx`、`ComposeForm.tsx`、`compose.ts`（`initialModeOptions`/`submitOptions`）、`AiDraft.tsx`（`ComposeSeed`）、`constants.ts`（`MODE_CHOICES`/`OPTION_ITEMS`/`CLARO_LANG_CHOICES`） | `ModeSelector.test.tsx`、`compose.test.ts`、`ComposeForm.test.tsx`（快速/自定义提交与种子还原、CLaRO 语言下拉默认中文与切换提交）、`AiDraft.test.tsx`、`AiDraft` 后端 `_parse_options` 用例、`test_claro_lang_validation_and_payload` |

### §7 工程架构（8 阶段 + 8 角色）

| 阶段 / Agent | 实现位置 | 测试 |
|---|---|---|
| `input` 输入解析 | `app/agents.py::stage_input`、`app/workspace.py`、`app/context.py` | `test_workflow_happy_path_passed_auto`、`test_parse_json_and_aux_context` |
| `atomize` CQ 原子化（`CQAtomization`，失败透传记警告） | `app/agents.py::stage_atomize` | `test_normalize_atoms_and_tests`、`test_workflow_needs_clarification_without_effective_content` |
| `terms` 术语精炼：`TermExtraction` → `TermIdentification` → `TermRefinement` | `app/agents.py::stage_terms`、`app/normalizers.py` | `test_terms_normalization_and_binding`、`test_custom_options_disable_term_subcalls_and_tests`、`RunProgress.test.tsx`、`format.test.ts` |
| `axioms` 公理生成（`AxiomGeneration`） | `app/agents.py::stage_axioms`、`app/axioms.py` | `test_derive_axioms_default_optional_and_decisions`、`test_derive_axioms_mandatory_forbidden_and_clarifications` |
| `tests` 测试生成（`TestGeneration`，禁用时 skip） | `app/agents.py::stage_tests`、`app/test_rules.py` | `test_fast_mode_skips_tests_and_themis`、`test_themis_supported_syntax_and_markers` |
| `generate` TBox 生成（`OntoGeneration`，Answer JSON → RDF/XML，`draft_initial.owl` + 工作副本） | `app/agents.py::stage_generate`、`app/compiler.py` | `test_compiler_answer_coverage_and_statuses`、`test_workflow_happy_path_passed_auto` |
| `validate` 校验闭环（六项检查顺序；单轮闭环，`TOOL_RETRIES` 为每工具最大修正次数默认 1，`LOOP_ROUNDS` 默认 1；loop 有 `fail` 即使已修正也全量 `verify` 且禁修正，verify 后即结束；`OntoCorrection` 受控补充公理；OOPS `fail` 等非强制工具 `fail` 拦截 `passed_auto` 落 `pending_review`；工具异常不触发模型修正） | `app/workflow.py::stage_validate`、`app/tools.py`、`app/normalizers.py::normalize_correction`、`app/agents.py::correct_answer`、`contract.py::determine_delivery` | `app/test_chain_validate.py`、`test_validate_correction_applies_and_runs_full_verify`、`test_constraints_kept_blocks_locked_relation_removal_or_weak_atomic_change`、`test_syntax_check_and_tbox_guard_pass_and_equivalent` 等 tools 用例 |
| `package` 交付（复检、报告、`provenance.json`、ZIP 清单、诊断报告） | `app/workflow.py::stage_package`、`app/package.py`、`app/report.py`、`core-backend/services/ai_draft_local.py` | `test_contract_delivery_matrix`、`test_local_stage_and_report`、`test_local_cancel_branches`、`test_local_failed_branches`、`test_failed_run_only_report` |

### §8 API 与持久化

| 方法与路径 | 实现 | 测试 |
|---|---|---|
| `GET .../ai-draft/health` | `routers/ai_draft.py` → `ai_draft.health` → `ai_draft_views.health` | `test_health_endpoint`、`AiDraft.test.tsx`（健康异常重检） |
| `POST .../ai-draft/precheck` | `_form_payload` → `ai_draft.precheck` | `test_precheck_endpoint`、`test_router_json_and_form_errors` |
| `POST .../ai-draft/runs`（multipart；兼容 JSON）返回 `202 {run_id, queue_position}` | `_form_payload`、`ai_draft.create_run`、`ai_draft_queue.enqueue` | `test_submit_snapshot_cancel_delete_flow`、`test_idempotency_and_fingerprint`、`test_router_json_and_form_errors` |
| `GET .../ai-draft/runs` | `ai_draft.history`（索引缺失时重建） | `test_submit_snapshot_cancel_delete_flow`、`test_legacy_history_readable` |
| `GET .../ai-draft/runs/{run_id}` | `ai_draft.get_run`（`decorate_snapshot` 补队列位/产物） | `test_submit_snapshot_cancel_delete_flow`、`test_download_whitelist_by_delivery` |
| `GET .../ai-draft/runs/{run_id}/events`（SSE，支持 `Last-Event-ID`） | `routers/ai_draft.py::events`、`ai_draft_views.iter_events`（15s 心跳、终态 2 轮空闲后结束） | `test_sse_replay_and_cursor`、`test_router_rerun_body_variants_and_cursor` |
| `GET .../ai-draft/runs/{run_id}/files/{filename}`（白名单，防路径穿越） | `ai_draft.file_content`（`draft_store.run_dir`） | `test_download_whitelist_by_delivery`、`test_failed_run_only_report`、`test_views_boundaries` |
| `GET .../ai-draft/runs/{run_id}/download`（ZIP 默认三文件） | `ai_draft.download_zip`、`contract.DEFAULT_ZIP_FILES` | `test_download_whitelist_by_delivery`、`test_views_boundaries`（旧版 422） |
| `POST .../ai-draft/runs/{run_id}/rerun` 返回 `202` | `ai_draft.rerun`（复用原任务 inputs 与参数；活动重跑去重） | `test_rerun_and_guard`、`test_rerun_errors_and_duplicate_active`、`test_router_rerun_body_variants_and_cursor` |
| `POST .../ai-draft/runs/{run_id}/cancel`（幂等） | `ai_draft.cancel_run`（排队直接本地落盘；运行中通知引擎；引擎不可用时按队列状态落盘） | `test_submit_snapshot_cancel_delete_flow`、`test_cancel_run_branches` |
| `DELETE .../ai-draft/runs/{run_id}`（运行中 409） | `ai_draft.delete_run`（删目录/索引/引擎工作区，旧版平铺兼容） | `test_delete_and_guards`、`test_submit_snapshot_cancel_delete_flow` |
| §3 增补：`GET .../editable-input`、旧版单附件 `POST .../inputs/{category}` | `editable_input`、`preview_aux`、`routers/ai_draft.py::preview_input` | `test_views_boundaries`、`test_router_preview_input_compat` |
| 持久化布局 `ai_drafts/`（`index.json`、`status.json`、`events.jsonl`、`inputs/`、产物、旧版 `{run_id}.json` 只读） | `draft_store.py`、`.gitignore` | `test_submit_snapshot_cancel_delete_flow`、`test_legacy_history_readable`、`test_worker_loop_and_lifespan` |
| 单执行队列、重启恢复同一 run、inflight 未保存不静默重试 | `ai_draft_queue.py`、`ai_draft_local.py`、`app/main.py`（`_finalize_interrupted`） | `test_queue_execute_mirrors_engine`、`test_queue_execute_engine_unavailable`、`test_recover_enqueues_active_runs`、`test_worker_loop_and_lifespan`、`app/test_engine.py::test_resume_reuses_completed_stages_without_model_calls`、`test_inflight_without_saved_response_marks_interrupted` |
| 取消与完成互斥；默认 ZIP 仅三文件；报告含业务内容提示 | `ai_draft_queue.py`（`_finalize_from_engine`）、`ai_draft_local.py`、`app/package.py`、`contract.py` | `test_finalize_from_engine_branches`、`test_execute_job_cancel_heartbeat_and_workspace_lost`、`app/test_engine.py::test_cancel_flag_routes_to_cancelled_package`、`test_download_whitelist_by_delivery` |

### §9 质量状态判定与治理

| 方案条目 | 实现 | 测试 |
|---|---|---|
| 任务状态 + 交付状态 + 逐题结论同源；五种用户结论与操作 | `ai-draft/contract.py`（`DELIVERY_STATUSES`/`summary_text`）、`app/package.py`、`format.ts`（`runBanner`/`statusTagTone`）、`ReviewPanel.tsx` | `app/test_rules.py::test_contract_delivery_matrix`、`format.test.ts`、`ReviewPanel.test.tsx`、`AiDraft.test.tsx` |
| 多种问题同时展示，完成不抵消未验证 | `delete_flags`/`flags`（`app/package.py`）、`RunView.tsx`（未解决项与提示）、`ReviewPanel.tsx` | `test_workflow_not_compliant_when_mandatory_tool_fails`、`RunView.test.tsx`（未解决项）、`ReviewPanel.test.tsx` |
| 单文件 ≤500 行 | 重构：`AiDraft.tsx` 477、`ComposeForm.tsx` 492、`ModeSelector.tsx` 60、`RunView.tsx` 196、`compose.ts` 70；core 最大 417（`services/ai_draft.py`），引擎最大 481（`app/tools.py`） | 行数核对（第 5 节） |
| 路由只收参/不拼路径；测试与源同目录；核心覆盖率 ≥80% | 见交付物清单与覆盖率门禁 | 第 4、5 节 |
| 任务创建/取消/删除/恢复状态转移与幂等 | `ai_draft.py`、`ai_draft_queue.py`、`ai_draft_local.py` | `test_idempotency_and_fingerprint`、`test_cancel_run_branches`、`test_delete_and_guards`、`test_recover_enqueues_active_runs` |
| 统一错误格式 `{code,message,detail}`；413/422/409/503 | `errors.py`（`PayloadTooLargeError`/`UnprocessableError`）、`main.py` 全局处理器、`routers/ai_draft.py` | `test_limits_and_reference`、`test_precheck_endpoint`、`test_model_not_configured`、`test_delete_and_guards` |
| 复用 `llm_utils.read_model_config`；移除 openpyxl；依赖锁与许可证 | `draft_model.py`、`requirements.txt`（无 openpyxl，新增 `rdflib==7.1.4`、`defusedxml==0.7.1`）、第 6 节 | `app/test_llm.py`、`test_draft_model_online_and_invalid` |

## 3. 方案 §9 验收场景对照

| 验收场景 | 状态 | 对应实现与测试 |
|---|---|---|
| 设备故障对订单延期有什么影响？ | 自动化用例通过（拆解/澄清/确认/重新生成路径）；真实模型效果待烟测 | `app/agents.py::stage_atomize`、`ReviewPanel.test.tsx`（澄清项与补充）、`test_workflow_needs_clarification_without_effective_content`、`ConceptMap.test.tsx`（空图保留入口，不陷无操作待确认） |
| 对照演示逐阶段检查（8 键顺序、terms 三子调用） | 通过 | `contract.STAGES`、`RunProgress.test.tsx`（8 阶段、terms 三子调用）、`format.test.ts`、`AiDraft.test.tsx` |
| 在线 API 与 Ollama 分别实测 | 在线 API 已实测（见第 4 节）；Ollama 仍未实测（逻辑已测） | `app/test_llm.py`（请求构造、无密钥隔离、错误映射）、`test_draft_model_ollama_status`、`ComposeForm.test.tsx`（提供方不可用提示） |
| 离线工具与规则白名单 | 通过 | `app/test_tools.py`（白名单、断网参数、未验证映射）、`oops/test_server.py`、`app/test_rules.py::test_themis_supported_syntax_and_markers` |
| 空图或只有来源引用 | 通过 | `test_workflow_needs_clarification_without_effective_content`、`ConceptMap.test.tsx`（空图提示）、`ReviewPanel.test.tsx`（无规则简洁展示） |
| 新建本体尚未部署，粘贴三行中文问题 | 自动化用例通过；Docker 端到端待复跑 | `DesignContent.tsx` 在 `hasVersion` 外渲染、`AiDraft.test.tsx`（粘贴 CQs 全流程）、`test_submit_snapshot_cancel_delete_flow` |
| 仅声明订单，题目还需要供应商 | 通过（覆盖按最终精炼术语匹配已声明类/属性，缺失术语进入 `missing_terms`） | `app/coverage.py`、`app/test_rules.py::test_compiler_answer_coverage_and_statuses` |
| 订单可以排产，客户未确认强制关系 | 通过 | `test_derive_axioms_default_optional_and_decisions`、`test_parent_revision_reuses_inputs`、`ReviewPanel.test.tsx`（改选生成新稿与差异） |
| 复合问题只生成起排日期，遗漏截止日期 | 缺失子题或部分关系时标为部分覆盖，来源引用仅用于溯源 | `app/coverage.py`、`test_compiler_answer_coverage_and_statuses`、`test_coverage_zero_term_fallback_and_tool_verdict`、`ReviewPanel.test.tsx` |
| 空测试、语法不支持、OOPS! 不可用、快速模式 | 通过 | `test_fast_mode_skips_tests_and_themis`、`test_themis_test_disabled_and_unsupported`、`test_themis_test_unsupported_mixed_with_passed`、`test_oops_scan_rejects_unavailable_and_maps_findings`、`RunProgress.test.tsx`、`ComposeForm.test.tsx`（快速/自定义模式提交与提示） |
| 注入外部类断言、属性事实或非法 DL 组合 | 通过 | `test_workflow_not_compliant_when_mandatory_tool_fails`、`test_syntax_and_tbox_reject_imports_and_individuals`、`test_tbox_guard_rejects_invalid_axioms_and_dangling_refs`、`test_validate_correction_applies_and_runs_full_verify` |
| 双击提交、两窗口订阅、切页刷新、取消排队、运行中改名或重启 | 通过（自动化） | `test_idempotency_and_fingerprint`、`test_sse_replay_and_cursor`、`sse.ts` 去重、`test_cancel_run_branches`、`test_rerun_and_guard`、`test_queue_execute_mirrors_engine`、`test_worker_loop_and_lifespan`、`AiDraft.test.tsx` |
| 资料截断、修改后重跑、默认下载和删除 | 通过 | `test_limits_and_reference`（截断警告）、`test_parent_revision_reuses_inputs`、`test_rerun_and_guard`、`test_download_whitelist_by_delivery`、`test_delete_and_guards` |

## 4. 实测结果（2026-12-26）

| 检查 | 命令（工作目录） | 结果 |
|---|---|---|
| 引擎测试 + 覆盖率门禁 | `cd ai-draft && ../core-backend/.venv/Scripts/python.exe -m coverage run -m pytest app oops -q && ../core-backend/.venv/Scripts/python.exe -m coverage report --fail-under=80` | **57 passed**；覆盖率 **82%**（2978 语句 / 430 未覆盖 / 1182 分支，阈值 80，退出码 0）；`app/claro.py` 89%、`app/coverage.py` 79% |
| core AI 初稿测试 + 覆盖率门禁 | `cd core-backend && COVERAGE_RCFILE=.coveragerc.ai-draft .venv/Scripts/python.exe -m coverage run -m pytest tests/test_ai_draft.py tests/test_ai_draft_bounds.py tests/test_ai_draft_queue_branches.py -q && COVERAGE_RCFILE=.coveragerc.ai-draft .venv/Scripts/python.exe -m coverage report --fail-under=80` | **48 passed**；覆盖率 **93%**（1532 语句 / 77 未覆盖 / 570 分支） |
| core 全量回归 | `cd core-backend && .venv/Scripts/python.exe -m pytest tests -q` | **997 passed** |
| 前端 AI 初稿测试 + 定向覆盖率 | `cd frontend && npx vitest run src/components/Design/AiDraft.test.tsx src/components/Design/ai-draft --coverage --coverage.include='src/components/Design/AiDraft.tsx' --coverage.include='src/components/Design/ai-draft/**'` | **110 passed / 16 files**；All files 语句 **87.94%** / 分支 **86.78%** / 函数 **96.9%** / 行 **87.94%**（阈值 80）；`ComposeForm.tsx` 99.52/88.94/89.47/99.52、`format.ts` 100/94.48/100/100、`model.ts` 100/82.43/100/100、`api.ts` 97.75/94.73/100/97.75 |
| 前端类型检查 | `cd frontend && npx tsc --noEmit` | 通过（退出码 0） |
| 前端 lint | `cd frontend && npx eslint src/components/Design/AiDraft.tsx "src/components/Design/ai-draft" --ext .ts,.tsx` | 0 error / 0 warning |
| 前端全量回归 | `cd frontend && npx vitest run --coverage` | **82 files / 898 tests 全部通过**；All files 语句 **98.86%** / 分支 **89.5%** / 函数 **93.67%** / 行 **98.86%**（阈值 80）；AI 初稿目录 语句 **99.78%** / 分支 **88.65%** / 函数 **98.11%**。运行器报告 1 条 `[vitest-worker]: Timeout calling "onTaskUpdate"` 心跳超时（既有已知现象，非断言失败，退出码 1）；AI 初稿 100 用例不带覆盖率运行全绿 |
| 部署配置校验 | Python `yaml.safe_load('docker-compose.yml')` | 12 个服务解析通过，新增 `optonto-ai-draft`、`optonto-oops` 与卷 `ai_draft_workspace` |
| 真实在线模型完整流程（经 nginx 入口） | `POST /precheck` → `POST /runs` → 轮询 `GET /runs/{id}` → `GET /runs/{id}/download`（本体 2「订单排程」，3 条 CQ + `context.txt` 领域文档，`standard` 模式，`provider=online`，`deepseek-flash`） | 任务 `acdf6db6b5d54590a55ebae5a7dad7ee` **succeeded**；八阶段全部 finish，`terms` 三个子调用均 finish（候选 55 项 → 保留 45 项 → 19 类 / 20 对象属性 / 1 数据属性）；13 次模型调用、总耗时 431.7s；23 公理 / 63 条测试；校验闭环 2 轮、自动修正 1 次；最终 4/6 通过（语法检查、TBox 闸门、OOPS! 45 项提示、HermiT 一致），未通过：CQ 覆盖 0/3（3 题均 partial）、Themis 62/63（`transitionTime range xsd:dateTime` → `Conflict`）；交付结论「已生成，有待确认项」（`pending_review`，可下载）；ZIP 59,491 字节，仅含 `draft.owl`、`draft.ttl`、`report.md`，无 `owl:imports` 与 `NamedIndividual` |
| 六个本地工具容器内实跑 | 在 `optonto-ai-draft` 容器内对真实编译 OWL 样本调用 `app.tools` 六项检查 | 全部真实执行成功：进程内 `syntax_check`/`tbox_guard`/`cq_coverage` 均 pass；`oops_scan` 经 `optonto-oops` 与直连 `optonto-oops:offline` 均通过；`hermit_consistency` 经 `optonto-themis:offline` 返回一致并覆盖蕴含不一致分支；`themis_test` 返回真实 `Passed`/`Absent` 判定（2/3 通过 → `themis_failed`） |
| 用户前端实测复现与 HermiT 误判修复验证 | 检查本体 5 任务 `8c92515911ad442983039baa3abca866`（`status.json`/`events.jsonl`），在重建后的 `optonto-ai-draft` 容器内对同一 `draft.owl` 重跑 `tools.hermit_consistency`，并编译含 `range=xsd:date` 的 Answer 复测 | 原始任务因生成 `orderDate` 等属性的值域为 `xsd:date`（不在 OWL 2 数据类型映射），HermiT 抛 `UnsupportedDatatypeException` 非零退出，旧适配器将其记成 `error/tool_unavailable`（`flags` 含 `tool_unavailable:hermit_consistency`），前端表现为“HermiT 一致性不可用”。修复后同一 OWL 判定为 `fail/dl_profile_violation`（detail 列出 `XMLSchema#date`）；`range=xsd:date` 的 Answer 经 `normalize_xsd`/`compile_answer` 输出 `xsd:dateTime`，HermiT 返回 `pass/passed`；健康检查六项工具仍全部 `available: true` |
| 文件行数约束 | `wc -l`（各新增源文件） | 前端最大 492 行（`ComposeForm.tsx`）；core 最大 417 行（`services/ai_draft.py`）；引擎最大 481 行（`app/tools.py`） |
| CLaRO 中文模板真实运行（经 nginx，标准模式） | `POST /api/ontologies/2/ai-draft/runs`（CQ「排产任务有哪些类型？」，`mode=standard`，`claro_lang=zh`，`deepseek-flash`） | 任务 `a079f2f25575448ca791e2e4bc42a385` **succeeded / pending_review**；原子 `claRO=44`、`claRO_lang=zh`、`claRO_text='[EC1] 有哪些类型？'`、`claRO_reason=''`；覆盖 `covered`，摘要「已覆盖（精炼术语 3/3）（诊断：识别术语未进入精炼：具有类型）」；语法/TBox/HermiT 通过 |
| CLaRO 英文模板真实运行（经 nginx，快速模式） | `POST /api/ontologies/2/ai-draft/runs`（同一 CQ，`mode=fast`，`claro_lang=en`，`deepseek-flash`） | 任务 `15a90880244e4344bd8cecf9153bc157` **succeeded / pending_review**；两个原子 `claRO=93`/`44`，`claRO_lang=en`，`claRO_text='What is [EC1]'` / `'What are the types of [EC1]'`；覆盖 `covered`（诊断：识别术语未进入精炼：具有类型）；`tests` 阶段按快速模式 skip |
| 自定义模式关闭原子化真实运行（经 nginx） | `POST /api/ontologies/2/ai-draft/runs`（同一 CQ，`mode=custom`，`options={"atomic": false, ...}`，`claro_lang=zh`） | 任务 `5501cf66b8c743e5968b1a6e0a1f1fed` **succeeded / pending_review**；单原子 `claRO='T0'`、`claRO_lang=zh`、`claRO_text=''`、`claRO_reason='atomic_disabled'`（前端显示“跳过原子化”）；覆盖 `covered`，摘要携带诊断「识别术语未进入精炼：类型」 |

> 说明：`frontend/coverage` 为仓库跟踪目录，运行 `vitest --coverage` 会更新其中产物；覆盖率以每次运行输出为准。前端路径含中文目录时 coverage 摘要键为绝对路径，不影响阈值判定。

## 5. 依赖选型、版本锁定与许可证

| 依赖 | 版本 | 用途 | 许可证 | 说明 |
|---|---|---|---|---|
| `langgraph` | 1.0.8 | 引擎八阶段状态图 | MIT | 按方案与 core 隔离，仅在 `ai-draft` 镜像安装 |
| `langchain-core` | 1.2.16 | 引擎依赖 | MIT | 同上 |
| `fastapi` | 0.115.6 | 引擎/OOPS/core 接口 | MIT | 与 core 同版本锁定 |
| `uvicorn` | 0.54.0 | 引擎/OOPS 服务 | BSD-3-Clause | 锁定版本 |
| `httpx` | 0.28.1 | 模型适配与 core→引擎调用 | BSD-3-Clause | 固定 `trust_env=False` |
| `rdflib` | 7.1.4 | RDF/XML 解析、TBox 图等价、参考本体提取 | BSD-3-Clause | core 与引擎均锁定 |
| `defusedxml` | 0.7.1 | 防 XXE 解析参考本体/上传 OWL | PSFL | 与 rdflib 配合 |
| `pydantic` | 2.10.3（OOPS 镜像）/ 2.14.3（本地解析缓存） | 请求模型 | MIT | 随 fastapi 约束 |
| `python-multipart` | 0.0.17 约束 / 0.0.33 本地 | 表单上传 | Apache-2.0 | 已有依赖 |
| `filelock` | 3.17.0 | 队列执行互斥与索引锁 | Unlicense | core 已有依赖 |
| `coverage` / `pytest` | 7.6.9 / 8.3.4 | 仅开发期测试与门禁 | Apache-2.0 / MIT | 写入 `requirements-dev.txt`，不进镜像 |
| 离线检查镜像 | `optonto-oops:offline`（上游固定提交 `11572ea6…`）、`optonto-themis:offline`（上游固定提交 `c0f0d9c8…`） | OOPS!/HermiT/Themis 断网容器 | 随上游仓库 | 基础镜像 `maven@sha256:1a3524…`（Java 17）；由 `scripts/ai_draft_validation/local/build.py` 本地构建，不随仓库分发 |
| 基础镜像 | `python:3.11-slim-bookworm`（引擎/OOPS，Python 3.11）、`python:3.12-slim`（core） | 运行时 | PSF 类许可 | 与方案“Python 3.11 + Java 17”一致；升级前建议改用 digest 锁定 |
| 前端 | 无新增第三方依赖 | — | — | 复用现有 Next.js 14 / antd 5 / Tailwind |

- 移除项：core/引擎均不再使用 `openpyxl`（`requirements.txt` 已无该依赖，代码无引用）。
- 未引入新的 Python 依赖到 core 之外：core 新增 `rdflib`/`defusedxml`（参考本体本地解析与安全解析）；引擎依赖集中在 `ai-draft/requirements.txt`。
- 许可证核对基于运行环境 `importlib.metadata` 读取的声明字段；上游离线工具许可证以固定提交仓库为准，安全评审另行确认后再对外分发镜像。

## 6. 本轮验收中发现并修复的问题

1. **队列“引擎工作区丢失”分支不可达（缺陷）**：`core-backend/services/ai_draft_queue.py::_execute_job` 原先在 `data is None` 判断前就把 `errors = 0`，导致工作区丢失时永远停在 `errors == 1`，既不会按 `errors in (2, 6)` 触发 resume，也不会在 20 次后落盘失败终态（实际会无限轮询）。已将清零移到 `data is None` 分支之后，并用 `test_execute_job_cancel_heartbeat_and_workspace_lost` 验证 resume 次数与最终 `engine_workspace_lost` 终态。
2. **文件行数超限（规范）**：验收复核发现 `AiDraft.tsx` 598 行、`ComposeForm.tsx` 510 行，超过章程单文件 ≤500 行。已抽出 `ai-draft/RunView.tsx`（196 行，工作区纯呈现）与 `ai-draft/compose.ts`（表单纯计算），并新增 `ai-draft/ModeSelector.tsx`（60 行，生成模式与开关），`AiDraft.tsx` 477 行、`ComposeForm.tsx` 473 行；`vitest.config.ts` 覆盖率白名单同步登记新模块。
3. **提供方可用性边界**：`ComposeForm.tsx` 模型下拉在服务端未返回任何可用提供方时改为禁用，避免提交不可用提供方。
4. **读取历史任务的原始输入**：为落实 §6“选中历史记录时显示该任务原始输入、模型、时间与状态”，非旧版任务在详情里新增“本次输入”折叠区（原题、原标识、预检提示，非空才展示），数据取 `GET /runs/{id}/editable-input`。
5. **覆盖率门禁拆分**：core 存量 `.coveragerc` 只圈定数据库配置特性 4 个模块；新增 `.coveragerc.ai-draft` 单独圈定 AI 初稿 11 个 core 模块，避免两套门禁互相稀释或破坏既有命令。
6. **推理模型输出预算过紧（真实模型实测发现）**：`deepseek-flash` 的 `reasoning_tokens` 计入 `max_tokens`，实测 `TestGeneration` 在 4096 上限下推理占用约 3000 tokens、JSON 尚未写完即 `finish_reason=length`；`TermExtraction` 在默认 8192 上限下推理占用 6560 tokens 亦被截断（两次失败任务按设计保留在历史中，未无限重试）。已将默认 `AI_DRAFT_MAX_TOKENS` 由 8192 提高到 16384，测试生成与 CQ 原子化不再使用 4096/2048 固定上限而统一走 `config.LLM_MAX_TOKENS`；复测 16384 下两项调用均 `finish_reason=stop`，完整流程成功；引擎 47 个单测回归通过。
7. **开放快速/自定义模式界面**：首版仅在接口实现三种模式、界面固定标准模式；现已按用户要求开放。创建表单“高级设置 · 命名空间与生成模式”内新增 `ModeSelector`：标准/快速/自定义选择与说明，自定义模式展示 5 个开关（`atomic`/`identification`/`refinement`/`axioms`/`tests`），关闭 `tests` 给出未验证提示；预检与提交按当前模式携带 `mode` 与仅自定义模式携带的 `options`，`busy`/提交中禁用；历史任务“载入原问题以新建”会还原原任务模式与开关。前端 AI 初稿 108 用例全绿、定向覆盖率 87.93/86.61/96.87/87.93，`tsc --noEmit` 与 eslint 通过，前端容器已重建。
8. **HermiT 将本体数据类型问题误报为“工具不可用”，且生成侧产出非 OWL 2 类型 `xsd:date`（用户前端实测发现）**：本体 5 任务 `8c925159…` 中模型为日期属性生成 `xsd:date`，该类型不在 OWL 2 数据类型映射内，HermiT 抛 `UnsupportedDatatypeException` 并以非零码退出；`tools.hermit_consistency` 把所有非零退出统一记为 `error/tool_unavailable`，导致交付标记 `tool_unavailable:hermit_consistency` 且界面显示“HermiT 一致性不可用”。修复：① `rules.XSD_TYPES` 移除 `date`，`normalize_xsd` 将 `date` 归一为 `dateTime`，`compiler` 复用同一 `normalize_xsd` 作为唯一数据类型收口；② 术语抽取/精炼提示词明确数据属性 range 仅限 OWL 2 数据类型（`xsd:string/integer/decimal/boolean/dateTime`，日期时间用 `xsd:dateTime`，不得用 `xsd:date`）；③ `tools.hermit_consistency` 识别 `UnsupportedDatatypeException`，判为 `fail/dl_profile_violation` 并在 detail 列出不支持的数据类型 IRI，其余真正崩溃仍为 `tool_unavailable`。新增 `test_owl2_datatype_mapping_replaces_xsd_date` 与 HermiT 数据类型异常分支用例；引擎 48 测试通过（覆盖率 81%），容器已重建并在容器内对失败任务 OWL 与新编译路径完成真机复验。
9. **接入 CLaRO 模板（双语，默认中文）到 CQ 原子化**：此前 `atomize` 提示词没有模板清单，模型可能自造 `claRO` 编号（如 `T1`/`ro-1`）。修复：① 新增 `claro_templates_en.txt`（MASEO 93 条模板原文，注明来源与获取日期）与 `claro_templates_zh.txt`（逐条中文译制，编号/占位符/atomic|compound 分类与英文一致）；② 新增 `app/claro.py`：模块加载时校验编号 1–93、共 93 条、67 atomic / 26 compound，并逐编号校验中英文分类一致与 `[EC1]/[PC1]` 占位符多重集一致（不一致即抛错阻止启动/导入）；③ 仅把 67 条 atomic 模板按编号注入 `ATOMIZE_SYSTEM`（compound/无效编号归一为 `T0` 并要求模型填 `none`）；④ 原子字段新增 `claRO_lang`/`claRO_text`/`claRO_reason`（`""`/`none`/`invalid`/`compound`/`atomic_disabled`），前端 `claroLabel` 对 `T0` 区分“跳过原子化”与“未匹配”；⑤ 请求新增 `claro_lang`（`zh` 默认 / `en`），core 422 校验、纳入 `input_fingerprint`（zh 与 en 视为不同请求），写入 `request.json`/`manifest.json`/`provenance.json`，前端表单下拉默认中文；⑥ 自定义模式关闭原子化时原子标 `claRO='T0', claRO_reason='atomic_disabled'`。新增 `app/test_claro.py`、`test_claro_language_en_injected_into_atomize_prompt`、`test_custom_disable_atomic_passes_question_through`、core `test_claro_lang_validation_and_payload` 与前端 `claroLabel`/API/ComposeForm 用例；引擎 57 测试通过（覆盖率 82%）。
10. **历史口径，已由逐题业务覆盖替代**：原实现把已识别未精炼、被裁剪、非建模原子与关系缺失都算作“部分覆盖”，与 MASEO 以“最终精炼术语是否落在本体中”判定覆盖的口径不一致。重构 `app/coverage.py`：① 以 `cq_refined_terms.json` 中最终精炼术语为准，按 `question_ids`（缺失时回退 `sources`→原子→`cq_id`）归并到原题；② 采用 CJK 安全归一（NFKC + casefold + 空白折叠）匹配 `_Declared`（类的 local name/label/altLabel 与属性 local name/label）；③ 零术语题若本体存在 `dc:source "(competency_question) <id>"` 引用则判为已覆盖；④ 判定结果只保留 `covered`/`missing` 并列出 `missing_terms`；⑤ 原口径信息降级为不参与判定的诊断（`identified_unrefined`、`pruned`、`non_modeling_atoms`、`relations_missing`、`zero_term_cited`），写入逐题摘要“（诊断：…）”、`report.md`「覆盖诊断（不参与覆盖判定）」与 `provenance.json`；`cq_coverage` 工具仅在 `missing == 0` 时通过并携带诊断。新增 `test_coverage_zero_term_fallback_and_tool_verdict` 并重写 `test_compiler_answer_coverage_and_statuses`；真实运行三次（中文/英文/关闭原子化）均返回 `covered` 且摘要附带诊断。

## 7. 未实测项与剩余风险

| 项目 | 现状 | 影响 / 下一步 |
|---|---|---|
| 门槛 A 业务验证（5 位业务人员试用） | 未执行 | 需组织真实业务人员按 `ai-draft-demo.html` 流程试用并记录 |
| 真实在线 API（`deepseek-flash`）与 Ollama 烟测 | 在线 API 已实测完整流程（含 3 次失败/成功任务记录，见第 4 节）；Ollama 仍未实测（本机未配置 `AI_DRAFT_OLLAMA_URL`/`AI_DRAFT_OLLAMA_MODEL`） | 在线链路已覆盖模型选择、资料披露、失败提示（`output_truncated` 清楚落盘）与凭据隔离；Ollama 需在具备本机服务的环境补测并如实记录 |
| Docker Compose 实际入口端到端（nginx 45 MiB 上限、SSE 心跳/续传、重启恢复、跨本体拒绝、部署文件哈希不变） | 已实测经 nginx 预检、提交、轮询、下载与历史列表完整流程（第 4 节）；45 MiB 上限边界、SSE 心跳/续传断线、重启恢复、跨本体拒绝、部署文件哈希不变尚未逐项复跑 | 按方案 §5 C/D 与 `scripts/ai_draft_validation/local/README.md` 补跑其余边界与恢复用例并保留记录 |
| 设备故障类复杂问题的真实模型拆解质量 | 引擎规则与澄清/确认路径已测；真实模型输出质量依赖模型能力 | 用固定样例（含“设备故障对订单延期有什么影响？”）做一次真实模型烟测，记录模型标识与输出 |
| 框架型编辑器偶发心跳超时 | 既有问题（见 `specs/013-database-interfaces/tasks.md` 备注）；本轮全量 `vitest run --coverage` 实际为 82 files / 898 tests 全部通过并报告 1 条 `[vitest-worker]: Timeout calling "onTaskUpdate"`（退出码 1） | 属覆盖率插桩下运行器心跳超时、非断言失败；需要退出码 0 的门禁可改用不带 `--coverage` 的全量运行复核 |
| 基础镜像 tag 未固定 digest | 方案要求“锁定基础镜像与上游版本”；当前为可读 tag + 离线工具固定提交 | 上线前补充 `python:3.11-slim-bookworm` 的 digest 固定与依赖锁文件评审 |

## 8. 017 事后修改（冲突公理定位、人工排除与统一未决动作）验收记录（2026-12-30）

需求、契约与任务见 `specs/017-ai-draft/{spec,plan,tasks}.md`。本节只记录本次增量功能的验收结果。

### 8.1 验收条目对照

| 验收条目 | 状态 | 实现与测试 |
|---|---|---|
| 仅在最终发布前复检 HermiT 为 `inconsistent / unsatisfiable` 时定位冲突；`syntax_check`、`tbox_guard`、`tool_unavailable` 不触发且 `conflict=null`；validate 阶段冲突不落盘 `conflict.json` | 通过（自动化） | `ai-draft/app/package.py::_locate_conflict/stage_package`、`app/conflicts.py`；`app/test_engine.py::test_conflict_locating_marks_candidate_and_actions`、`test_other_check_failures_do_not_locate_conflict`、`test_validate_phase_conflict_does_not_locate_until_final_recheck`、`test_conflict_locating_only_triggered_by_final_recheck`、`test_no_conflict_fields_are_null_or_empty` |
| 反事实探测有界：候选上限 16、探测次数上限 16、预算 45s；预算/次数/异常耗尽立即停止并降级 `complete=false`，不改变交付结论与检查列表 | 通过（自动化，注入时钟与假探测） | `app/conflicts.py`、`app/config.py`、`app/test_conflicts.py`（10 例：单条候选、最小冲突集、上限截断、预算/次数耗尽、异常降级、不可枚举声明）；`app/test_engine.py::test_conflict_budget_exhausted_keeps_delivery_unchanged` |
| 签名与过滤纯函数：语义字段哈希（不含序号/运行 id/标签/来源）、固定分区顺序、约束条目枚举、按签名过滤不改原对象、声明类不可枚举 | 通过 | `app/exclusions.py`、`app/test_exclusions.py`（7 例） |
| 排除过滤应用点：`derive_axioms` 在 `apply_reviews` 后过滤并将关联规则置 `excluded`；`normalize_answer` / `normalize_correction` 每次过滤；`review_pending` 不计入 `excluded`；模型修正尝试恢复被排除公理仍被过滤；`revision=null` 路径仍过滤 | 通过 | `app/axioms.py`、`app/answer.py`、`app/normalizers.py`、`app/agents.py`、`contract.py`；`app/test_chain_validate.py::test_exclusions_filter_model_answer_and_correction_paths`、`test_exclusions_in_derive_axioms_records_matched_and_marks_rule_excluded`、`test_correction_restoring_excluded_axiom_is_filtered`；`app/test_engine.py::test_exclusions_apply_on_model_path_when_revision_is_none`、`app/test_rules.py` |
| 请求契约 `POST /runs` 的 `exclusions`：JSON/表单兼容，原因枚举与 `other` 必填、说明 ≤500、≤20 条、去重、服务端绑定父稿 `conflict.candidates/groups` 与继承集合、客户端伪造元数据被覆盖、各类 422/409 文案与无副作用 | 通过 | `core-backend/services/ai_draft_revisions.py`、`routers/ai_draft.py`、`services/ai_draft.py`；`tests/test_ai_draft_revisions.py`（18 例）、`tests/test_ai_draft.py`（`test_exclusion_revision_end_to_end_payload_binding_and_rerun`、`test_exclusion_inheritance_and_revision_determinism`、`test_exclusion_rejections_and_no_side_effects`、`test_parent_files_unchanged_and_editable_input_has_no_exclusions`） |
| 持久化与继承：请求落库 `exclusions`，指纹纳入有效排除，同幂等键不同排除 409，`B→C` 继承且保留 `source_run_id`，`editable_input` 不返回旧排除，`rerun` 沿用，父稿文件哈希不变，legacy 父稿兼容 | 通过 | `services/ai_draft.py`、`services/ai_draft_revisions.py`；`tests/test_ai_draft.py` 017 小节 5 组用例、`tests/test_ai_draft_revisions.py`；`tests/test_ai_draft_bounds.py` 回归不变 |
| 确定性排除修订：复用兼容且本次新增排除签名 → `revision={kind:"exclusions",source_run_id}`，零模型调用、复用 7 份产物、validate 禁用自动修正、HermiT 复检；缺复用产物显式 `invalid_revision` 失败且零模型 | 通过 | `core-backend/services/ai_draft_payload.py`、`ai-draft/app/context.py`、`app/agents.py`、`app/workflow.py`；`tests/test_ai_draft.py::test_exclusion_revision_end_to_end_payload_binding_and_rerun`、`test_exclusion_inheritance_and_revision_determinism`；`app/test_engine.py::test_deterministic_exclusion_revision_zero_model_and_applied`、`test_deterministic_revision_missing_reuse_fails_without_model`、`test_deterministic_revision_missing_one_reuse_artifact_fails_without_model` |
| 多冲突场景：新稿仍冲突时重新定位产出新 `conflict`（不沿用父稿），再次排除可收敛 | 通过 | `app/test_engine.py::test_residual_conflict_is_relocated_in_new_draft_and_converges`（父稿最小冲突集 → 排除后重新定位新区候选项 → 再排除零模型通过） |
| 质量检查与业务复核交互：只读冲突摘要与跳转；排除卡片候选/组、来源/锁定、原因校验、`other` 说明、≤20、二次确认 Modal、loading/失败保留/撤销、锁定警告、未定位降级；逐题「人工排除」标签 | 通过 | `ConflictSummary.tsx`、`ConflictCard.tsx`、`QuestionDetail.tsx`、`RuleReviewSection.tsx`、`ReviewPanel.tsx`、`revision-draft.ts`；同目录 6 个新测试文件 + 扩展的 `RunView.test.tsx` / `ReviewPanel.test.tsx`（组件用例与状态断言见第 9 节性能与第 8.2 节全量结果） |
| 统一未决动作与报告/溯源同源：`exclude_axiom` / `decide` / `edit_question` 唯一来源，报告「未决问题与下一步」只渲染 actions，「诊断信息」承接诊断，`SPECIFICATION_SUGGESTION` 单一定义；报告/溯源含冲突、事后修改记录与 `applied`，无排除写「无人工排除」，不含操作人 | 通过 | `app/actions.py`、`app/report.py`、`app/package.py`；`app/test_actions.py`（6 例）、`app/test_engine.py::test_no_conflict_fields_are_null_or_empty_keeps_provenance_and_report_sections`、`test_deterministic_exclusion_revision_zero_model_and_applied`、`test_exclusions_apply_on_model_path_when_revision_is_none`；前端 `ReportOverview.tsx` + `ReportOverview.test.tsx`（7 例） |
| 前端降级与兼容：旧快照（无 `conflict/exclusions/actions/revision`、`questions[].exclusions`）正常渲染；`edit_question` 无题号跳转矩阵；无冲突不显示冲突块 | 通过 | `RunView.test.tsx`、`ReviewPanel.test.tsx`、`ReportOverview.test.tsx`、`ConflictSummary.test.tsx`、`QuestionDetail.test.tsx`、`ConflictCard.test.tsx`、`useRunActions.test.tsx`、`constants.test.ts` |
| 契约核对（章程 VI）：请求字段与 422/409 文案、快照 5 个新增字段形状、原因码/限额与锁定来源（`contract.py` 与前端 `constants.ts` 镜像并有 `constants.test.ts` 校验）、动作 kind 与字段、报告章节与 provenance 键、两侧同源同改；无未消费字段、无第二套建议文案、无新增端点/阶段/依赖 | 通过（人工逐项核对 + 自动校验） | `plan.md` 契约表 vs `core-backend/services/ai_draft_revisions.py` / `ai_draft_payload.py` / `ai_draft_views.py`、`ai-draft/app/{exclusions,conflicts,actions}.py`、`package.py`、`report.py`、`frontend/.../{types,constants,api,revision-draft}.ts(x)`；`frontend/.../constants.test.ts` |

### 8.2 本轮全量验证（2026-12-30）

| 检查 | 命令（工作目录） | 结果 |
|---|---|---|
| 引擎全量 | `cd ai-draft && python -m pytest app -q` | **491 passed**（1 warning：依赖库 starlette 弃用提示）；新增用例见 `test_engine.py` / `test_chain_validate.py` / `test_actions.py` / `test_conflicts.py` / `test_exclusions.py` |
| core 全量 | `cd core-backend && python -m pytest tests -q` | **1040 passed**（1 warning 同上） |
| 前端全量 + 覆盖率门禁 | `cd frontend && npm run test:coverage` | 退出码 0、阈值 80 全部达标；覆盖率汇总：语句 **98.11%** / 分支 **89.13%** / 函数 **90.98%** / 行 **98.11%**（9,472 语句 / 3,986 分支）。另以 `npm run test` 无覆盖率复核全量：**95 files / 979 tests 全部通过**（包含新增 `constants.test.ts` 契约镜像校验） |
| 前端构建 | `cd frontend && npm run build` | 通过（Next.js 14 生产构建成功；仅既有无关组件 `RuleTable.tsx` / `SkillManagement.tsx` 的 `react-hooks/exhaustive-deps` 警告，无 error） |
| 行数约束 | `wc -l`（改动文件） | 前端：`ReviewPanel.tsx` 362、`AiDraft.tsx` 480、其余新增组件/纯逻辑 75–210 行；core：`services/ai_draft.py` 497、`services/ai_draft_revisions.py` 160；引擎：新增 `exclusions.py` 212、`conflicts.py` 158、`actions.py` 75。存量超限文件（`agents.py` 763、`axioms.py` 938、`report.py` 585、`tools.py` 608、`contract.py` 658）仅最小接线，按 `plan.md` 偏差 #2 登记、豁免待维护者确认 |
| 回归范围（T058） | `git status --short` / `git diff --stat` | 业务代码改动均在 `ai-draft/`、`core-backend/`、`frontend/` 与 `specs/017-ai-draft/`（另按 T052 补 `方案.md` 文档）；`docker-compose.yml` / `nginx/nginx.conf` 未修改（交互原型仅保留在 `specs/017-ai-draft/prototype/` 源码目录，不随容器打包部署）；`frontend/coverage/coverage-summary.json` 为覆盖率运行自动更新产物。AI 初稿以外的本体/数据库/发布逻辑未改动 |
| 契约与验收冒烟（T057，打桩） | 分段自动化走查：引擎端到端（假模型客户端 + 打桩 `tools.hermit_consistency`）覆盖冲突定位 → 排除 → 新稿零模型重编译 → 残留冲突重新定位 → 报告/溯源；core 端点级集成覆盖提交/校验/幂等/继承/rerun；前端 jsdom 组件测试覆盖质量页冲突摘要 → 业务复核排除确认 → 报告页动作/事后修改记录/下载状态渲染 | 全链路行为通过（分段自动化）；**未**在真实 Docker Compose + nginx + 真实离线 HermiT 容器中跑完整单链路，见 8.3 |

### 8.3 本轮未实测项与剩余风险

| 项目 | 现状 | 影响 / 下一步 |
|---|---|---|
| 真实离线 HermiT 冲突样本 + Docker/nginx 完整烟测 | 未执行（本轮用打桩 HermiT 与假模型在单测内验证定位/排除/修订；前一轮 016 验收曾实跑真实离线工具容器，但未覆盖本特性冲突样本） | 需在具备 `optonto-themis:offline` 的环境构造真实不一致 OWL，经 nginx 跑通 冲突定位 → 人工排除 → 新稿复检 → 下载，并记录 `conflict.json`/快照/报告 |
| 真实模型生成的冲突触发率与文案质量 | 未实测 | 真实模型（`deepseek-flash`）是否会产生足以触发 HermiT 冲突的公理组合、以及定位耗时在真实样本上的分布待实测；探测预算/超时逻辑已由注入时钟单测覆盖 |
| 计划偏差 #2（存量引擎文件超 500 行） | `agents.py`、`axioms.py`、`report.py`、`tools.py`、`contract.py` 仍超 500 行，仅做最小接线，新逻辑收口在新建 <300 行模块 | 需维护者确认豁免；后续可在独立规格中把引擎大文件按职责拆包 |
| 真实业务用户走查“冲突 → 排除 → 新稿”体验 | 未执行 | 建议与 016 的门槛 A 业务试用合并安排，重点观察候选文案可理解性、锁定警告感知与二次确认 |

## 9. 性能实测（017 事后修改，T059）

目标与口径来自 `plan.md` 性能标准（章程 V）：core 解析/绑定 P95 <200ms；frontend `ConflictCard` 首渲染 ≤100ms（16 条候选最大样本）与一次选择交互 ≤100ms。测试阈值未修改，以下为实测值。

| 项目 | 样本与命令 | 环境 | 实测值 | 目标 | 是否达标 |
|---|---|---|---|---|---|
| core `parse_exclusions + bind_exclusions` | 100 次连续组合调用，每次解析 1 条 `business_changed` 并绑定到含 1 个候选的父稿快照；命令见下方代码块（工作目录 `core-backend`） | Windows，Python（anaconda 环境），2026-12-30 | min **0.0024ms** / avg **0.0027ms** / P95 **0.0030ms** / max **0.0160ms** | P95 < 200ms | 达标（余量 > 4 个数量级） |
| frontend `ConflictCard` 首渲染（16 条候选） | `cd frontend && npx vitest run src/components/Design/ai-draft/ConflictCard.test.tsx`（测试内 `performance.now()` 统计，`console.info('[perf] ...')` 输出；样本：16 条候选 + 分组/详情最大卡） | Windows，Vitest 3.2.7 + jsdom，2026-12-30 | 同套件内 **9.15ms**；首次单测冷启动记录 **25.19ms** | ≤ 100ms | 达标 |
| frontend `ConflictCard` 一次选择交互（勾选 + 选择原因） | 同上测试内相邻交互耗时 | 同上 | 同套件内 **4.03ms**；首次单测冷启动记录 **12.88ms** | ≤ 100ms | 达标 |

core 基准命令（可复现，Git Bash）：

```bash
cd core-backend && python - <<'PY'
import statistics, time
from services import ai_draft_revisions as r
parent = {"conflict": {"candidates": [{
    "signature": "3f9c1a7b2d4e6f80", "axiom_id": "ax-1", "kind": "relation",
    "text": "订单 ⊑ ∃产生.排产任务（至少一个）", "sources": ["CQ1"],
    "locked": True, "origin": "user_question"}], "groups": []}}
p = {"exclusions": []}
raw = [{"signature": "3f9c1a7b2d4e6f80", "reason": "business_changed", "note": "业务已取消强制约束"}]
times = []
for _ in range(100):
    t = time.perf_counter()
    submitted = r.parse_exclusions(raw)
    r.bind_exclusions(parent, p, submitted, "parent-run")
    times.append((time.perf_counter() - t) * 1000)
times.sort()
print(f"min={times[0]:.4f}ms avg={statistics.mean(times):.4f}ms p95={times[94]:.4f}ms max={times[-1]:.4f}ms")
PY
```

说明：
- core 基准只覆盖内存校验/绑定（不含排队与引擎执行），与 `plan.md` 性能口径一致；单次耗时为微秒级，P95 取 100 个样本排序后第 95 个值（索引 94）。
- frontend 耗时包含 `render` 与一次 `fireEvent` 交互后的状态刷新；冷启动值来自同一测试文件独立进程首次运行的记录，套件内值来自全量回归期间同文件运行记录；两者均远低于 100ms 目标，无需豁免或后续优化。
- 引擎冲突定位属长耗时外部调用：单测以注入时钟验证 45s 预算、16 次探测上限与剩余超时透传（`app/test_conflicts.py`），本轮未做真实离线 HermiT 的墙钟基准，已列入 8.3 未实测项。
