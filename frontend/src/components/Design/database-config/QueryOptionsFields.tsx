'use client';

/**
 * 查询接口选项控件：模糊查询开关（表模式与自定义 SQL 共用）与表模式的必填方式选择。
 * 从弹窗/编辑器中抽出，避免单文件超过 500 行（章程 I）。
 */
import { Checkbox, Select } from 'antd';
import { REQUIRE_OPTIONS, type RequireMode } from './interface-options';

interface FuzzyOptionProps {
  checked: boolean;
  disabled?: boolean;
  hint: string;
  onChange: (checked: boolean) => void;
}

/** 模糊查询开关：选择后所有字符串输入参数支持包含匹配 */
export function QueryFuzzyOption({ checked, disabled = false, hint, onChange }: FuzzyOptionProps) {
  return (
    <div className="flex items-start gap-2">
      <Checkbox
        aria-label="模糊查询"
        checked={checked}
        disabled={disabled}
        onChange={e => onChange(e.target.checked)}
      >
        <span className="text-text-primary text-xs">模糊查询</span>
      </Checkbox>
      <span className="text-text-muted text-xs">{hint}</span>
    </div>
  );
}

interface QueryOptionsFieldsProps {
  requireMode: RequireMode;
  hasFilterFields: boolean;
  fuzzy: boolean;
  onRequireModeChange: (mode: RequireMode) => void;
  onFuzzyChange: (checked: boolean) => void;
}

/** 表模式查询的「必填方式 + 模糊查询」选项行 */
export default function QueryOptionsFields({
  requireMode, hasFilterFields, fuzzy, onRequireModeChange, onFuzzyChange,
}: QueryOptionsFieldsProps) {
  const requireHint = !hasFilterFields
    ? '先选过滤字段，再设置必填方式'
    : requireMode === 'any'
      ? '所选过滤字段至少需传一个'
      : requireMode === 'all'
        ? '所选过滤字段全部必传'
        : '所选过滤字段均可选';
  const fuzzyHint = hasFilterFields
    ? '所选过滤字段中字符串列按包含匹配，非字符串列保持精确匹配；空串跳过'
    : '先选过滤字段，再开启模糊查询';
  return (
    <div className="flex gap-2">
      <div className="flex-1">
        <span className="text-text-muted text-xs">查询·必填方式</span>
        <Select
          value={requireMode}
          onChange={onRequireModeChange}
          options={REQUIRE_OPTIONS}
          disabled={!hasFilterFields}
          style={{ width: '100%' }}
          popupClassName="!bg-dark-card"
          aria-label="查询必填方式"
        />
        <p className="text-text-muted text-xs mt-1">{requireHint}</p>
      </div>
      <div className="flex-1">
        <span className="text-text-muted text-xs">查询·模糊查询</span>
        <div className="mt-1">
          <QueryFuzzyOption
            checked={fuzzy}
            disabled={!hasFilterFields}
            hint={fuzzyHint}
            onChange={onFuzzyChange}
          />
        </div>
      </div>
    </div>
  );
}
