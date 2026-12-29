'use client';

import { errorMessage } from '@/lib/values';
import { useId, useEffect, useMemo, useState } from 'react';
import { Button, Table, Modal, message, Space, Tag, Input, Spin, Select, Alert } from 'antd';
import { PlusOutlined, DeleteOutlined, MessageOutlined, EditOutlined, CheckOutlined, CloseOutlined } from '@ant-design/icons';
import {
  getThreads, getNextThreadVersion, createThread, deleteThread, updateThread, ThreadSummary,
  listOntologyRefCandidates, precheckOntologyRefs, listDraftRefCandidates, precheckDraftRef,
} from '@/api/client';
import ConversationChat from './ConversationChat';
import {
  REF_EMPTY_TEXT, REF_HINT_TEXT, REF_LOAD_FAILED_TEXT,
  clampSelection, groupConflicts, toRefInputs, toSelectOptions,
  type ConflictGroup, type RefSelectOption,
} from './conversation-ontology-refs';
import {
  DRAFT_REF_EMPTY_TEXT, DRAFT_REF_HINT_TEXT, DRAFT_REF_LOAD_FAILED_TEXT,
  formatDraftSnapshotTime, toDraftSelectOptions, type DraftSelectOption,
} from './conversation-draft-refs';
import type { DraftRefPrecheckResult } from '@/api/ontology-refs';

interface Props {
  activeTab?: string;
  initialThreadId?: string | null;
  ontologyId?: string;
  scenarioName?: string;
  ontologyName?: string;
}

export default function ConversationManager({ activeTab, initialThreadId, ontologyId, scenarioName, ontologyName }: Props) {
  const formId = useId();
  const [threads, setThreads] = useState<ThreadSummary[]>([]);
  const [loading, setLoading] = useState(false);
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState<string | null>(null);
  const [editValue, setEditValue] = useState('');
  const [showVersionModal, setShowVersionModal] = useState(false);
  const [creating, setCreating] = useState(false);

  // ─── 存量本体引用（spec 010） ──────────────────────────────────────────
  const [refOptions, setRefOptions] = useState<RefSelectOption[]>([]);
  const [refLoading, setRefLoading] = useState(false);
  const [refLoadFailed, setRefLoadFailed] = useState(false);
  const [maxRefCount, setMaxRefCount] = useState(20);
  const [selectedRefs, setSelectedRefs] = useState<string[]>([]);
  const [prechecking, setPrechecking] = useState(false);
  const [conflictGroups, setConflictGroups] = useState<ConflictGroup[] | null>(null);
  const [refTokens, setRefTokens] = useState<{ estimate: number; max: number; allowed: boolean } | null>(null);

  // ─── 本体草稿参考（方案 B：当前本体 AI 初稿，参考建议非硬约束） ────────────
  const [draftOptions, setDraftOptions] = useState<DraftSelectOption[]>([]);
  const [draftLoading, setDraftLoading] = useState(false);
  const [draftLoaded, setDraftLoaded] = useState(false);
  const [draftLoadFailed, setDraftLoadFailed] = useState(false);
  const [selectedDraft, setSelectedDraft] = useState<string | undefined>(undefined);
  const [draftPrecheck, setDraftPrecheck] = useState<DraftRefPrecheckResult | null>(null);
  const [draftPrechecking, setDraftPrechecking] = useState(false);
  const [draftPrecheckError, setDraftPrecheckError] = useState('');

  const load = async () => {
    setLoading(true);
    try {
      const params = new URLSearchParams();
      if (scenarioName) params.set('scenario', scenarioName);
      if (ontologyName) params.set('ontology', ontologyName);
      const list = await getThreads(params.toString());
      setThreads(list);
    } catch (e) { message.error('加载对话列表失败: ' + errorMessage(e)); } finally { setLoading(false); }
  };

  useEffect(() => { if (activeTab === 'requirements') load(); }, [activeTab, scenarioName, ontologyName]);

  // Auto-open thread from query param
  useEffect(() => {
    if (initialThreadId) setActiveThreadId(initialThreadId);
  }, [initialThreadId]);

  // 打开新建弹窗时拉候选清单：失败不阻断主流程（仍可不引用本体直接创建）
  useEffect(() => {
    if (!showVersionModal) return;
    let cancelled = false;
    setRefLoading(true);
    setRefLoadFailed(false);
    listOntologyRefCandidates({ excludeScenario: scenarioName, excludeOntology: ontologyName })
      .then((res) => {
        if (cancelled) return;
        const excluded = scenarioName && ontologyName
          ? { scenario_name: scenarioName, ontology_name: ontologyName }
          : undefined;
        setRefOptions(toSelectOptions(res.candidates, excluded));
        setMaxRefCount(res.max_count || 20);
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        setRefOptions([]);
        setRefLoadFailed(true);
        message.error(`${REF_LOAD_FAILED_TEXT}: ${errorMessage(e)}`);
      })
      .finally(() => { if (!cancelled) setRefLoading(false); });
    return () => { cancelled = true; };
  }, [showVersionModal, scenarioName, ontologyName]);

  const [preview, setPreview] = useState<string | null>(null);
  useEffect(() => {
    if (!showVersionModal || !scenarioName || !ontologyName) return;
    let cancelled = false;
    setPreview(null);
    getNextThreadVersion(scenarioName, ontologyName)
      .then(({ version }) => { if (!cancelled) setPreview(version); })
      .catch(() => { if (!cancelled) setPreview(''); });
    return () => { cancelled = true; };
  }, [showVersionModal, scenarioName, ontologyName]);

  // 打开新建弹窗时拉当前本体的 AI 初稿草稿候选：未指定本体或加载失败均不阻断创建
  useEffect(() => {
    if (!showVersionModal || !ontologyId) return;
    let cancelled = false;
    setDraftLoading(true);
    setDraftLoaded(false);
    setDraftLoadFailed(false);
    listDraftRefCandidates(ontologyId)
      .then((res) => {
        if (cancelled) return;
        setDraftOptions(toDraftSelectOptions(res.candidates));
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        setDraftOptions([]);
        setDraftLoadFailed(true);
        message.error(`${DRAFT_REF_LOAD_FAILED_TEXT}: ${errorMessage(e)}`);
      })
      .finally(() => {
        if (cancelled) return;
        setDraftLoading(false);
        setDraftLoaded(true);
      });
    return () => { cancelled = true; };
  }, [showVersionModal, ontologyId]);

  // 选中草稿即预检，提前给出体量提示；创建时仍会重新预检作为权威判定
  useEffect(() => {
    if (!showVersionModal || !ontologyId || !selectedDraft) {
      setDraftPrecheck(null);
      setDraftPrecheckError('');
      return;
    }
    let cancelled = false;
    setDraftPrechecking(true);
    setDraftPrecheck(null);
    setDraftPrecheckError('');
    precheckDraftRef(ontologyId, selectedDraft)
      .then((res) => { if (!cancelled) setDraftPrecheck(res); })
      .catch((e: unknown) => { if (!cancelled) setDraftPrecheckError(errorMessage(e)); })
      .finally(() => { if (!cancelled) setDraftPrechecking(false); });
    return () => { cancelled = true; };
  }, [showVersionModal, ontologyId, selectedDraft]);

  const handleNew = () => {
    setPreview(null);
    setSelectedRefs([]);
    setConflictGroups(null);
    setRefTokens(null);
    setSelectedDraft(undefined);
    setDraftPrecheck(null);
    setDraftPrecheckError('');
    setShowVersionModal(true);
  };

  const doCreate = async () => {
    const refs = toRefInputs(selectedRefs);
    const draftRef = ontologyId && selectedDraft
      ? { ontology_id: ontologyId, run_id: selectedDraft }
      : undefined;
    setShowVersionModal(false);
    setConflictGroups(null);
    setCreating(true);
    try {
      const thread = await createThread(
        '新定稿', scenarioName || '', ontologyName || '',
        refs.length ? refs : undefined, draftRef,
      );
      message.success(thread.version ? `定稿已创建，版本号为 ${thread.version}` : '定稿已创建');
      setActiveThreadId(thread.id);
    } catch (e) { message.error('创建失败: ' + errorMessage(e)); } finally { setCreating(false); }
  };

  /**
   * 预检 → 分支（spec 010 US3 + 方案 B 草稿参考）：
   * - 草稿超限：阻断并给出可操作提示，保持弹窗打开；
   * - 超限：阻断并给出可操作提示，保持弹窗打开；
   * - 有冲突：弹第二层 Modal，取消后**保留**已选状态；
   * - 无冲突：直接创建。
   * 预检期间必须有加载态，禁止静默等待（章程 IV 三态）。
   */
  const handleConfirmNew = async () => {
    setPrechecking(true);
    try {
      if (selectedDraft) {
        if (!ontologyId) { message.error('缺少本体标识，无法引用草稿'); return; }
        setDraftPrechecking(true);
        try {
          const draft = await precheckDraftRef(ontologyId, selectedDraft);
          setDraftPrecheck(draft);
          if (!draft.allowed) {
            message.error(draft.reason || '草稿参考内容超出限制，请改选其他草稿');
            return;
          }
        } finally {
          setDraftPrechecking(false);
        }
      }
      if (selectedRefs.length === 0) { await doCreate(); return; }

      const result = await precheckOntologyRefs(toRefInputs(selectedRefs));
      setRefTokens({ estimate: result.token_estimate, max: result.max_tokens, allowed: result.allowed });
      if (!result.allowed) {
        message.error(result.reason || '引用内容超出限制，请减少勾选');
        return;
      }
      if (result.conflicts.length > 0) {
        setConflictGroups(groupConflicts(result.conflicts));
        return;
      }
      await doCreate();
    } catch (e) {
      // 预检失败不自动创建：否则会绕过冲突与超限校验
      message.error('预检失败: ' + errorMessage(e));
    } finally {
      setPrechecking(false);
    }
  };

  const handleDelete = (id: string) => {
    Modal.confirm({
      title: <span style={{color:'#fff'}}>确认删除</span>,
      content: <span style={{color:'#ef4444'}}>删除后不可恢复，确定要删除吗？</span>,
      okText: '确认删除', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => {
        try { await deleteThread(id); message.success('已删除'); await load(); } catch (e) { message.error(errorMessage(e)); }
      },
    });
  };

  const handleCancelEdit = () => {
    setEditingTitle(null);
    setEditValue('');
  };

  const handleRename = async (id: string) => {
    if (!editValue.trim()) { setEditingTitle(null); return; }
    try {
      await updateThread(id, { title: editValue.trim() });
      message.success('已重命名');
      setEditingTitle(null);
      await load();
    } catch (e) { message.error(errorMessage(e)); }
  };

  const selectOptions = useMemo(
    () => refOptions.map(option => ({ ...option })),
    [refOptions],
  );

  if (activeThreadId) {
    return <ConversationChat threadId={activeThreadId} ontologyId={ontologyId} onBack={() => { setActiveThreadId(null); load(); }} scenarioName={scenarioName} ontologyName={ontologyName} />;
  }

  const columns = [
    {
      title: '定稿标题', dataIndex: 'title', key: 'title',
      render: (v: string, r: ThreadSummary) => {
        if (editingTitle === r.id) {
          return (
            <Space.Compact style={{ width: '100%' }}>
              <Input aria-label="定稿标题" size="small" value={editValue} onChange={e => setEditValue(e.target.value)}
                onPressEnter={() => handleRename(r.id)}
                className="bg-dark-bg border-dark-border text-text-primary" autoFocus />
              <Button type="link" size="small" aria-label="保存定稿标题" icon={<CheckOutlined />} onClick={() => handleRename(r.id)}
                style={{ color: '#10b981', height: 24, width: 24 }} />
              <Button type="link" size="small" aria-label="取消编辑标题" icon={<CloseOutlined />} onClick={handleCancelEdit}
                style={{ color: '#ef4444', height: 24, width: 24 }} />
            </Space.Compact>
          );
        }
        return (
          <button type="button" className="text-left text-text-primary hover:text-accent-blue focus-visible:ring-2 focus-visible:ring-blue-400"
            onClick={() => setActiveThreadId(r.id)}>
            {v || '未命名定稿'}
          </button>
        );
      },
    },
    { title: '版本', dataIndex: 'version', key: 'version', width: 100 },
    { title: '创建时间', dataIndex: 'created_at', key: 'created_at', width: 200,
      render: (v: string) => <span className="text-text-secondary text-sm">{v ? new Date(v).toLocaleString() : '-'}</span> },
    { title: '最后更新', dataIndex: 'updated_at', key: 'updated_at', width: 200,
      render: (v: string) => <span className="text-text-secondary text-sm">{v ? new Date(v).toLocaleString() : '-'}</span> },
    { title: '状态', dataIndex: 'status', key: 'status', width: 180,
      render: (v: string) => <Tag color={v === 'documented' ? 'green' : 'blue'}>{v === 'documented' ? '已生成文档' : '探索中'}</Tag> },
    {
      title: '操作', key: 'actions', width: 180,
      render: (_: unknown, r: ThreadSummary) => (
        <Space>
          <Button type="link" size="small" icon={<MessageOutlined />} onClick={() => setActiveThreadId(r.id)}>定稿</Button>
          <Button type="link" size="small" icon={<EditOutlined />}
            onClick={() => { setEditingTitle(r.id); setEditValue(r.title); }}>编辑</Button>
          <Button type="link" size="small" danger aria-label="删除定稿" icon={<DeleteOutlined />} onClick={() => handleDelete(r.id)} />
        </Space>
      ),
    },
  ];

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-base font-semibold text-text-primary">定稿管理</h3>
        <Button type="primary" icon={<PlusOutlined />} onClick={handleNew}>新建定稿</Button>
      </div>
      <p className="text-text-muted text-xs mb-3">管理和查看所有人机定稿会话。点击「定稿」或「定稿标题」进入定稿，点击「新建定稿」开始新一轮人机协同定稿。通过逐阶段确认与定稿，你可以对需求进行智能评估验证，并生成需求文档</p>
      <Table
        dataSource={threads}
        columns={columns}
        rowKey="id"
        loading={loading}
        pagination={false}
        className="bg-transparent"
      />

      {/* Version + 引用存量本体 modal for new finalization */}
      <Modal
        title="新建定稿"
        open={showVersionModal}
        onOk={handleConfirmNew}
        onCancel={() => { if (!prechecking) setShowVersionModal(false); }}
        okText="确认创建"
        cancelText="取消"
        confirmLoading={prechecking}
        maskClosable={!prechecking}
        closable={!prechecking}
        cancelButtonProps={{ disabled: prechecking }}
      >
        <div className="py-3">
          <p role="status" className="text-text-secondary text-sm">
            {preview === null && scenarioName && ontologyName ? '正在获取版本号…' : (
              <>{preview ? <>预计版本号为 <strong>{preview}</strong></> : '创建时自动分配版本号'}，创建后不可修改。</>
            )}
          </p>
        </div>

        <div className="pb-1">
          <div className="flex items-center justify-between mb-2">
            <label htmlFor={formId + "-refs"} className="text-text-secondary text-sm">引用存量本体（可选）</label>
            {selectedRefs.length > 0 && (
              <span className="text-text-muted text-xs">已选 {selectedRefs.length} / {maxRefCount}</span>
            )}
          </div>
          <Select
            id={formId + "-refs"}
            mode="multiple"
            allowClear
            style={{ width: '100%' }}
            aria-label="引用存量本体"
            placeholder={refLoading ? '正在加载…' : '不选则与改动前一致'}
            loading={refLoading}
            disabled={refLoading}
            value={selectedRefs}
            onChange={(values: string[]) => {
              const { values: next, truncated } = clampSelection(values, maxRefCount);
              if (truncated) message.warning(`一次最多引用 ${maxRefCount} 个本体，请分批创建`);
              setSelectedRefs(next);
            }}
            options={selectOptions}
            optionRender={(option) => {
              const data = option.data as RefSelectOption;
              const secondary = data.disabled
                ? data.reason
                : [
                  data.description,
                  `概念 ${data.counts.concepts} / 函数 ${data.counts.functions} / 行为 ${data.counts.behaviors}`,
                  data.deployed_version ? `已部署 ${data.deployed_version}` : '',
                ].filter(Boolean).join(' · ');
              return (
                <div className="py-0.5">
                  <div className="text-text-primary text-sm">{data.label}</div>
                  <div className="text-text-muted text-xs">{secondary}</div>
                </div>
              );
            }}
          />
          <p className="text-text-muted text-xs mt-2">{REF_HINT_TEXT}</p>
          {refLoadFailed && !refLoading && (
            <p className="text-text-muted text-xs mt-1">{REF_EMPTY_TEXT}</p>
          )}
        </div>

        {ontologyId && (
          <div className="pb-1 mt-4">
            <label htmlFor={formId + "-draft"} className="text-text-secondary text-sm block mb-2">引用 AI 初稿草稿（可选）</label>
            <Select
              id={formId + "-draft"}
              allowClear
              style={{ width: '100%' }}
              aria-label="引用 AI 初稿草稿"
              placeholder={draftLoading ? '正在加载…' : '不选则不引用草稿'}
              loading={draftLoading}
              disabled={draftLoading}
              value={selectedDraft}
              onChange={(value?: string) => setSelectedDraft(value)}
              options={draftOptions}
              optionRender={(option) => {
                const data = option.data as DraftSelectOption;
                const secondary = data.disabled
                  ? data.reason
                  : [
                    data.delivery_label ? `交付状态：${data.delivery_label}` : '',
                    data.created_at ? `创建于 ${formatDraftSnapshotTime(data.created_at)}` : '',
                    `问答 ${data.question_count} 条`,
                  ].filter(Boolean).join(' · ');
                return (
                  <div className="py-0.5">
                    <div className="text-text-primary text-sm">{data.label}</div>
                    <div className="text-text-muted text-xs">{secondary}</div>
                  </div>
                );
              }}
            />
            <p className="text-text-muted text-xs mt-2">{DRAFT_REF_HINT_TEXT}</p>
            {draftLoaded && !draftLoading && !draftLoadFailed && draftOptions.length === 0 && (
              <p className="text-text-muted text-xs mt-1">{DRAFT_REF_EMPTY_TEXT}</p>
            )}
            {draftLoadFailed && !draftLoading && (
              <p className="text-text-muted text-xs mt-1">{DRAFT_REF_LOAD_FAILED_TEXT}</p>
            )}
            {selectedDraft && draftPrechecking && (
              <p role="status" className="text-text-muted text-xs mt-1">正在预检草稿参考内容…</p>
            )}
            {selectedDraft && !draftPrechecking && draftPrecheck && (
              <p className={draftPrecheck.allowed ? 'text-text-muted text-xs mt-1' : 'text-red-400 text-xs mt-1'}>
                {draftPrecheck.allowed
                  ? `草稿参考内容约 ${draftPrecheck.token_estimate} / ${draftPrecheck.max_tokens} tokens（概念 ${draftPrecheck.counts.concepts} / 属性 ${draftPrecheck.counts.attributes} / 关系 ${draftPrecheck.counts.relations} / 约束 ${draftPrecheck.counts.constraints} / 原始 CQ ${draftPrecheck.counts.cqs}）`
                  : (draftPrecheck.reason || `草稿参考内容约 ${draftPrecheck.token_estimate} tokens，超过上限 ${draftPrecheck.max_tokens}`)}
              </p>
            )}
            {selectedDraft && !draftPrechecking && draftPrecheckError && (
              <p role="alert" className="text-red-400 text-xs mt-1">草稿预检失败：{draftPrecheckError}</p>
            )}
          </div>
        )}
      </Modal>

      {/* 冲突确认：第二层 Modal，取消后不关闭新建弹窗、不丢已选状态 */}
      <Modal
        title="引用本体存在命名冲突"
        open={conflictGroups !== null}
        onOk={() => { void doCreate(); }}
        onCancel={() => setConflictGroups(null)}
        okText="仍然创建"
        cancelText="返回调整"
        width={640}
      >
        <Alert
          type="warning"
          showIcon
          className="mb-3"
          message="冲突不阻止创建，但请确认这些命名为你有意为之"
        />
        {refTokens && (
          <p className="text-text-muted text-xs mb-3">
            引用内容约 {refTokens.estimate} tokens（上限 {refTokens.max}），仍在范围内
          </p>
        )}
        {conflictGroups?.map(group => (
          <div key={group.title} className="mb-3">
            <p className="text-text-primary text-sm font-medium mb-1">{group.title}</p>
            <ul className="list-disc pl-5">
              {group.items.map(item => (
                <li key={item.name} className="text-text-secondary text-sm mb-1">
                  <span className="text-text-primary">{item.name}</span>
                  {item.lines.length > 0 && (
                    <ul className="list-[circle] pl-4">
                      {item.lines.map(line => (
                        <li key={line} className="text-text-muted text-xs">{line}</li>
                      ))}
                    </ul>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </Modal>

      {/* Creating modal */}
      <Modal
        title="创建定稿"
        open={creating}
        footer={null}
        closable={false}
        centered
        width={300}
      >
        <div className="flex flex-col items-center py-6 gap-3">
          <Spin size="large" />
          <p className="text-text-secondary text-sm">正在创建定稿...</p>
        </div>
      </Modal>
    </div>
  );
}
