/**
 * 自定义 SQL 编辑器纯逻辑单测（章程 III：核心逻辑必须可穷举）。
 *
 * 关注点：参数行解析（错误必须指到行）、示例值 JSON、输出列回填、保存载荷组装。
 */
import { describe, it, expect } from 'vitest';
import {
  buildCustomOp,
  defaultToolName,
  formatParamsText,
  parseParamsText,
  parseSampleValues,
  sqlPayload,
} from './sql-query';

describe('parseParamsText', () => {
  it('解析 name:type[:required]，忽略空行与 # 注释', () => {
    const result = parseParamsText('# 参数\nstartDate:string:required\n\nkeyword:string\n');
    expect(result.error).toBeNull();
    expect(result.params).toEqual([
      { name: 'startDate', type: 'string', required: true },
      { name: 'keyword', type: 'string' },
    ]);
  });

  it('空文本 → 无参数、无错误', () => {
    expect(parseParamsText('')).toEqual({ params: [], requireAny: [], error: null });
  });

  it('参数名非法时报具体行号', () => {
    const result = parseParamsText('ok:string\n1bad:string');
    expect(result.params).toEqual([]);
    expect(result.error).toContain('第 2 行');
  });

  it('类型缺失/非法时报错', () => {
    expect(parseParamsText('a:').error).toContain('类型必须是');
    expect(parseParamsText('a:datetime').error).toContain('类型必须是');
  });

  it('重复参数名报错', () => {
    expect(parseParamsText('a:string\na:integer').error).toContain('重复');
  });

  it('只接受 required 标记', () => {
    expect(parseParamsText('a:string:optional').error).toContain('required');
  });

  it('# any 指令解析成「至少传一个」组，普通注释不影响', () => {
    const result = parseParamsText('# 说明\na:string\nb:string\n# any: a, b');
    expect(result.error).toBeNull();
    expect(result.requireAny).toEqual(['a', 'b']);
  });

  it('# any 支持中文冒号与逗号', () => {
    const result = parseParamsText('a:string\nb:string\n# any：a，b');
    expect(result.requireAny).toEqual(['a', 'b']);
  });

  it('# any 只能声明一组', () => {
    const result = parseParamsText('a:string\nb:string\n# any: a, b\n# any: a, b');
    expect(result.error).toContain('只能声明一组');
  });

  it('# any 至少两个参数', () => {
    const result = parseParamsText('a:string\n# any: a');
    expect(result.error).toContain('至少需要两个参数');
  });

  it('# any 含未声明参数时报错', () => {
    const result = parseParamsText('a:string\nb:string\n# any: a, ghost');
    expect(result.error).toContain('未声明的参数 ghost');
  });

  it('指令写在参数之前也能正确校验', () => {
    const result = parseParamsText('# any: a, b\na:string\nb:string');
    expect(result.error).toBeNull();
    expect(result.requireAny).toEqual(['a', 'b']);
  });
});

describe('parseSampleValues', () => {
  it('空串 → {}，无错误', () => {
    expect(parseSampleValues('   ')).toEqual({ values: {}, error: null });
  });

  it('合法 JSON 对象原样返回', () => {
    expect(parseSampleValues('{"startDate":"2026-01-01","n":2}')).toEqual({
      values: { startDate: '2026-01-01', n: 2 }, error: null,
    });
  });

  it('非对象/非法 JSON 报错', () => {
    expect(parseSampleValues('[1,2]').error).toContain('JSON 对象');
    expect(parseSampleValues('{oops}').error).toContain('不是合法 JSON');
  });
});

describe('defaultToolName', () => {
  it('没有同名时用 query_custom', () => {
    expect(defaultToolName([])).toBe('query_custom');
    expect(defaultToolName(['query_purchase_summary'])).toBe('query_custom');
  });

  it('已被占用则依次追加序号（避免第二个自定义接口撞名覆盖）', () => {
    expect(defaultToolName(['query_custom'])).toBe('query_custom_2');
    expect(defaultToolName(['query_custom', 'query_custom_2'])).toBe('query_custom_3');
  });
});

describe('buildCustomOp', () => {
  const draft = {
    toolName: 'query_custom',
    tables: ['purchase_record'],
    statement: ' SELECT 1 FROM purchase_record ',
    params: [{ name: 'p', type: 'string' as const }],
    requireAny: [],
    sampleValues: { p: 'x' },
    outputColumns: [{ name: 'x', type: 'string' }],
  };

  it('齐备时组装 mode=custom 的查询操作（语句去首尾空格）', () => {
    const { op, error } = buildCustomOp(draft);
    expect(error).toBeNull();
    expect(op).toMatchObject({
      op: 'query', mode: 'custom', tables: ['purchase_record'],
      statement: 'SELECT 1 FROM purchase_record', output_columns: [{ name: 'x', type: 'string' }],
    });
  });

  it('缺表/缺语句/缺输出列都给可读错误', () => {
    expect(buildCustomOp({ ...draft, tables: [] }).error).toContain('表');
    expect(buildCustomOp({ ...draft, statement: '   ' }).error).toContain('SQL');
    expect(buildCustomOp({ ...draft, outputColumns: [] }).error).toContain('输出列');
  });

  it('有 # any 组时载荷带 require.mode=any', () => {
    const { op } = buildCustomOp({ ...draft, requireAny: ['p', 'q'] });
    expect(op?.require).toEqual({ mode: 'any', fields: ['p', 'q'] });
  });

  it('开启模糊查询时下发 fuzzy=true，关闭时不下发', () => {
    expect(buildCustomOp({ ...draft, fuzzy: true }).op?.fuzzy).toBe(true);
    expect(buildCustomOp(draft).op?.fuzzy).toBeUndefined();
  });

  it('无 # any 组时不下发 require（保持存量载荷）', () => {
    expect(buildCustomOp(draft).op?.require).toBeUndefined();
  });

  it('接口名写进 tool_name；空名或非法名给可读错误', () => {
    expect(buildCustomOp(draft).op?.tool_name).toBe('query_custom');
    expect(buildCustomOp({ ...draft, toolName: '  ' }).error).toContain('接口名');
    expect(buildCustomOp({ ...draft, toolName: '1bad-name' }).error).toContain('不合法');
  });
});

describe('sqlPayload', () => {
  it('校验/探测共用最小载荷（语句去首尾空格）', () => {
    expect(sqlPayload({ tables: ['a'], statement: ' select 1 ', params: [] }))
      .toEqual({ tables: ['a'], statement: 'select 1', params: [] });
  });
});

describe('formatParamsText', () => {
  it('输出 name:type[:required] 与 # any 指令，可被 parseParamsText 原样解析', () => {
    const params = [
      { name: 'a', type: 'string' as const, required: true },
      { name: 'b', type: 'integer' as const },
    ];
    const text = formatParamsText(params, ['a', 'b']);
    expect(text).toBe('a:string:required\nb:integer\n# any: a, b');
    expect(parseParamsText(text)).toEqual({
      params: [
        { name: 'a', type: 'string', required: true },
        { name: 'b', type: 'integer' },
      ],
      requireAny: ['a', 'b'],
      error: null,
    });
    expect(formatParamsText([])).toBe('');
  });
});

describe('buildCustomOp — 标题', () => {
  it('标题非空时写入 title；空标题不下发（由后端缺省）', () => {
    const draft = {
      toolName: 'query_custom', tables: ['a'], statement: 'SELECT 1', params: [],
      requireAny: [], sampleValues: {}, outputColumns: [{ name: 'x', type: 'string' }],
    };
    expect(buildCustomOp({ ...draft, title: ' 汇总 ' }).op?.title).toBe('汇总');
    expect(buildCustomOp({ ...draft, title: '   ' }).op?.title).toBeUndefined();
  });
});
