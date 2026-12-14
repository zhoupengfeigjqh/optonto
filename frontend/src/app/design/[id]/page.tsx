'use client';

import { errorMessage } from '@/lib/values';
import { useEffect, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import { message, Spin } from 'antd';
import {
  DatabaseOutlined,
  NodeIndexOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined,
  ArrowLeftOutlined,
  CompassOutlined,
  ApiOutlined,
  RobotOutlined,
  SafetyOutlined,
} from '@ant-design/icons';
import { getOntology, Ontology } from '@/api/client';
import DeployedVersionBadge from '@/components/DeployedVersionBadge';
import DesignContent from '@/components/Design/DesignContent';

const DESIGN_TABS = [
  { key: 'concepts', label: '概念' },
  // key 是 UI 路由值（?tab=relations），语义为「关系页」= 对象关系 + 概念关系；
  // 与落盘节名（object_relations / concept_relations）无关，故不随 2026-12-12 改名调整
  { key: 'relations', label: '关系' },
  { key: 'behaviors', label: '行为' },
  { key: 'functions', label: '函数' },
  { key: 'rules', label: '规则' },
];

const sections = ['design', 'view', 'requirements', 'data-engine', 'agent', 'security'] as const;
type Section = typeof sections[number];

function isSection(value: string): value is Section {
  return sections.some(section => section === value);
}

export default function DesignPage() {
  const params = useParams();
  const router = useRouter();
  const ontologyId = String(params.id);   // id 全链路为数字字符串（不做 Number 强转）

  const [ontology, setOntology] = useState<Ontology | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeSection, setActiveSection] = useState<Section>('design');
  const [activeTab, setActiveTab] = useState('concepts');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [expandedSection, setExpandedSection] = useState<string | null>('design');
  const [threadParam, setThreadParam] = useState<string | null>(null);

  // 切换标签页时同步更新 URL 查询参数，刷新后保持当前页面
  const navigateTo = (section: Section, tab: string, extra?: { expand?: string | null; thread?: string | null }) => {
    setActiveSection(section);
    setActiveTab(tab);
    if (extra?.expand !== undefined) setExpandedSection(extra.expand);
    if (extra?.thread !== undefined) setThreadParam(extra.thread);
    const params = new URLSearchParams(window.location.search);
    params.set('section', section);
    params.set('tab', tab);
    window.history.replaceState(null, '', `${window.location.pathname}?${params}`);
  };

  useEffect(() => {
    (async () => {
      try {
        const onto = await getOntology(ontologyId);
        setOntology(onto);
        document.title = `${onto.name} - OPTONTO`;
        setLoading(false);
      } catch (e) {
        message.error('加载本体失败: ' + errorMessage(e));
        setLoading(false);
      }
    })();
    // 从 URL 查询参数恢复标签页状态
    const params = new URLSearchParams(window.location.search);
    const sec = params.get('section');
    const tab = params.get('tab');
    const tid = params.get('thread');
    if (tid) {
      setThreadParam(tid);
      setExpandedSection('requirements');
      setActiveSection('requirements');
      setActiveTab('requirements');
    } else if (sec && tab) {
      // 旧链接归位（页面下线后不让书签白屏）：
      // - 2026-10-04 语义更名：MCP服务 → MCP发布
      // - 2026-12-04 下线：MCP配置（含更早挂在「智能体」下的旧链接）→ 接口映射；智能体应用 → 技能管理
      let sec2 = sec;
      let tab2 = tab === 'mcp-service' ? 'mcp-publish' : tab;
      if (tab === 'mcp-config') { sec2 = 'data-engine'; tab2 = 'api-mapping'; }
      if (tab === 'agent-app') { sec2 = 'agent'; tab2 = 'skill-management'; }
      if (!isSection(sec2)) return;
      setActiveSection(sec2);
      setActiveTab(tab2);
      setExpandedSection(sec2);
    }
  }, [ontologyId]);

  if (loading) {
    return (
      <div className="h-screen flex items-center justify-center bg-dark-bg">
        <Spin size="large" />
      </div>
    );
  }

  if (!ontology) {
    return (
      <div className="h-screen flex items-center justify-center bg-dark-bg">
        <p className="text-text-muted">本体不存在</p>
      </div>
    );
  }

  const renderContent = () => (
    <DesignContent
      ontologyId={ontologyId}
      activeSection={activeSection}
      activeTab={activeTab}
      threadParam={threadParam}
      scenarioName={ontology?.scenario_name}
      ontologyName={ontology?.name}
    />
  );

  return (
    <div className="flex h-screen overflow-hidden bg-dark-bg">
      {/* ── Left Sidebar ── */}
      <aside className={`${sidebarCollapsed ? 'w-12' : 'w-56'} bg-dark-card border-r border-dark-border flex flex-col shrink-0 transition-all duration-200`}>
        {/* Toggle button */}
        <div className="flex items-center justify-between p-3 border-b border-dark-border">
          {!sidebarCollapsed && (
            <h2 className="text-sm font-semibold text-text-primary truncate">{ontology.name}</h2>
          )}
          <button
            className="text-text-muted hover:text-text-primary transition-colors mx-auto"
            onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
          >
            {sidebarCollapsed ? <MenuUnfoldOutlined /> : <MenuFoldOutlined />}
          </button>
        </div>

        {/* Main nav */}
        <nav className="flex-1 overflow-y-auto p-2 space-y-1">
          {/* 本体构建 */}
          <div>
            <button
              className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors ${sidebarCollapsed ? 'justify-center' : 'justify-start'} ${
                expandedSection === 'requirements'
                  ? 'bg-accent-blue/10 text-accent-blue border border-accent-blue/30'
                  : 'text-text-secondary hover:bg-dark-hover hover:text-text-primary border border-transparent'
              }`}
              onClick={() => {
                  setExpandedSection(expandedSection === 'requirements' ? null : 'requirements');
                }}
              title="本体构建"
            >
              <CompassOutlined />
              {!sidebarCollapsed && <span>本体构建</span>}
            </button>

            {!sidebarCollapsed && expandedSection === 'requirements' && (
              <div className="ml-4 mt-1 space-y-0.5">
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors flex items-center gap-2 ${
                    activeTab === 'requirements'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('requirements', 'requirements'); }}
                >
                  <span>需求对话</span>
                </button>
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors flex items-center gap-2 ${
                    activeTab === 'requirement-summary'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('requirements', 'requirement-summary'); }}
                >
                  <span>需求汇总</span>
                </button>
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors flex items-center gap-2 ${
                    activeTab === 'deployment'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('requirements', 'deployment'); }}
                >
                  <span>本体部署</span>
                </button>
              </div>
            )}
          </div>

          {/* 本体明细 */}
          <div>
            <button
              className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors ${sidebarCollapsed ? 'justify-center' : 'justify-start'} ${
                expandedSection === 'design'
                  ? 'bg-accent-blue/10 text-accent-blue border border-accent-blue/30'
                  : 'text-text-secondary hover:bg-dark-hover hover:text-text-primary border border-transparent'
              }`}
              onClick={() => {
                  setExpandedSection(expandedSection === 'design' ? null : 'design');
                }}
              title="本体明细"
            >
              <DatabaseOutlined />
              {!sidebarCollapsed && <span>本体明细</span>}
            </button>

            {/* Sub-items */}
            {!sidebarCollapsed && expandedSection === 'design' && (
              <div className="ml-4 mt-1 space-y-0.5">
                {DESIGN_TABS.map(tab => (
                  <button
                    key={tab.key}
                    className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors ${
                      activeTab === tab.key
                        ? 'text-accent-blue bg-accent-blue/5'
                        : 'text-text-muted hover:text-text-secondary'
                    }`}
                    onClick={() => { navigateTo('design', tab.key); }}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* 权限控制 */}
          <div>
            <button
              className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors ${sidebarCollapsed ? 'justify-center' : 'justify-start'} ${
                expandedSection === 'security'
                  ? 'bg-accent-blue/10 text-accent-blue border border-accent-blue/30'
                  : 'text-text-secondary hover:bg-dark-hover hover:text-text-primary border border-transparent'
              }`}
              onClick={() => {
                  setExpandedSection(expandedSection === 'security' ? null : 'security');
                }}
              title="权限控制"
            >
              <SafetyOutlined />
              {!sidebarCollapsed && <span>权限控制</span>}
            </button>

            {!sidebarCollapsed && expandedSection === 'security' && (
              <div className="ml-4 mt-1 space-y-0.5">
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors ${
                    activeTab === 'securities'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('security', 'securities'); }}
                >
                  安全配置
                </button>
              </div>
            )}
          </div>

          {/* 数据引擎 */}
          <div>
            <button
              className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors ${sidebarCollapsed ? 'justify-center' : 'justify-start'} ${
                expandedSection === 'data-engine'
                  ? 'bg-accent-blue/10 text-accent-blue border border-accent-blue/30'
                  : 'text-text-secondary hover:bg-dark-hover hover:text-text-primary border border-transparent'
              }`}
              onClick={() => {
                  setExpandedSection(expandedSection === 'data-engine' ? null : 'data-engine');
                }}
              title="数据引擎"
            >
              <ApiOutlined />
              {!sidebarCollapsed && <span>数据引擎</span>}
            </button>

            {!sidebarCollapsed && expandedSection === 'data-engine' && (
              <div className="ml-4 mt-1 space-y-0.5">
                {/* 2026-12-05 用户调整：数据库配置提到首位（先配连接，再谈接口映射） */}
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors flex items-center gap-2 ${
                    activeTab === 'database-config'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('data-engine', 'database-config'); }}
                >
                  <span>数据库配置</span>
                </button>
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors flex items-center gap-2 ${
                    activeTab === 'api-mapping'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('data-engine', 'api-mapping'); }}
                >
                  <span>接口映射</span>
                </button>
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors flex items-center gap-2 ${
                    activeTab === 'mcp-publish'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('data-engine', 'mcp-publish'); }}
                >
                  <span>MCP发布</span>
                </button>
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors flex items-center gap-2 ${
                    activeTab === 'instance-collection'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('data-engine', 'instance-collection'); }}
                >
                  <span>实例集合</span>
                </button>
              </div>
            )}
          </div>

          {/* 本体展示：位于数据引擎与智能体之间（2026-12-04 用户调整导航顺序） */}
          <div>
            <button
              className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors ${sidebarCollapsed ? 'justify-center' : 'justify-start'} ${
                expandedSection === 'view'
                  ? 'bg-accent-blue/10 text-accent-blue border border-accent-blue/30'
                  : 'text-text-secondary hover:bg-dark-hover hover:text-text-primary border border-transparent'
              }`}
              onClick={() => {
                  setExpandedSection(expandedSection === 'view' ? null : 'view');
                }}
              title="本体展示"
            >
              <NodeIndexOutlined />
              {!sidebarCollapsed && <span>本体展示</span>}
            </button>

            {!sidebarCollapsed && expandedSection === 'view' && (
              <div className="ml-4 mt-1 space-y-0.5">
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors ${
                    activeTab === 'view'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('view', 'view'); }}
                >
                  本体视图
                </button>
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors ${
                    activeTab === 'instance'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('view', 'instance'); }}
                >
                  实例视图
                </button>
              </div>
            )}
          </div>

          {/* 智能体 */}
          <div>
            <button
              className={`w-full flex items-center gap-2 px-3 py-2 rounded-lg text-sm transition-colors ${sidebarCollapsed ? 'justify-center' : 'justify-start'} ${
                expandedSection === 'agent'
                  ? 'bg-accent-blue/10 text-accent-blue border border-accent-blue/30'
                  : 'text-text-secondary hover:bg-dark-hover hover:text-text-primary border border-transparent'
              }`}
              onClick={() => {
                  setExpandedSection(expandedSection === 'agent' ? null : 'agent');
                }}
              title="智能体"
            >
              <RobotOutlined />
              {!sidebarCollapsed && <span>智能体</span>}
            </button>

            {!sidebarCollapsed && expandedSection === 'agent' && (
              <div className="ml-4 mt-1 space-y-0.5">
                <button
                  className={`w-full text-left px-3 py-1.5 rounded-lg text-sm transition-colors flex items-center gap-2 ${
                    activeTab === 'skill-management'
                      ? 'text-accent-blue bg-accent-blue/5'
                      : 'text-text-muted hover:text-text-secondary'
                  }`}
                  onClick={() => { navigateTo('agent', 'skill-management'); }}
                >
                  <span>技能管理</span>
                </button>
              </div>
            )}
          </div>

        </nav>
      </aside>

      {/* ── Main Content ── */}
      <main className="flex-1 flex flex-col overflow-hidden">
        {/* Top bar */}
        <header className="h-12 border-b border-dark-border flex items-center justify-between px-6 shrink-0 bg-dark-card">
          <span className="text-text-muted text-sm">
            {ontology.name}
            <span className="mx-2">/</span>
            {activeSection === 'design'
              ? DESIGN_TABS.find(t => t.key === activeTab)?.label
              : activeSection === 'requirements'
              ? activeTab === 'requirements' ? '需求对话' : activeTab === 'requirement-summary' ? '需求汇总' : '本体部署'
              : activeSection === 'security'
              ? '权限控制'
              : activeSection === 'data-engine'
              ? activeTab === 'instance-collection' ? '实例集合'
                : activeTab === 'mcp-publish' ? 'MCP发布'
                : activeTab === 'database-config' ? '数据库配置' : '接口映射'
              : activeSection === 'agent'
              ? '技能管理'
              : activeTab === 'instance' ? '实例视图' : '本体视图'}
          </span>
          <div className="flex items-center gap-3">
            <DeployedVersionBadge ontologyId={ontologyId} deployedVersion={ontology.deployed_version || ''} />
            <button
              className="flex items-center gap-1 text-text-muted hover:text-accent-blue transition-colors text-sm"
              onClick={() => router.push('/')}
              title="返回本体市场"
            >
              <ArrowLeftOutlined />
              <span>返回本体市场</span>
            </button>
          </div>
        </header>

        {/* Content */}
        <div className={`flex-1 overflow-auto ${activeSection === 'view' ? 'p-0' : 'p-6'}`}>
          {renderContent()}
        </div>
      </main>
    </div>
  );
}
