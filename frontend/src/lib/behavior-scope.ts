type ScopeEntry = { action_name: string; scope?: string | string[] };

export function restrictedBehaviors(entries: ScopeEntry[] = []): Set<string> {
  const restricted = new Set<string>();
  for (const { action_name, scope = ['everyone'] } of entries) {
    if (scope !== 'everyone' && !(Array.isArray(scope) && scope.length === 1 && scope[0] === 'everyone')) {
      restricted.add(action_name);
    }
  }
  return restricted;
}
