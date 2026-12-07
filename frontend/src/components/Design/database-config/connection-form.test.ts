/**
 * 连接表单纯逻辑单测（章程 III：正常 / 异常 / 边界）。
 *
 * 口径来自 `contracts/rest-api.md`：端口 1–65535、名称去空格后 1–64 且禁 `/` `\` 与控制字符、
 * 编辑态密码留空 = 保留原值、仅改名不触发连通验证。
 */
import { describe, it, expect } from 'vitest';
import type { DatabaseConnection } from '@/api/database-connections';
import {
  EMPTY_FORM,
  buildPayload,
  buildTestPayload,
  canSubmit,
  disabledReason,
  errorText,
  formFromConnection,
  isEndpointChanged,
  needsRetest,
  normalizeName,
  parsePort,
  testStrategy,
  validateForm,
} from './connection-form';

const saved: DatabaseConnection = {
  name: '生产库', db_type: 'mysql', host: '10.0.0.12', port: 3306,
  username: 'readonly', database: 'onto_material', created_at: '', updated_at: '',
};

const filled = { ...EMPTY_FORM, name: '生产库', host: '10.0.0.12', username: 'root', password: 'p@ss', database: 'mes' };

describe('parsePort', () => {
  it('接受 1–65535 的整数（含首尾空格）', () => {
    expect(parsePort('3306')).toBe(3306);
    expect(parsePort(' 1 ')).toBe(1);
    expect(parsePort('65535')).toBe(65535);
  });

  it('拒绝空值、非整数与越界', () => {
    for (const bad of ['', '  ', 'abc', '33.06', '0', '65536', '-1', '3e2']) {
      expect(parsePort(bad)).toBeNull();
    }
  });
});

describe('normalizeName', () => {
  it('去首尾空格（后端同名判定也按 strip 后比较）', () => {
    expect(normalizeName('  生产库  ')).toBe('生产库');
  });
});

describe('formFromConnection', () => {
  it('回填已保存参数，密码留空（绝不回显）', () => {
    expect(formFromConnection(saved)).toEqual({
      name: '生产库', host: '10.0.0.12', port: '3306', username: 'readonly', password: '', database: 'onto_material',
      allowCustomSql: false,
    });
  });
});

describe('validateForm', () => {
  it('完整表单无问题', () => {
    expect(validateForm(filled, 'create')).toEqual([]);
  });

  it('新建态缺密码 → 提示；编辑态缺密码不提示（留空 = 保留原值）', () => {
    const noPassword = { ...filled, password: '' };
    expect(validateForm(noPassword, 'create')).toEqual(['请填写数据库密码']);
    expect(validateForm(noPassword, 'edit')).toEqual([]);
  });

  it('逐项必填与端口边界', () => {
    const cases: Array<[Partial<typeof filled>, string]> = [
      [{ name: '   ' }, '请填写连接名称'],
      [{ name: 'x'.repeat(65) }, '连接名称不能超过 64 个字符'],
      [{ name: 'bad/slash' }, '连接名称不能包含 / \\ 或控制字符'],
      [{ name: 'bad\\slash' }, '连接名称不能包含 / \\ 或控制字符'],
      [{ name: 'a\nb' }, '连接名称不能包含 / \\ 或控制字符'],
      [{ name: 'x'.repeat(64) }, ''],
      [{ host: ' ' }, '请填写数据库地址'],
      [{ port: '' }, '端口必须是 1–65535 的整数'],
      [{ port: '70000' }, '端口必须是 1–65535 的整数'],
      [{ username: '' }, '请填写数据库用户名'],
    ];
    for (const [over, expected] of cases) {
      const problems = validateForm({ ...filled, ...over }, 'create');
      if (expected) expect(problems).toContain(expected);
      else expect(problems).toEqual([]);
    }
  });

  it('多问题时按界面顺序给出第一条', () => {
    expect(validateForm({ ...EMPTY_FORM, port: 'abc' }, 'create')[0]).toBe('请填写连接名称');
  });
});

describe('canSubmit / disabledReason', () => {
  it('必填齐全且已选库才可保存', () => {
    expect(canSubmit(filled, 'create')).toBe(true);
    expect(canSubmit({ ...filled, database: '' }, 'create')).toBe(false);
    expect(canSubmit({ ...filled, port: '0' }, 'create')).toBe(false);
  });

  it('禁用原因优先报必填问题，其次报"未选库"；可点时为空串', () => {
    expect(disabledReason({ ...EMPTY_FORM }, 'create')).toBe('请填写连接名称');
    expect(disabledReason({ ...filled, database: '' }, 'create')).toBe('请先点「测试」并选择数据库');
    expect(disabledReason(filled, 'create')).toBe('');
  });
});

describe('buildPayload / buildTestPayload', () => {
  it('端口转数字、名称/地址/用户名去空格、密码原样', () => {
    expect(buildPayload({ ...filled, name: ' 生产库 ', host: ' 10.0.0.12 ', username: ' root ', password: ' a b ' }))
      .toEqual({
        db_type: 'mysql', name: '生产库', host: '10.0.0.12', port: 3306,
        username: 'root', password: ' a b ', database: 'mes', allow_custom_sql: false,
      });
  });

  it('测试体不含库名；非法端口回落 0（由校验拦住，不静默编造端口）', () => {
    expect(buildTestPayload({ ...filled, port: 'x' })).toEqual({
      db_type: 'mysql', host: '10.0.0.12', port: 0, username: 'root', password: 'p@ss',
    });
    expect(buildTestPayload(filled)).not.toHaveProperty('database');
  });
});

describe('testStrategy（测试用哪套凭据）', () => {
  it('新建态用表单参数', () => {
    expect(testStrategy(filled, null)).toBe('form');
  });

  it('编辑态填了密码 → 用表单参数（新密码才是要验证的）', () => {
    expect(testStrategy({ ...formFromConnection(saved), password: 'new' }, saved)).toBe('form');
  });

  it('编辑态只改库/只改名 → 用已保存凭据', () => {
    expect(testStrategy({ ...formFromConnection(saved), database: 'mes' }, saved)).toBe('saved');
    expect(testStrategy({ ...formFromConnection(saved), name: '新名' }, saved)).toBe('saved');
  });

  it('编辑态改了地址/端口/用户名但没填密码 → 要求先填密码', () => {
    expect(testStrategy({ ...formFromConnection(saved), host: '10.0.0.99' }, saved)).toBe('need-password');
    expect(testStrategy({ ...formFromConnection(saved), port: '3307' }, saved)).toBe('need-password');
    expect(testStrategy({ ...formFromConnection(saved), username: 'root' }, saved)).toBe('need-password');
  });
});

describe('isEndpointChanged / needsRetest', () => {
  it('连接参数未变（含编辑态密码留空）→ 未变更', () => {
    const form = formFromConnection(saved);
    expect(isEndpointChanged(saved, form)).toBe(false);
    expect(needsRetest(saved, form)).toBe(false);
  });

  it('仅改名 → 不需要重新测试（FR-018，目标库下线也允许改名）', () => {
    const form = { ...formFromConnection(saved), name: '另一个名字' };
    expect(isEndpointChanged(saved, form)).toBe(false);
    expect(needsRetest(saved, form)).toBe(false);
  });

  it('改端口/密码/库 → 需要重新测试', () => {
    for (const over of [{ port: '3307' }, { password: 'x' }, { database: 'mes' }, { host: 'h2' }]) {
      const form = { ...formFromConnection(saved), ...over };
      expect(isEndpointChanged(saved, form)).toBe(true);
      expect(needsRetest(saved, form)).toBe(true);
    }
  });

  it('编辑态清空库（改了参数后已失效）→ 需要重新选库', () => {
    const form = { ...formFromConnection(saved), port: '3307', database: '' };
    expect(needsRetest(saved, form)).toBe(true);
  });
});

describe('errorText', () => {
  it('Error / 字符串 / 兜底', () => {
    expect(errorText(new Error('数据库认证失败'))).toBe('数据库认证失败');
    expect(errorText('端口必须是 1–65535 的整数')).toBe('端口必须是 1–65535 的整数');
    expect(errorText(undefined)).toBe('操作失败，请稍后重试');
    expect(errorText(new Error(''))).toBe('操作失败，请稍后重试');
  });
});
