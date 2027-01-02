type ScopeEntry = { action_name: string; scope?: string | string[] | null };

/**
 * 无用户身份的行为入口只接受 everyone（与 mcp-shared/tool_contract.restricted_behaviors 同口径）。
 * 防御存量/异常记录：非对象或缺少合法 action_name 的条目直接忽略；空数组等非 everyone 配置视为受限。
 */
export function restrictedBehaviors(entries: ScopeEntry[] = []): Set<string> {
  const restricted = new Set<string>();
  for (const entry of entries || []) {
    if (!entry || typeof entry.action_name !== 'string' || !entry.action_name) continue;
    const scope = entry.scope === undefined ? ['everyone'] : entry.scope;
    const isEveryone = scope === 'everyone' || (Array.isArray(scope) && scope.length === 1 && scope[0] === 'everyone');
    if (!isEveryone) restricted.add(entry.action_name);
  }
  return restricted;
}
