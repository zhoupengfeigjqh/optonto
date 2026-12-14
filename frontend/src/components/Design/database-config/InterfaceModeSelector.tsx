'use client';

/**
 * 「新建接口」弹窗的模式入口（016，US2）：自定义 SQL 查询 / 自定义事务，二者互斥。
 *
 * 受控组件（值由弹窗持有），只负责两件事：
 * - 两个入口同受连接的 `allow_custom_sql` 控制，关闭时**整体不渲染**（FR-021）；
 * - 勾选任一入口自动取消另一个，再点一次回到 `none`（= 仍走原有表操作流程）。
 *
 * 用 `Checkbox` 而不是 `Radio`：都不选是合法状态（表模式），`Radio` 无法表达「取消」。
 */
import { Checkbox } from 'antd';

export type InterfaceMode = 'none' | 'custom' | 'script';

interface Props {
  allowCustomSql: boolean;
  value: InterfaceMode;
  onChange: (mode: InterfaceMode) => void;
}

// 与弹窗内其它 label 同口径（12px / text-muted），色值走 CSS 变量而非字面量
const LABEL_STYLE = { fontSize: 12, color: 'var(--text-muted)' } as const;

export default function InterfaceModeSelector({ allowCustomSql, value, onChange }: Props) {
  if (!allowCustomSql) return null;

  const toggle = (mode: Exclude<InterfaceMode, 'none'>) => {
    // 再点一次已选中的入口 = 取消（回到表模式），否则切到该模式并自动取消另一个
    onChange(value === mode ? 'none' : mode);
  };

  return (
    <div role="group" aria-label="接口模式" className="flex flex-wrap items-center gap-4">
      <Checkbox
        checked={value === 'custom'}
        onChange={() => toggle('custom')}
        aria-label="使用自定义 SQL 查询"
      >
        <span style={LABEL_STYLE}>使用自定义 SQL 查询（不走表字段生成）</span>
      </Checkbox>
      <Checkbox
        checked={value === 'script'}
        onChange={() => toggle('script')}
        aria-label="使用自定义事务"
      >
        <span style={LABEL_STYLE}>使用自定义事务（多步原子写，失败整体回滚）</span>
      </Checkbox>
    </div>
  );
}
