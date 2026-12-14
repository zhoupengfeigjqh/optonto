'use client';

/**
 * 连接测试弹窗（自 DataEngineTable.tsx 抽取）。
 *
 * 纯展示组件：请求参数表单与响应结果全部由父组件持有，
 * 本组件只负责渲染与把用户输入回传（参数值变更 / 发送 / 关闭）。
 */
import type { BehaviorResult } from '@/api/data-engines';
import { Button, Input, Modal } from 'antd';
import { SendOutlined } from '@ant-design/icons';
import type { DataEngine } from '@/api/client';

/**
 * 事务失败的结构化补充说明（016）：`第 N 步 · 原因 X · 已回滚 · 可重试`。
 *
 * 后端只在事务接口的失败信封里给 `reason`/`step`/`rolled_back`/`retryable`；
 * 普通失败没有这些键，返回空串 → 渲染层不加任何东西（不回归）。
 * 「提交阶段断连」没有 `rolled_back`（结果不确定），必须显式提示核对数据，不能按已回滚展示。
 */
export function failureNote(error: unknown): string {
  if (!error || typeof error !== 'object') return '';
  const detail = error as {
    reason?: unknown; step?: unknown; rolled_back?: unknown; retryable?: unknown;
  };
  const parts: string[] = [];
  if (typeof detail.step === 'number' && detail.step > 0) parts.push(`第 ${detail.step} 步`);
  if (typeof detail.reason === 'string' && detail.reason) parts.push(`原因：${detail.reason}`);
  if (detail.rolled_back === true) parts.push('已回滚');
  else if (detail.rolled_back === false) parts.push('未执行写入');
  else if (detail.reason === 'upstream_error') parts.push('事务结果不确定，请核对数据');
  if (detail.retryable === true) parts.push('可重试');
  else if (detail.retryable === false) parts.push('不可重试');
  return parts.join(' · ');
}

interface Props {
  open: boolean;
  /** 被测试的引擎（null 时不渲染内容） */
  engine: DataEngine | null;
  /** 行为显示名解析（本体行为名 → 展示名） */
  behaviorLabel: string;
  /** 请求参数初值：本体参数名 → 值 */
  params: Record<string, string | boolean>;
  /** 必填标记：本体参数名 → 是否必填 */
  required: Record<string, boolean>;
  /** 响应结果（含 error 字段表示失败） */
  result: BehaviorResult | null;
  loading: boolean;
  /** 参数展示名解析（本体参数名 → 中文展示名） */
  paramLabel: (paramKey: string) => string;
  onParamChange: (paramKey: string, value: string) => void;
  onSend: () => void;
  onClose: () => void;
}

export default function ConnectTestModal({
  open, engine, behaviorLabel, params, required, result, loading, paramLabel, onParamChange, onSend, onClose,
}: Props) {
  // 统一信封：业务失败是 success=false + error（调用方 catch 的异常则只有 error 字段）
  const failed = result && (result.success === false || (result.error != null));
  return (
    <Modal
      title={engine ? `连接测试 - ${behaviorLabel}` : '连接测试'}
      open={open} onCancel={onClose} width={700} footer={null}
    >
      {engine && (
        <div className="space-y-4">
          <div>
            <span className="text-text-muted text-xs">目标接口：</span>
            <code className="text-accent-green text-xs ml-1">
              {engine.target?.server_url
                ? `MCP  ${engine.target.tool_name} @ ${engine.target.server_url}`
                : '(未配置)'}
            </code>
          </div>
          {Object.keys(params).length > 0 && (
            <div>
              <span className="text-text-muted text-xs mb-2 block">请求参数</span>
              <div className="space-y-1.5">
                {Object.entries(params).map(([k, v]) => (
                  <div key={k} className="flex items-center gap-2">
                    <span className="w-28 text-text-secondary text-xs shrink-0">
                      {required[k] && <span className="text-red-400 mr-0.5">*</span>}{paramLabel(k)}
                    </span>
                    {typeof v === 'boolean' ? null : (v.startsWith('{') || v.startsWith('[')) ? (
                      <Input.TextArea size="small" value={v} onChange={e => onParamChange(k, e.target.value)} rows={3}
                        className="flex-1 bg-dark-bg border-dark-border text-text-primary font-mono text-xs" />
                    ) : (
                      <Input size="small" value={v} onChange={e => onParamChange(k, e.target.value)}
                        className="flex-1 bg-dark-bg border-dark-border text-text-primary" />
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          <Button type="primary" icon={<SendOutlined />} onClick={onSend} loading={loading} block>发送请求</Button>

          {result && (
            <div>
              <span className="text-text-muted text-xs mb-1 block">响应结果</span>
              <pre className="bg-dark-bg border border-dark-border rounded p-3 text-xs font-mono max-h-64 overflow-y-auto whitespace-pre-wrap">
                {failed ? (
                  <span className="text-red-400">
                    {typeof result.error === 'string' ? result.error : (result.error?.message || '调用失败')}
                    {/* 事务失败：第几步 / 是否回滚 / 能否重试（普通失败没有这些键，不渲染）
                        用 text-secondary 而非 text-muted：这是排障关键信息，3.4:1 的弱对比读不清 */}
                    {typeof result.error === 'object' && failureNote(result.error) && (
                      <span className="block text-text-secondary mt-1">{failureNote(result.error)}</span>
                    )}
                  </span>
                ) : (
                  <span className="text-accent-green">{JSON.stringify(result, null, 2)}</span>
                )}
              </pre>
            </div>
          )}
        </div>
      )}
    </Modal>
  );
}
