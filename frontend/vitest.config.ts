import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';
import { fileURLToPath } from 'node:url';

/**
 * 前端测试配置（章程 III：每组件必须有单测、核心逻辑覆盖率 ≥80%）。
 *
 * - 环境：jsdom（缺 API 的 stub 见 src/test/setup.ts）
 * - 覆盖率：四维阈值均 80%，低于阈值命令非零退出（门禁）
 * - include 范围策略：先纳入「已补测」的模块，随测试推进逐批扩大
 *   （跟踪清单见 specs/001-frontend-test-quality/tasks.md；禁止通过下调阈值达标）
 */
export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.ts'],
    include: ['src/**/*.{test,spec}.{ts,tsx}'],
    // 组件级用例要驱动 antd 的 portal（Modal 挂到 body、Select 浮层渲染），
    // 单例约 2s；但 jsdom + antd 的组合很吃 CPU，全量并发时会被拖到 15s 以上而误报超时。
    // 对策是「限并发 + 给足超时」，而不是继续放大单个超时数字：
    // 并发下调后单例回到数秒量级，30s 只作为兜底，真正的挂起仍会被拦住。
    maxWorkers: 3,
    testTimeout: 30000,
    hookTimeout: 30000,
    // 测试期禁止真实网络：fetch 在 setup 中被替换为抛错桩，用例需显式覆盖
    restoreMocks: true,
    coverage: {
      provider: 'v8',
      reporter: ['text', 'json-summary'],
      include: [
        'src/utils/a11y.ts',
        'src/utils/yaml-segments.ts',
        // 2026-12-25 对象关系基数（min..max : min..max）解析/多对多判定纯逻辑
        'src/utils/cardinality.ts',
        'src/api/http-error.ts',
        'src/components/ResizableTable.tsx',
        'src/components/Design/rule/rule-logic.ts',
        'src/components/Design/rule/function-label.ts',
        'src/components/View/instance-graph-model.ts',
        // 2026-12-18 本体视图减负：本体图模型（类型过滤/搜索定位纯函数）+ 两图共享 ECharts 配置
        'src/components/View/ontology-graph-model.ts',
        'src/components/View/graph-chart-shared.ts',
        'src/components/Design/data-engine/data-engine-helpers.ts',
        // 本轮拆分产出的展示组件（均已补齐组件级测试）
        'src/components/Design/data-engine/MappingModal.tsx',
        'src/components/Design/data-engine/ConnectTestModal.tsx',
        'src/components/Design/data-engine/BehaviorEditModal.tsx',
        'src/components/Design/data-engine/SmartActionModals.tsx',
        'src/components/Design/data-engine/TargetConfigModal.tsx',
        // markdown 的输出直接进 dangerouslySetInnerHTML，escapeHtml 是唯一注入防线
        'src/lib/markdown.ts',
        // 2026-12-31 通用 SSE 解析（人机定稿对话与 AI 初稿事件流共用）
        'src/lib/sse.ts',
        'src/components/Design/DataEngineTable.tsx',
        // 2026-10-05 收口：行为操作类型推导 / 发布就绪判据 / 固定服务配置片段（均配齐单测）
        'src/components/Design/behavior-op-type.ts',
        'src/components/Design/mcp-publish/readiness.ts',
        'src/components/Design/mcp-publish/config-snippets.ts',
        // 2026-10-05 MCP 发布分页栅格（固定发布 / 自建发布两块共用，一页最多 6 个）
        'src/components/Design/mcp-publish/ServiceGrid.tsx',
        // 2026-10-05 固定服务传输模式与客户端 type 映射（卡片展示 + 配置片段的唯一来源）
        'src/components/Design/mcp-publish/catalog.ts',
        // 2026-11-20 需求汇总版本筛选纯逻辑：抽出即为可测，必须同时进门禁（章程 III）
        'src/components/Design/requirement-version-filter.ts',
        // 2026-11-20 引用存量本体：纯逻辑（缺失判定 / 快照时间 / 选项拼装）+ 从
        // ConversationChat 抽出的标签组件，均已配齐单测，随单测一起进门禁
        'src/components/Design/conversation-ontology-refs.ts',
        'src/components/Design/OntologyRefTags.tsx',
        // 2026-12-29 引用当前本体 AI 初稿草稿（方案 B）：纯逻辑 + 头部标签组件
        'src/components/Design/conversation-draft-refs.ts',
        'src/components/Design/OntologyDraftRefTags.tsx',
        // 2026-12-05 数据库配置（数据引擎 → 数据库配置）：容器 + 弹窗 + 卡片 + 纯逻辑
        // 全部配齐 co-located 单测后登记（章程 III：抽出即须进门禁）
        'src/components/Design/DatabaseConfig.tsx',
        'src/components/Design/database-config/cards.tsx',
        'src/components/Design/database-config/ConnectionFormModal.tsx',
        'src/components/Design/database-config/TablesModal.tsx',
        'src/components/Design/database-config/connection-form.ts',
        'src/components/Design/database-config/table-schema.ts',
        // 2026-12-06 数据库接口（013）：接口列表 / 生成弹窗 / 自定义 SQL 编辑器 + 纯逻辑
        // 全部 co-located 单测后登记（章程 III：新增核心逻辑模块必须进门禁）
        'src/components/Design/database-config/InterfacesModal.tsx',
        'src/components/Design/database-config/CreateInterfacesModal.tsx',
        'src/components/Design/database-config/InterfacePreviewPanel.tsx',
        // 2026-12-17 接口编辑回显纯逻辑（表/自定义/事务三模式草稿还原），配齐单测后进门禁
        'src/components/Design/database-config/interface-edit.ts',
        'src/components/Design/database-config/SqlQueryEditor.tsx',
        'src/components/Design/database-config/sql-query.ts',
        // 2026-12-10 自定义 SQL 的零依赖着色输入（词法切分 + 覆盖层，章程 III：抽出即进门禁）
        'src/components/Design/database-config/sql-highlight.tsx',
        // 2026-12-06 行为返回结构契约（与后端 services/behavior_response.py 同口径）
        'src/components/Design/behavior-response.ts',
        // 2026-12-07 接口入参必填方式（and/or）的 schema 预览投影
        'src/components/Design/database-config/interface-schema-view.ts',
        // 2026-12-13 事务接口（016）：模式入口 / 步骤编辑器 / 预检与载荷纯逻辑，均已配齐单测
        'src/components/Design/database-config/InterfaceModeSelector.tsx',
        'src/components/Design/database-config/TransactionScriptEditor.tsx',
        'src/components/Design/database-config/transaction-script.ts',
        'src/components/Design/database-config/interface-payload.ts',
        // 2026-12-18 查询接口模糊查询开关控件（表模式 + 自定义 SQL 共用），配齐单测后进门禁
        'src/components/Design/database-config/QueryOptionsFields.tsx',
        // 2026-12-11 部署合并体检文案（同名丢弃 / 跨字段校验问题），纯函数配齐单测
        'src/components/Design/deploy-merge.ts',
        // 2027-01-01 关系页共用辅助（对象关系 / 概念关系共用）纯逻辑
        'src/components/Design/relation-helpers.ts',
        // 2027-01-01 行为权限范围判据（权限控制 / 数据引擎 / 发布面共用）
        'src/lib/behavior-scope.ts',
        // 2026-12-18 聊天轮次切分（删除对话轮次），纯函数配齐单测后进门禁
        'src/components/Design/conversation-rounds.ts',
        // 2026-12-26 AI 初稿（八阶段工作流前端）：容器 + 契约/格式化/模型/API/SSE + 全部视图组件
        'src/components/Design/AiDraft.tsx',
        'src/components/Design/ai-draft/constants.ts',
        'src/components/Design/ai-draft/format.ts',
        'src/components/Design/ai-draft/model.ts',
        'src/components/Design/ai-draft/api.ts',
        'src/components/Design/ai-draft/sse.ts',
        'src/components/Design/ai-draft/ui.tsx',
        'src/components/Design/ai-draft/HistorySidebar.tsx',
        'src/components/Design/ai-draft/ComposeForm.tsx',
        'src/components/Design/ai-draft/ModeSelector.tsx',
        'src/components/Design/ai-draft/RunProgress.tsx',
        'src/components/Design/ai-draft/RunHeader.tsx',
        'src/components/Design/ai-draft/ArtifactsPanel.tsx',
        'src/components/Design/ai-draft/ConceptMap.tsx',
        'src/components/Design/ai-draft/ReviewPanel.tsx',
        'src/components/Design/ai-draft/RunView.tsx',
        'src/components/Design/ai-draft/compose.ts',
        // 2026-12-30 AI 初稿事后修改（冲突定位/人工排除/统一动作）
        'src/components/Design/ai-draft/revision-draft.ts',
        'src/components/Design/ai-draft/ConflictSummary.tsx',
        'src/components/Design/ai-draft/ConflictCard.tsx',
        'src/components/Design/ai-draft/QuestionDetail.tsx',
        'src/components/Design/ai-draft/RuleReviewSection.tsx',
        'src/components/Design/ai-draft/useRunActions.ts',
        // 2026-12-31 人机定稿阶段分片（018）：阶段派生状态纯函数 + 阶段编排 Hook + 展示组件
        'src/components/Design/conversation-stage.ts',
        'src/components/Design/useConversationStage.tsx',
        'src/components/Design/StageStepper.tsx',
        'src/components/Design/StageIntroCard.tsx',
        'src/components/Design/StageNoticeCard.tsx',
        'src/components/Design/ConversationMessages.tsx',
        'src/components/Design/ConversationExportModal.tsx',
        'src/components/Design/ConversationValidateModal.tsx',
        'src/components/Design/ai-draft/ReportOverview.tsx',
      ],
      exclude: ['src/**/*.{test,spec}.{ts,tsx}', 'src/test/**'],
      thresholds: {
        statements: 80,
        branches: 80,
        functions: 80,
        lines: 80,
      },
    },
  },
});
