/**
 * OntologyDraftRefTags 单测（章程 III：抽出的展示组件必须同时补测并纳入覆盖率门禁）。
 *
 * 断言「草稿名称与快照时间可见」以及「原草稿已不存在」三态判定。
 */
import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { DraftRefSnapshot } from '@/api/ontology-refs';
import OntologyDraftRefTags from './OntologyDraftRefTags';

const snapshot = (over: Partial<DraftRefSnapshot> = {}): DraftRefSnapshot => ({
  snapshot_at: '2026-12-29T06:05:00.000Z',
  max_tokens: 8000,
  token_estimate: 512,
  run_id: 'run-1',
  name: '入库草稿',
  display_name: '入库流程草稿',
  created_at: '2026-12-01T02:03:00.000Z',
  counts: { concepts: 2, attributes: 5, relations: 1, constraints: 1, cqs: 3 },
  prompt_text: '=== 本体草稿参考（参考建议，非硬约束）===',
  ...over,
});

describe('OntologyDraftRefTags', () => {
  it('renders the draft display name and snapshot time', () => {
    render(<OntologyDraftRefTags snapshot={snapshot()} />);
    expect(screen.getByLabelText('已引用的本体草稿')).toBeInTheDocument();
    expect(screen.getByText('草稿：入库流程草稿')).toBeInTheDocument();
    expect(screen.getByText(/快照 \d{4}-\d{2}-\d{2} \d{2}:\d{2}/)).toBeInTheDocument();
    expect(screen.queryByText(/原草稿已不存在/)).not.toBeInTheDocument();
  });

  it('falls back to name and then default label', () => {
    const { rerender } = render(
      <OntologyDraftRefTags snapshot={snapshot({ display_name: '', name: '显式名' })} />,
    );
    expect(screen.getByText('草稿：显式名')).toBeInTheDocument();
    rerender(<OntologyDraftRefTags snapshot={snapshot({ display_name: '', name: '' })} />);
    expect(screen.getByText('草稿：AI 初稿草稿')).toBeInTheDocument();
  });

  it('does not mark missing when candidate run ids are unknown', () => {
    render(<OntologyDraftRefTags snapshot={snapshot()} />);
    expect(screen.queryByText(/原草稿已不存在/)).not.toBeInTheDocument();
  });

  it('marks missing when the draft run is gone', () => {
    render(<OntologyDraftRefTags snapshot={snapshot()} candidateRunIds={new Set(['run-9'])} />);
    expect(screen.getByText(/草稿：入库流程草稿（原草稿已不存在）/)).toBeInTheDocument();
  });

  it('does not mark missing when the draft run still exists', () => {
    render(<OntologyDraftRefTags snapshot={snapshot()} candidateRunIds={new Set(['run-1'])} />);
    expect(screen.queryByText(/原草稿已不存在/)).not.toBeInTheDocument();
  });
});
