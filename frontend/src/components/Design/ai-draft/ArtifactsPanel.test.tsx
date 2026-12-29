import TermsPanel from './TermsPanel';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import ArtifactsPanel from './ArtifactsPanel';
import type { Snapshot } from './types';

const fetchFileText = vi.hoisted(() => vi.fn());
vi.mock('./api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./api')>();
  return { ...actual, fetchFileText };
});

function makeSnapshot(partial: Partial<Snapshot> = {}): Snapshot {
  return {
    run_id: 'run-1',
    status: 'succeeded',
    delivery_status: 'pending_review',
    downloadable: true,
    conclusion: '待确认',
    stats: {
      cq_count: 2,
      atomic_cq_count: 3,
      class_count: 4,
      object_property_count: 2,
      datatype_property_count: 1,
      axiom_count: 5,
      test_count: 2,
      checks_passed: 5,
      checks_total: 6,
    },
    artifact_status: {
      allowed: ['draft.owl', 'draft.ttl', 'report.md'],
      present: ['draft.owl', 'draft.ttl', 'report.md'],
      files: [
        {
          name: 'draft.owl',
          size: 2048,
          kind: 'owl',
          url: '/api/ontologies/demo/ai-draft/runs/run-1/files/draft.owl',
          downloadable: true,
        },
        {
          name: 'draft.ttl',
          size: 512,
          kind: 'ttl',
          url: '/api/ontologies/demo/ai-draft/runs/run-1/files/draft.ttl',
          downloadable: true,
        },
        {
          name: 'report.md',
          size: 1024,
          kind: 'md',
          url: '/api/ontologies/demo/ai-draft/runs/run-1/files/report.md',
          downloadable: true,
        },
      ],
    },
    questions: [
      {
        id: 'CQ1',
        text: '订单可以产生哪些排产任务？',
        terms: {
          classes: [{ local_name: 'Order', label: '订单', aliases: ['订单单'], sources: ['CQ1'] }],
          object_properties: [
            { local_name: 'drivesScheduling', label: '驱动排产', domain: 'Order', range: 'SchedTask' },
          ],
          data_properties: [{ local_name: 'priority', label: '优先级', domain: 'Order', range: 'string' }],
        },
        atoms: [{ id: 'CQ1.1', text: '一个订单可以产生哪些排产任务？', claRO: 'ro-1' }],
        axioms_written: [
          { axiom_id: 'ax-1', text: 'Order ⊑ ∃drivesScheduling.SchedTask', origin_label: '用户确认' },
        ],
      },
    ],
    ...partial,
  };
}

describe('文档下载', () => {
  beforeEach(() => {
    fetchFileText.mockReset().mockResolvedValue('文档内容');
  });
  it('只提供本体文件，切换格式后链接与预览一致', async () => {
    const user = userEvent.setup();
    render(<ArtifactsPanel ontologyId="demo" snapshot={makeSnapshot()} />);
    expect(await screen.findByText('文档内容')).toBeVisible();
    expect(screen.getByText('2 KB')).toBeVisible();
    expect(screen.getByRole('link', { name: /下载当前文件/ })).toHaveAttribute('download', 'draft.owl');
    expect(screen.getByRole('link', { name: /全部下载/ })).toHaveAttribute(
      'href',
      '/api/ontologies/demo/ai-draft/runs/run-1/download',
    );
    expect(screen.queryByText(/report.md/)).toBeNull();
    await user.click(screen.getByRole('tab', { name: /Turtle/ }));
    expect(fetchFileText).toHaveBeenLastCalledWith('demo', 'run-1', 'draft.ttl');
    expect(screen.getByRole('link', { name: /下载当前文件/ })).toHaveAttribute('download', 'draft.ttl');
  });
  it('阻止未生效修改和诊断任务下载', () => {
    const { rerender } = render(
      <ArtifactsPanel ontologyId="demo" snapshot={makeSnapshot()} downloadsDisabled />,
    );
    expect(screen.queryAllByRole('link')).toHaveLength(0);
    rerender(<ArtifactsPanel ontologyId="demo" snapshot={makeSnapshot({ downloadable: false })} />);
    expect(screen.queryAllByRole('link')).toHaveLength(0);
    expect(fetchFileText).not.toHaveBeenCalled();
  });
  it('仅有一份文档时不显示 ZIP', async () => {
    const s = makeSnapshot();
    s.artifact_status!.files = s.artifact_status!.files!.slice(0, 1);
    render(<ArtifactsPanel ontologyId="demo" snapshot={s} />);
    expect(await screen.findByText('文档内容')).toBeVisible();
    expect(screen.queryByText(/ZIP/)).toBeNull();
  });
  it('预览失败可以重试', async () => {
    fetchFileText.mockRejectedValueOnce(new Error('读取失败'));
    render(<ArtifactsPanel ontologyId="demo" snapshot={makeSnapshot()} />);
    await userEvent.click(await screen.findByText('重试'));
    expect(await screen.findByText('文档内容')).toBeVisible();
  });
  it('术语表独立展示来源', () => {
    render(<TermsPanel snapshot={makeSnapshot()} />);
    expect(screen.getAllByText('Order')[0]).toBeVisible();
    expect(screen.getByText('订单单')).toBeVisible();
  });
});
