import { useEffect, useState } from 'react';
import { errorMessage } from '@/lib/values';
import { fetchFileText, fileUrl, zipUrl } from './api';
import type { Snapshot } from './types';
import { Btn } from './ui';

export function documents(s: Snapshot) {
  if (s.legacy || s.status !== 'succeeded' || !s.downloadable) return [];
  return (s.artifact_status?.files ?? []).filter(
    (f) => f.downloadable !== false && ['draft.owl', 'draft.ttl'].includes(f.name),
  );
}

function Preview({ ontologyId, run, name }: { ontologyId: string; run: string; name: string }) {
  const [text, setText] = useState<string>();
  const [error, setError] = useState('');
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let stale = false;
    fetchFileText(ontologyId, run, name)
      .then((value) => {
        if (!stale) setText(value);
      })
      .catch((e) => {
        if (!stale) setError(errorMessage(e));
      });
    return () => {
      stale = true;
    };
  }, [ontologyId, run, name, attempt]);
  if (error)
    return (
      <div role="alert">
        读取 {name} 失败 · {error}{' '}
        <Btn
          onClick={() => {
            setError('');
            retry((n) => n + 1);
          }}
        >
          重试
        </Btn>
      </div>
    );
  if (text === undefined) return <p role="status">正在加载 {name}…</p>;
  return (
    <pre className="max-h-[55vh] overflow-auto rounded-lg border border-dark-border bg-[#0e1520] p-3 text-xs leading-relaxed text-slate-200">
      {text}
    </pre>
  );
}
export default function ArtifactsPanel({
  ontologyId,
  snapshot,
  downloadsDisabled = false,
}: {
  ontologyId: string;
  snapshot: Snapshot;
  downloadsDisabled?: boolean;
}) {
  const files = documents(snapshot);
  const [name, select] = useState('draft.owl');
  const current = files.find((f) => f.name === name) ?? files[0];
  if (!current) return <p>暂无可下载的本体文档，请查看生成报告。</p>;
  if (downloadsDisabled) return <p>请先生成新稿或撤销修改。</p>;
  return (
    <section className="space-y-4 text-sm text-text-secondary">
      <div role="tablist" aria-label="文档格式" className="flex gap-5 border-b border-dark-border">
        {files.map((f) => (
          <button
            key={f.name}
            role="tab"
            aria-selected={f === current}
            className="pb-2 aria-selected:border-b-2 aria-selected:border-blue-400 aria-selected:text-blue-400"
            onClick={() => select(f.name)}
          >
            {f.name === 'draft.owl' ? 'OWL（RDF/XML）' : 'Turtle（TTL）'}
          </button>
        ))}
      </div>
      <div className="flex items-center gap-3">
        {current.name}{' '}
        {current.size != null && <span>{Math.max(1, Math.round(current.size / 1024))} KB</span>}
        <a
          className="ml-auto text-blue-400"
          href={current.url || fileUrl(ontologyId, snapshot.run_id, current.name)}
          download={current.name}
        >
          下载当前文件 ↓
        </a>
      </div>
      <Preview
        key={ontologyId + ':' + snapshot.run_id + ':' + current.name}
        ontologyId={ontologyId}
        run={snapshot.run_id}
        name={current.name}
      />
      {files.length === 2 && (
        <a className="block text-right text-blue-400" href={zipUrl(ontologyId, snapshot.run_id)} download>
          全部下载 ZIP ↓
        </a>
      )}
    </section>
  );
}
