import { useEffect, useState } from 'react';
import { getOntologyData, getConcepts, type OntologyData, type Concept } from '@/api/client';
import { errorMessage } from '@/lib/values';
import { message } from 'antd';

/** 图谱共享本体原始数据和可继承属性。仅当前可见视图接收最新一轮加载结果。 */
export function useOntologySnapshot(ontologyId: string, active: boolean) {
  const [snapshot, setSnapshot] = useState<{ data: OntologyData; concepts: Concept[]; revision: number }>();
  const [loading, setLoading] = useState(true);
  const [refresh, setRefresh] = useState(0);

  useEffect(() => {
    if (!active) return;
    let cancelled = false;
    setLoading(true);
    Promise.all([getOntologyData(ontologyId), getConcepts(ontologyId)])
      .then(([data, concepts]) => {
        if (cancelled) return;
        // 同一份定义保留累加图。定义已变化时一并重置旧的查询、节点和去重状态。
        setSnapshot(prev => {
          if (prev && JSON.stringify([prev.data, prev.concepts]) === JSON.stringify([data, concepts])) return prev;
          return { data, concepts, revision: (prev?.revision ?? 0) + 1 };
        });
      })
      .catch(e => { if (!cancelled) message.error('本体加载失败，视图未更新：' + errorMessage(e)); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [active, ontologyId, refresh]);

  return { snapshot, loading, reload: () => setRefresh(n => n + 1) };
}
