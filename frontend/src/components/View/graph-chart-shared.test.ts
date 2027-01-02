/**
 * 力导向图共享配置单测（章程 III：抽出即测、进覆盖率门禁）。
 * 关注点：两图共用同一套 force / tooltip / 防重叠配置，确保观感一致。
 */
import { describe, it, expect } from 'vitest';
import {
  FORCE_LAYOUT,
  NODE_LABEL_STYLE,
  GRAPH_EMPHASIS,
  GRAPH_SERIES_BASE,
  DARK_TOOLTIP_SHELL,
  escapeHtml,
} from './graph-chart-shared';

describe('graph-chart-shared — 共享配置', () => {
  it('属性传递：series 基础配置统一为力导向图并开启 roam/draggable', () => {
    expect(GRAPH_SERIES_BASE.type).toBe('graph');
    expect(GRAPH_SERIES_BASE.layout).toBe('force');
    expect(GRAPH_SERIES_BASE.roam).toBe(true);
    expect(GRAPH_SERIES_BASE.draggable).toBe(true);
  });

  it('边界：不设 labelLayout —— 否则边标签会被隐藏、平移缩放后脱离边', () => {
    expect(GRAPH_SERIES_BASE).not.toHaveProperty('labelLayout');
  });

  it('属性传递：高亮时聚焦一阶邻居', () => {
    expect(GRAPH_EMPHASIS.focus).toBe('adjacency');
    expect(GRAPH_SERIES_BASE.emphasis).toBe(GRAPH_EMPHASIS);
  });

  it('属性传递：force 参数与 force 引用一致', () => {
    expect(GRAPH_SERIES_BASE.force).toBe(FORCE_LAYOUT);
    expect(FORCE_LAYOUT.repulsion).toBeGreaterThan(0);
    expect(FORCE_LAYOUT.edgeLength).toHaveLength(2);
  });

  it('属性传递：节点标签样式与深色 tooltip 外壳就位', () => {
    expect(NODE_LABEL_STYLE.color).toBeTruthy();
    expect(NODE_LABEL_STYLE.fontSize).toBeGreaterThan(0);
    expect(DARK_TOOLTIP_SHELL.textStyle.color).toBeTruthy();
  });

  it('边界：边箭头符号为 none→arrow', () => {
    expect(GRAPH_SERIES_BASE.edgeSymbol).toEqual(['none', 'arrow']);
  });

  it('escapeHtml 转义 tooltip 中拼接的 HTML 特殊字符并处理空值', () => {
    expect(escapeHtml('<img src=x onerror="a&b">')).toBe('&lt;img src=x onerror=&quot;a&amp;b&quot;&gt;');
    expect(escapeHtml(undefined)).toBe('');
    expect(escapeHtml(null)).toBe('');
    expect(escapeHtml(1)).toBe('1');
  });
});
