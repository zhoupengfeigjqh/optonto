import { isRecord } from '@/lib/values';

export function parseFieldMap(text: string): Record<string, unknown> {
  const value: unknown = JSON.parse(text);
  if (!isRecord(value)) throw new Error('字段定义必须是 JSON 对象');
  return value;
}

export function schemaFields(fields: Record<string, unknown>) {
  return Object.entries(fields).map(([name, value]) => ({
    name,
    ...schemaField(typeof value === 'string' ? { type: value } : value),
  }));
}

export function schemaField(value: unknown) {
  const field = isRecord(value) ? value : {};
  const example = field.example;
  return {
    type: typeof field.type === 'string' && field.type ? field.type : 'string',
    title: typeof field.title === 'string' ? field.title : '',
    description: typeof field.description === 'string' ? field.description : '',
    required: field.required !== false,
    example: example == null ? '' : typeof example === 'object' ? JSON.stringify(example) : String(example),
  };
}
