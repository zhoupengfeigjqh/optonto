'use client';

/**
 * 接口预览面板（从 CreateInterfacesModal 拆出，保持单文件 ≤500 行）：
 * 展示生成后的工具名/标题、入参必填口径、冲突与警告。
 */
import { Tag } from 'antd';
import type { InterfacePreview } from '@/api/database-connections';
import { describeRequirement, summarizeInputSchema } from './interface-schema-view';

interface Props {
  preview: InterfacePreview;
}

export default function InterfacePreviewPanel({ preview }: Props) {
  return (
    <div className="border border-dark-border rounded-lg p-3 space-y-2">
      {preview.tools.map(tool => {
        const summary = summarizeInputSchema(tool.inputSchema);
        return (
          <div key={tool.name} className="space-y-1">
            <div className="flex flex-wrap items-center gap-1">
              <Tag color={preview.conflicts.includes(tool.name) ? 'orange' : 'blue'}>{tool.name}</Tag>
              <span className="text-text-muted text-xs">{tool.title}</span>
            </div>
            {/* 入参可见：必填标红、至少传一个标蓝，保存前就能核对口径 */}
            <div className="flex flex-wrap gap-1">
              {summary.params.length === 0 ? (
                <span className="text-text-muted text-xs">无业务入参</span>
              ) : (
                summary.params.map(param => (
                  <Tag
                    key={param.name}
                    color={param.required ? 'red' : param.inAnyGroup ? 'geekblue' : 'default'}
                    className="mb-0.5"
                  >
                    {param.name}
                    <span className="text-text-muted ml-1 text-xs">{param.type}</span>
                  </Tag>
                ))
              )}
            </div>
            <p className="text-text-muted text-xs">{describeRequirement(summary)}</p>
          </div>
        );
      })}
      {preview.conflicts.length > 0 && (
        <p className="text-text-muted text-xs">
          同名接口：{preview.conflicts.join('、')}（保存会覆盖，工具名与描述以本次为准）
        </p>
      )}
      {preview.warnings.map(item => (
        <p key={item} className="text-text-muted text-xs">{item}</p>
      ))}
    </div>
  );
}
