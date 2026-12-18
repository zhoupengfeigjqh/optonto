'use client';

import { errorMessage } from '@/lib/values';
import { useEffect, useMemo, useState, useCallback } from 'react';
import { Button, Modal, Select, Spin, message } from 'antd';
import { CloudUploadOutlined, MergeCellsOutlined } from '@ant-design/icons';
import CodeMirror from '@uiw/react-codemirror';
import { yaml as yamlLang } from '@codemirror/lang-yaml';
import { dump as dumpYaml } from 'js-yaml';
import {
  getDeployVersions, getDeployPreview, deployOntology,
  getDeployedOntology, getVersionPreview,
  saveVersionToDisk, getDeployedVersion, DeployVersion,
} from '@/api/client';
import { splitDoc, ALL, KEY_LABELS } from '@/utils/yaml-segments';
import { formatMergeSkipped, MergeSkipped } from './deploy-merge';

interface Props {
  hasVersion?: boolean;
  onVersionChange?: () => Promise<void>;
  ontologyId: string;
  activeTab?: string;
}

type PreviewSource = 'thread' | 'version-dir' | 'deployed';

const STAT_LABELS: Record<string, string> = {
  concepts: '概念', concept_relations: '概念关系', object_relations: '对象关系', functions: '函数',
  behaviors: '行为', rules: '规则',
};

export default function OntologyDeployer({ ontologyId, activeTab, hasVersion = true, onVersionChange }: Props) {
  const [versions, setVersions] = useState<DeployVersion[]>([]);
  const [version, setVersion] = useState<string>('');
  const [deployedVersion, setDeployedVersion] = useState<string>('');

  const [preview, setPreview] = useState<{
    content: string;
    stats: Record<string, number>;
    skipped?: MergeSkipped;
  } | null>(null);
  const [previewSource, setPreviewSource] = useState<PreviewSource>('thread');
  const [deploying, setDeploying] = useState(false);
  const [merging, setMerging] = useState(false);
  const [loadingVersions, setLoadingVersions] = useState(true);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [activeKey, setActiveKey] = useState<string>(ALL);

  // 存档状态与健康度都来自 /deploy/versions 的 health —— 不再单独发一次 version-exists 请求：
  // 那次请求失败时旧代码把它当成「未存档」，会点亮「本体合并」并覆盖已有存档。
  const currentHealth = useMemo(
    () => versions.find(v => v.version === version)?.health,
    [versions, version],
  );
  // 存档不一致时重新预览原始分片，允许合并修复。
  const archived = !!currentHealth?.exists && !currentHealth.stale;

  // ── 加载版本列表 ──
  const loadVersions = useCallback(async () => {
    setLoadingVersions(true);
    try {
      const [verRes, depRes] = await Promise.all([
        getDeployVersions(ontologyId),
        getDeployedVersion(ontologyId),
      ]);
      setVersions(verRes.versions);
      setDeployedVersion(depRes.deployed_version || '');
      setVersion(current => verRes.versions.some(v => v.version === current)
        ? current : (verRes.versions[0]?.version ?? ''));
    } catch (e) {
      message.error('加载版本失败: ' + errorMessage(e));
    } finally {
      setLoadingVersions(false);
    }
  }, [ontologyId]);

  // ── 加载预览（根据情况选择来源） ──
  const loadPreview = useCallback(async (v: string, isArchived: boolean, cancelled: () => boolean) => {
    if (!v) return;
    setLoadingPreview(true);
    setPreview(null);
    setActiveKey(ALL);
    try {
      // 情况 1：选中版本 = 当前部署版本 → 直接展示部署目录下的原始 yaml
      if (v === deployedVersion) {
        const res = await getDeployedOntology(ontologyId);
        if (cancelled()) return;
        setPreview({ content: res.content, stats: {} });
        setPreviewSource('deployed');
        return;
      }

      // 情况 2：版本已存档 → 从版本目录读取已合并好的产物
      if (isArchived) {
        const res = await getVersionPreview(ontologyId, v);
        if (cancelled()) return;
        const content = dumpYaml(res.merged, { noRefs: true, lineWidth: -1 });
        setPreview({ content, stats: res.stats, skipped: res.merged?.metadata?.merge_skipped });
        setPreviewSource('version-dir');
        return;
      }

      // 情况 3：版本未存档 → 从 thread 分片现场合并
      const res = await getDeployPreview(ontologyId, v);
      if (cancelled()) return;
      const content = dumpYaml(res.merged, { noRefs: true, lineWidth: -1 });
      setPreview({ content, stats: res.stats, skipped: res.merged?.metadata?.merge_skipped });
      setPreviewSource('thread');
    } catch (e) {
      if (cancelled()) return;
      message.error('加载预览失败: ' + errorMessage(e));
      setPreview(null);
    } finally {
      if (!cancelled()) setLoadingPreview(false);
    }
  }, [ontologyId, deployedVersion]);

  // 版本（或其存档状态）变化时重新加载
  useEffect(() => {
    let cancelled = false;
    if (version) loadPreview(version, archived, () => cancelled);
    return () => { cancelled = true; };
  }, [version, ontologyId, deployedVersion, archived, loadPreview]);

  // 首次加载
  useEffect(() => {
    if (activeTab === 'deployment') loadVersions();
  }, [loadVersions, activeTab]);

  const currentDocs = useMemo(
    () => versions.find(v => v.version === version)?.docs ?? [],
    [versions, version],
  );

  const yamlDoc = useMemo(() => (preview ? splitDoc(preview.content) : null), [preview]);

  const statsText = preview
    ? Object.entries(preview.stats).filter(([, n]) => n > 0).map(([k, n]) => `${STAT_LABELS[k] ?? k}:${n}`).join(' ')
    : '';

  /** 合并时被丢弃的同名条目——此前只落在 metadata 里，界面完全看不到 */
  const mergeNotice = formatMergeSkipped(preview?.skipped);

  // ── 按钮状态 ──
  const isCurrentDeployed = version === deployedVersion && !!deployedVersion;
  const ready = !!version && !!preview && !loadingPreview && !loadingVersions && !merging && !deploying && !isCurrentDeployed;
  const canMerge = ready && !archived && previewSource === 'thread';
  const canDeploy = ready && archived && previewSource === 'version-dir';

  // ── 本体合并 ──
  const handleMerge = async () => {
    if (!version) return;
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>确认本体合并</span>,
      content: (
        <div className="text-text-secondary text-sm space-y-1">
          <p>将把版本 <strong className="text-accent-blue">{version}</strong> 的所有 thread 分片合并后，输出到：</p>
          <p className="font-mono text-xs bg-dark-card border border-dark-border rounded px-2 py-1">
            versions/{version}/
          </p>
          <p className="text-text-muted">合并会覆盖该版本的本体、权限和数据引擎配置，已保存的人工修改也会被替换。</p>
          {!hasVersion && <p>首个完整版本合并后会自动激活，后续版本需手动部署。</p>}
        </div>
      ),
      okText: '确认合并', cancelText: '取消',
      onOk: async () => {
        setMerging(true);
        try {
          const res = await saveVersionToDisk(ontologyId, version);
          message.success(res.message);
          // 刷新版本列表：存档状态（archived）与健康标志都来自这里
          await Promise.all([loadVersions(), onVersionChange?.()]);
        } catch (e) {
          message.error('合并失败: ' + errorMessage(e));
        } finally {
          setMerging(false);
        }
      },
    });
  };

  // ── 部署 ──
  const handleDeploy = () => {
    if (!preview) return;
    Modal.confirm({
      title: <span style={{ color: '#fff' }}>确认部署</span>,
      content: (
        <div className="text-text-secondary text-sm space-y-1">
          <p>将切换至版本 <strong className="text-accent-blue">{version}</strong></p>
          <p className="font-mono text-xs bg-dark-card border border-dark-border rounded px-2 py-1">versions/{version}/（本体、权限、数据引擎、函数代码和技能）</p>
          <p className="text-amber-400">
            仅切换生效版本。原版本保留，后续编辑直接保存到新选中的版本。
          </p>
        </div>
      ),
      okText: '确认部署', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => {
        setDeploying(true);
        try {
          const res = await deployOntology(ontologyId, version);
          message.success(res.message);
          setDeployedVersion(version);
          await onVersionChange?.();
        } catch (e) {
          message.error('部署失败: ' + errorMessage(e));
        } finally {
          setDeploying(false);
        }
      },
    });
  };

  // ── 渲染提示文本 ──
  const renderHint = () => {
    if (!version) return '';
    if (currentHealth?.stale && !isCurrentDeployed && currentHealth.exists) {
      return `⚠ 版本「${version}」的存档不可信：${currentHealth.reason}。请重新执行「本体合并」覆盖它。`;
    }
    if (isCurrentDeployed) {
      return `当前部署版本「${deployedVersion}」，展示已部署的本体内容。如需部署其他版本，请选择其他版本。`;
    }
    if (archived) {
      return `版本「${version}」已存档，展示已保存的本体内容。点击「部署」将其部署为当前版本。`;
    }
    return `版本「${version}」尚未存档，展示 thread 合并后的预览。点击「本体合并」将结果保存到版本目录。`;
  };

  return (
    <div className="flex flex-col h-full">
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-base font-semibold text-text-primary">本体部署</h3>
        <div className="flex items-center gap-2">
          <Select
            style={{ minWidth: 260 }}
            placeholder="选择版本"
            value={version || undefined}
            disabled={merging || deploying}
            onChange={v => { if (v !== version) { setPreview(null); setVersion(v); } }}
            loading={loadingVersions}
            options={versions.map(v => ({
              value: v.version,
              label: `${v.version || '（无版本）'}${v.health?.stale ? ' ⚠ 存档不一致' : ''}${v.version === deployedVersion ? ' ✅ 当前部署' : ''} · ${v.count} 个分片`,
            }))}
          />
          <Button
            icon={<MergeCellsOutlined />}
            onClick={handleMerge}
            loading={merging}
            disabled={!canMerge}
          >
            本体合并
          </Button>
          <Button
            type="primary"
            danger
            icon={<CloudUploadOutlined />}
            onClick={handleDeploy}
            loading={deploying}
            disabled={!canDeploy}
          >
            部署
          </Button>
        </div>
      </div>

      <p className="text-text-muted text-xs mb-3">{renderHint()}{!hasVersion && '首个完整版本合并后会自动激活，后续版本需手动部署。'}</p>

      {loadingVersions || loadingPreview ? (
        <div className="flex items-center justify-center h-64"><Spin /></div>
      ) : !preview ? (
        <div className="py-10 text-center text-text-muted text-sm">
          {versions.length === 0
            ? '当前本体还没有已生成的版本，请先在「需求汇总」中对需求文档执行「本体生成」。'
            : '请选择一个版本查看合并结果。'}
        </div>
      ) : (
        <>
          {mergeNotice && (
            <div className="mb-2 rounded border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs text-amber-300">
              ⚠ {mergeNotice}
            </div>
          )}
          <div className="mb-3 flex flex-wrap items-center gap-2">
            {previewSource === 'thread' && currentDocs.map(d => (
              <span key={d.md} className="px-2 py-0.5 text-xs rounded bg-dark-card border border-dark-border text-text-secondary">
                {d.md} <span className="text-text-muted">→ {d.yaml}</span>
              </span>
            ))}
            <span className="text-xs text-text-muted ml-auto">
              {previewSource === 'deployed' && `📦 已部署${deployedVersion ? ` · ${deployedVersion}` : ''}`}
              {previewSource === 'version-dir' && `📁 已存档 · ${version}`}
              {previewSource === 'thread' && '🔄 合并预览'}
              {statsText ? ` · ${statsText}` : ''}
            </span>
          </div>
          <div className="flex flex-1 min-h-0 border border-dark-border rounded-lg overflow-hidden bg-dark-bg">
            <div className="w-28 shrink-0 border-r border-dark-border flex flex-col bg-dark-card">
              <div className="px-3 py-2 text-xs text-text-muted border-b border-dark-border">一级目录</div>
              <div className="flex-1 overflow-y-auto p-1">
                {[ALL, ...(yamlDoc?.segs ?? []).map(segment => segment.key)].map(key => (
                  <button
                    type="button"
                    key={key}
                    aria-pressed={activeKey === key}
                    className={`block w-full text-left px-2 py-1.5 rounded text-sm mb-0.5 transition-colors focus-visible:ring-2 focus-visible:ring-blue-400 ${
                      activeKey === key ? 'bg-accent-blue/15 text-accent-blue' : 'text-text-secondary hover:bg-dark-hover'
                    }`}
                    onClick={() => setActiveKey(key)}
                  >
                    {key === ALL ? '全部' : KEY_LABELS[key] ?? key}
                  </button>
                ))}
              </div>
            </div>
            <div className="flex-1 min-w-0 flex flex-col">
              <CodeMirror
                value={
                  activeKey === ALL
                    ? preview.content
                    : (yamlDoc?.segs.find(s => s.key === activeKey)?.text ?? '')
                }
                extensions={[yamlLang()]}
                theme="dark"
                height="calc(100vh - 320px)"
                editable={false}
                style={{ fontSize: 13 }}
                basicSetup={{ lineNumbers: true, foldGutter: true, highlightActiveLine: true, autocompletion: false }}
              />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
