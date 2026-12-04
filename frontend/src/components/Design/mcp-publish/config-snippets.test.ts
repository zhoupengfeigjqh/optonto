/**
 * 固定服务配置片段单测：三个对外工具面给一段宿主地址片段，两个零工具底座只给内网端点说明。
 *
 * 为什么这么细：片段是用户**直接粘贴**给外部 AI 客户端的东西，结构、type、地址、禁止字段都是契约；
 * 2026-12-04 平台内智能体下线后，「容器内地址」那一段不再存在——这里把它作为负向断言守住。
 */
import { describe, it, expect } from 'vitest';
import { staticServiceConfig } from './config-snippets';
import { FIXED_SERVICES, type FixedServiceDef } from './catalog';

const byKey = (key: string) => FIXED_SERVICES.find(d => d.key === key)!;
const snippet = (json: string) => JSON.parse(json) as { mcpServers: Record<string, any> };

describe('staticServiceConfig：对外工具面给一段宿主地址', () => {
  const cases = [
    { key: 'ontologyQuery', clientKey: 'optonto-ontology-query', host: 'http://h:8002/mcp' },
    { key: 'commonFunction', clientKey: 'optonto-common-function', host: 'http://h:8007/mcp' },
    { key: 'business', clientKey: 'optonto-business', host: 'http://h:8004/mcp' },
  ];

  for (const c of cases) {
    it(`${c.key}：片段结构与地址正确`, () => {
      const cfg = staticServiceConfig(byKey(c.key), 'h');
      expect(snippet(cfg.json).mcpServers[c.clientKey]).toEqual({ type: 'http', url: c.host });
    });
  }

  it('片段 type 取客户端认的取值 http（不是自造的 url）', () => {
    for (const key of ['ontologyQuery', 'commonFunction', 'business']) {
      const { json } = staticServiceConfig(byKey(key), 'h');
      expect(json).toContain('"type": "http"');
      expect(json).not.toContain('"type": "url"');
    }
  });

  it('不出现平台管理字段（enabled / business_data / allowed_tools / builtin）', () => {
    for (const key of ['ontologyQuery', 'commonFunction', 'business']) {
      const { json } = staticServiceConfig(byKey(key), 'h');
      for (const forbidden of ['"enabled"', '"business_data"', '"allowed_tools"', '"builtin"']) {
        expect(json).not.toContain(forbidden);
      }
    }
  });

  it('不再产出「容器内地址」第二段，也不再提「MCP 配置」页（平台内 Agent 已下线）', () => {
    for (const key of ['ontologyQuery', 'commonFunction', 'business']) {
      const cfg = staticServiceConfig(byKey(key), 'h');
      expect(cfg).not.toHaveProperty('extra');
      expect(cfg.note || '').not.toContain('MCP 配置');
      expect(cfg.note || '').not.toContain('容器内');
    }
  });
});

describe('staticServiceConfig：零工具底座只给内网端点', () => {
  it('8006 端点清单只含 /execute-ontology-function（不含已迁移的公共函数端点）', () => {
    const cfg = staticServiceConfig(byKey('functionExecutor'), 'h');
    expect(cfg.json).toContain('/execute-ontology-function');
    expect(cfg.json).not.toContain('execute-common-function');
    expect(cfg.json).not.toContain('mcpServers');
    expect(cfg).not.toHaveProperty('extra');
  });

  it('8005 零工具（2026-10-19 方案 B）：只给执行端点，不给 MCP 连接片段', () => {
    const cfg = staticServiceConfig(byKey('dataEngine'), 'h');
    expect(cfg.json).toContain('/call-behavior');
    expect(cfg.json).not.toContain('mcpServers');
    expect(cfg.json).not.toContain('8005/mcp');
    expect(cfg).not.toHaveProperty('extra');
  });

  it('声明不完整（transport=none）→ 绝不编造可粘贴片段', () => {
    const broken: FixedServiceDef = { ...byKey('business'), transport: 'none' };
    const cfg = staticServiceConfig(broken, 'h');
    expect(cfg.json).not.toContain('mcpServers');
    expect(cfg).not.toHaveProperty('extra');
  });
});
