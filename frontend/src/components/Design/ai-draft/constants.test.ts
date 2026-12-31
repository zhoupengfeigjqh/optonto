import { existsSync, readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';
import {
  EXCLUSION_REASONS,
  EXCLUSION_REASON_LABELS,
  LOCKED_ORIGINS,
  MAX_EXCLUSIONS,
  MAX_EXCLUSION_NOTE,
} from './constants';

const contractPath = [
  resolve(process.cwd(), '../ai-draft/contract.py'),
  resolve(process.cwd(), 'ai-draft/contract.py'),
].find((candidate) => existsSync(candidate));
if (!contractPath) throw new Error('未找到 ai-draft/contract.py');
const source = readFileSync(contractPath, 'utf8');

function tuple(name: string): string[] {
  const match = source.match(new RegExp(`${name}\\s*=\\s*\\(([^)]*)\\)`));
  if (!match) throw new Error(`未在 contract.py 找到 ${name}`);
  return [...match[1].matchAll(/"([^"]+)"/g)].map((row) => row[1]);
}

describe('ai-draft 契约常量与前端镜像一致', () => {
  it('排除原因、标签与锁定来源与 contract.py 同值', () => {
    const reasons = tuple('EXCLUSION_REASONS');
    expect(EXCLUSION_REASONS.map((item) => item.key)).toEqual(reasons);
    for (const key of reasons) {
      const label = source.match(new RegExp(`"${key}": "([^"]+)"`));
      expect(label).not.toBeNull();
      expect(EXCLUSION_REASON_LABELS[key]).toBe(label?.[1]);
    }
    expect(LOCKED_ORIGINS).toEqual(tuple('LOCKED_ORIGINS'));
  });

  it('限额与 contract.py 同值', () => {
    expect(source).toContain(`MAX_EXCLUSIONS = ${MAX_EXCLUSIONS}`);
    expect(source).toContain(`MAX_EXCLUSION_NOTE = ${MAX_EXCLUSION_NOTE}`);
  });
});
