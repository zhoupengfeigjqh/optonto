import { useMemo } from 'react';
import { collectTerms, type PropertyRow, type TermRow } from './model';
import { ToneTag } from './ui';
import type { Snapshot } from './types';
function TermsTable({
  title,
  rows,
  kind,
}: {
  title: string;
  rows: (TermRow | PropertyRow)[];
  kind: 'class' | 'object' | 'data';
}) {
  return (
    <div className="mb-4">
      <div className="mb-1.5 flex items-center gap-1.5 text-[11.5px] font-semibold">
        <span>{title}</span>
        <ToneTag tone="gray">{rows.length}</ToneTag>
      </div>
      {!rows.length ? (
        <p className="text-xs">（无）</p>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-slate-300 bg-slate-50 text-left text-[11px]">
                <th className="px-2 py-1.5 font-medium">标识符</th>
                <th className="px-2 py-1.5 font-medium">显示名称</th>
                <th className="px-2 py-1.5 font-medium">别名</th>
                {kind !== 'class' && <th className="px-2 py-1.5 font-medium">定义域</th>}
                {kind !== 'class' && <th className="px-2 py-1.5 font-medium">值域</th>}
                <th className="px-2 py-1.5 font-medium">来源问题</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => {
                const prop = row as PropertyRow;
                return (
                  <tr
                    key={`${row.local_name}-${prop.domain || ''}-${prop.range || ''}`}
                    className="border-b border-slate-200 hover:bg-slate-50"
                  >
                    <td className="px-2 py-1.5 font-mono text-[11.5px]">{row.local_name}</td>
                    <td className="px-2 py-1.5">{row.label}</td>
                    <td className="px-2 py-1.5">{row.aliases.join('、') || '—'}</td>
                    {kind !== 'class' && (
                      <td className="px-2 py-1.5 font-mono text-[11.5px]">{prop.domain || '—'}</td>
                    )}
                    {kind !== 'class' && (
                      <td className="px-2 py-1.5 font-mono text-[11.5px]">{prop.range || '—'}</td>
                    )}
                    <td className="px-2 py-1.5">{row.sources.join('、') || '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

export default function TermsPanel({ snapshot }: { snapshot: Snapshot }) {
  const terms = useMemo(() => collectTerms(snapshot.questions || []), [snapshot.questions]);
  return (
    <div className="text-black [&_span]:!text-black">
      <TermsTable title="类" rows={terms.classes} kind="class" />
      <TermsTable title="对象属性" rows={terms.objectProperties} kind="object" />
      <TermsTable title="数据属性" rows={terms.dataProperties} kind="data" />
      <p className="text-[11.5px]">术语表为提取结果，最终结构以本体文件为准。</p>
    </div>
  );
}
