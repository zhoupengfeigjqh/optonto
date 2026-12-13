'use client';

import { useEffect, useState } from 'react';
import { Button, Input, Select, Modal, message, Space, Tag, Tooltip } from 'antd';
import { PlusOutlined, DeleteOutlined, EditOutlined, CheckOutlined, CloseOutlined, CodeOutlined } from '@ant-design/icons';
import { getBehaviors, createBehavior, updateBehavior, deleteBehavior, getConcepts, effectiveAttributes, Behavior, Concept } from '@/api/client';
import ResizableTable from '@/components/ResizableTable';
import JsonEditor from '@/components/JsonEditor';
import { useTablePagination } from '@/lib/table-pagination';
import { validateBehaviorResponse } from './behavior-response';

interface Props { ontologyId: string; activeTab?: string; }

export default function BehaviorTable({ ontologyId, activeTab }: Props) {
  const [behaviors, setBehaviors] = useState<Behavior[]>([]);
  const [concepts, setConcepts] = useState<Concept[]>([]);
  const [loading, setLoading] = useState(false);
  const [editingKey, setEditingKey] = useState('');
  const [editData, setEditData] = useState<Record<string, any>>({});
  const [paramsEditorOpen, setParamsEditorOpen] = useState(false);
  const [responseEditorOpen, setResponseEditorOpen] = useState(false);
  const { pagination, goToRow } = useTablePagination();

  const load = async () => {
    setLoading(true);
    try {
      const [behList, conList] = await Promise.all([getBehaviors(ontologyId), getConcepts(ontologyId)]);
      setBehaviors(behList); setConcepts(conList);
    } catch (e: any) { message.error('加载失败: ' + e.message); } finally { setLoading(false); }
  };

  useEffect(() => { if (activeTab === 'behaviors') load(); }, [ontologyId, activeTab]);

  const isEditing = (record: Behavior) => record.name === editingKey;
  const isNewRow = (record: Behavior) => editingKey === '__new__' && record.name === '__new__';
  const conceptOptions = concepts.map(c => ({ label: c.title || c.name, value: c.name }));

  /**
   * 取某概念 status 属性的枚举值（生命周期状态全集）。
   * 行为的状态跃迁只能取该枚举内的值；概念无 status 属性时无可选项（下拉禁用）。
   */
  const statusOptionsOf = (conceptName: string) => {
    // spec 005：status 可能继承自父概念（并可能被收窄），必须取有效属性的枚举
    const attr = effectiveAttributes(concepts.find(x => x.name === conceptName))
      .find(a => a.name === 'status');
    const enums = (attr?.constraint?.enum || []) as (string | number)[];
    return enums.map(e => ({ label: String(e), value: String(e) }));
  };

  const handleAdd = () => {
    setEditData({ name: '', title: '', description: '', op_type: '', params: '{}', response: '{}', related_concept: '', from_status: '', to_status: '' });
    setEditingKey('__new__');
    goToRow(behaviors.length);
  };

  const handleEdit = (b: Behavior) => {
    // Normalize old-format params ({key: "type"}) to new format ({key: {type, required}})
    const rawParams = b.params || {};
    // 行为参数的中文名与函数参数同口径：一律落在 title；description 只保留补充说明。
    // 归一化不得丢键（"进入编辑态再保存"会以归一化结果回写）。
    const normParams: Record<string, Record<string, unknown>> = {};
    for (const [k, v] of Object.entries(rawParams)) {
      if (typeof v === 'string') { normParams[k] = { type: v, title: '', required: true, example: '' }; continue; }
      if (typeof v === 'object' && v !== null) {
        const src = v as Record<string, unknown>;
        const spec: Record<string, unknown> = {
          type: src.type || 'string', title: src.title || '', required: src.required !== false, example: src.example || '',
        };
        if (src.description) spec.description = src.description;
        normParams[k] = spec;
        continue;
      }
      normParams[k] = { type: String(v), title: '', required: true, example: '' };
    }
    setEditData({ name: b.name, title: b.title || '', description: b.description, op_type: b.op_type || '', params: JSON.stringify(normParams, null, 2) || '{}', response: JSON.stringify(b.response || {}, null, 2) || '{}', related_concept: b.related_concept || '', from_status: b.from_status || '', to_status: b.to_status || '' });
    setEditingKey(b.name);
  };

  const handleCancel = () => { setEditingKey(''); setEditData({}); };
  const openParamsEditor = () => setParamsEditorOpen(true);
  const openResponseEditor = () => setResponseEditorOpen(true);

  const handleSave = async (record: Behavior) => {
    if (!editData.name?.trim()) { message.warning('请输入行为名称'); return; }
    let parsedParams: Record<string, unknown> = {};
    let parsedResponse: Record<string, unknown> = {};
    try { parsedParams = JSON.parse(editData.params || '{}'); }
    catch { message.warning('接口参数 JSON 格式错误'); return; }
    try { parsedResponse = JSON.parse(editData.response || '{}'); }
    catch { message.warning('返回结构 JSON 格式错误'); return; }
    // 返回结构契约：result / affected_rows 按操作语义二选一（与后端同口径）
    const responseError = validateBehaviorResponse({
      name: editData.name.trim(), op_type: editData.op_type || '', response: parsedResponse,
    });
    if (responseError) { message.warning(responseError); return; }

    try {
      const data: Behavior = {
        name: editData.name.trim(), title: editData.title?.trim() || '', description: editData.description?.trim() || '',
        op_type: editData.op_type || '', params: parsedParams, response: parsedResponse,
        related_concept: editData.related_concept || '', from_status: editData.from_status || '', to_status: editData.to_status || '',
      };
      const isNew = editingKey === '__new__';
      if (isNew) {
        if (behaviors.some(b => b.name === data.name)) { message.warning('行为名称已存在'); return; }
        await createBehavior(ontologyId, data); message.success('行为已添加');
      } else {
        await updateBehavior(ontologyId, record.name, data); message.success('行为已更新');
      }
      setEditingKey(''); setEditData({}); await load();
    } catch (e: any) { message.error(e.message); }
  };

  const handleDelete = (name: string) => {
    Modal.confirm({
      title: <span style={{color:'#fff'}}>确认删除</span>, content: <span style={{color:'#ef4444'}}>删除行为「<strong>{name}</strong>」后不可恢复，确定要删除吗？</span>,
      okText: '确认删除', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => { try { await deleteBehavior(ontologyId, name); message.success('行为已删除'); await load(); } catch (e: any) { message.error(e.message); } },
    });
  };

  const renderCell = (val: any, record: Behavior, dataIndex: string, render?: (v: any) => any) => {
    const editing = isEditing(record) || isNewRow(record);
    if (!editing) return render ? render(val) : (val || '-');

    const setF = (field: string) => (eOrVal: any) => {
      const v = eOrVal?.target?.value !== undefined ? eOrVal.target.value : eOrVal;
      setEditData((p: any) => ({ ...p, [field]: v }));
    };

    if (dataIndex === 'name') return <Input size="small" value={editData.name || ''} onChange={setF('name')} className="bg-dark-bg border-dark-border text-text-primary" />;
    if (dataIndex === 'title') return <Input size="small" value={editData.title || ''} onChange={setF('title')} className="bg-dark-bg border-dark-border text-text-primary" />;
    if (dataIndex === 'description') return <Input size="small" value={editData.description || ''} onChange={setF('description')} className="bg-dark-bg border-dark-border text-text-primary" />;
    if (dataIndex === 'params') return <Button size="small" icon={<CodeOutlined />} onClick={openParamsEditor}>编辑</Button>;
    if (dataIndex === 'response') return <Button size="small" icon={<CodeOutlined />} onClick={openResponseEditor}>编辑</Button>;
    if (dataIndex === 'related_concept') {
      // 行为关联概念唯一（标量）：切换概念时清空状态跃迁（旧状态枚举已失效）
      return <Select size="small" allowClear placeholder="选" value={editData.related_concept || undefined}
        onChange={v => setEditData((p: any) => ({ ...p, related_concept: v || '', from_status: '', to_status: '' }))}
        options={conceptOptions} style={{width:'100%'}} popupClassName="!bg-dark-card" />;
    }
    if (dataIndex === 'status_transition') {
      const opts = statusOptionsOf(editData.related_concept);
      // 仅 command 行为有状态语义；概念无 status 属性时无可选值
      const disabled = editData.op_type !== 'command' || !editData.related_concept || opts.length === 0;
      return (
        <Space.Compact block>
          <Select size="small" allowClear placeholder="源状态" value={editData.from_status || undefined}
            onChange={v => setEditData((p: any) => ({ ...p, from_status: v || '' }))}
            options={opts} disabled={disabled} style={{width:'50%'}} popupClassName="!bg-dark-card" />
          <Select size="small" allowClear placeholder="目标状态" value={editData.to_status || undefined}
            onChange={v => setEditData((p: any) => ({ ...p, to_status: v || '' }))}
            options={opts} disabled={disabled} style={{width:'50%'}} popupClassName="!bg-dark-card" />
        </Space.Compact>
      );
    }
    return render ? render(val) : (val || '-');
  };

  const dataSource = behaviors.map(b => ({ ...b, _key: b.name }));
  if (editingKey === '__new__') dataSource.push({ name: '__new__', title: '', description: '', params: {}, response: {}, related_concept: '', from_status: '', to_status: '' } as any);

  const columns = [
    { title: '英文名称', dataIndex: 'name', key: 'name', width: 80, render: (v: any, r: Behavior) => renderCell(v, r, 'name') },
    { title: '中文名称', dataIndex: 'title', key: 'title', width: 80, render: (v: any, r: Behavior) => renderCell(v, r, 'title', (v2: string) => v2 || '-') },
    { title: '操作类型', dataIndex: 'op_type', key: 'op_type', width: 70, render: (v: any, r: Behavior) => {
      if (isEditing(r) || isNewRow(r)) return <Select size="small" value={editData.op_type || ''} onChange={v => setEditData((p: any) => ({...p, op_type: v}))} options={[{label:'command（命令）',value:'command'},{label:'query（查询）',value:'query'}]} style={{width:'100%'}} popupClassName="!bg-dark-card" />;
      return v ? <Tag color={v === 'command' ? 'orange' : 'cyan'}>{v}</Tag> : '-';
    }},
    { title: '描述', dataIndex: 'description', key: 'description', width: 200, ellipsis: true, render: (v: any, r: Behavior) => renderCell(v, r, 'description') },
    { title: '关联概念', dataIndex: 'related_concept', key: 'related_concept', width: 140, ellipsis: true, render: (v: any, r: Behavior) => renderCell(v, r, 'related_concept', (v2: string) => concepts.find(c => c.name === v2)?.title || v2 || '-') },
    { title: '状态跃迁', key: 'status_transition', width: 190, ellipsis: true, render: (_: any, r: Behavior) => renderCell(null, r, 'status_transition', () => {
      if (r.op_type !== 'command') return <span className="text-text-muted">-</span>;
      if (!r.from_status && !r.to_status) return <span className="text-text-muted">未声明</span>;
      return <span className="text-accent-blue">{r.from_status || '∅'} → {r.to_status || '∅'}</span>;
    }) },
    { title: '输入参数', key: 'params', width: 200, ellipsis: true, render: (_: any, r: Behavior) => {
      if (isEditing(r) || isNewRow(r)) return <Button size="small" icon={<CodeOutlined />} onClick={openParamsEditor}>编辑</Button>;
      const raw = r.params || {};
      const items: { name: string; type: string; required: boolean; title: string; description: string; example: string }[] = [];
      for (const [k, v] of Object.entries(raw)) {
        if (typeof v === 'string') items.push({ name: k, type: v, required: true, title: '', description: '', example: '' });
        else if (typeof v === 'object' && v !== null) items.push({ name: k, type: (v as any).type || 'string', required: (v as any).required !== false, title: (v as any).title || '', description: (v as any).description || '', example: (v as any).example || '' });
        else items.push({ name: k, type: String(v), required: true, title: '', description: '', example: '' });
      }
      return items.length > 0 ? items.map((p, i) => {
        const tip = [];
        if (p.title) tip.push(`中文名: ${p.title}`);
        if (p.description) tip.push(`说明: ${p.description}`);
        if (p.example) tip.push(`示例: ${p.example}`);
        const tag = (
          <Tag key={i} color={p.required ? 'blue' : 'default'} className="mb-0.5">{p.name}<span className="text-text-muted ml-1 text-xs">{p.type}</span></Tag>
        );
        return tip.length > 0 ? <Tooltip key={i} title={<div>{tip.map((t, j) => <div key={j}>{t}</div>)}</div>}>{tag}</Tooltip> : tag;
      }) : '-';
    } },
    { title: '返回结构', key: 'response', width: 200, ellipsis: true, render: (_: any, r: Behavior) => {
      if (isEditing(r) || isNewRow(r)) return <Button size="small" icon={<CodeOutlined />} onClick={openResponseEditor}>编辑</Button>;
      const raw = r.response || {};
      const items: { name: string; type: string; required: boolean; title: string; description: string; example: string }[] = [];
      for (const [k, v] of Object.entries(raw)) {
        if (typeof v === 'string') items.push({ name: k, type: v, required: true, title: '', description: '', example: '' });
        else if (typeof v === 'object' && v !== null) items.push({ name: k, type: (v as any).type || 'string', required: (v as any).required !== false, title: (v as any).title || '', description: (v as any).description || '', example: (v as any).example || '' });
        else items.push({ name: k, type: String(v), required: true, title: '', description: '', example: '' });
      }
      return items.length > 0 ? items.map((p, i) => {
        const tip = [];
        if (p.title) tip.push(`中文名: ${p.title}`);
        if (p.description) tip.push(`说明: ${p.description}`);
        if (p.example) tip.push(`示例: ${p.example}`);
        const tag = (
          <Tag key={i} color={p.required ? 'green' : 'default'} className="mb-0.5">{p.name}<span className="text-text-muted ml-1 text-xs">{p.type}</span></Tag>
        );
        return tip.length > 0 ? <Tooltip key={i} title={<div>{tip.map((t, j) => <div key={j}>{t}</div>)}</div>}>{tag}</Tooltip> : tag;
      }) : '-';
    } },
    {
      title: '操作', key: 'actions', width: 80,
      render: (_: any, record: Behavior) => {
        if (editingKey === record.name || isNewRow(record)) {
          return <Space><Button type="link" size="small" icon={<CheckOutlined />} onClick={() => handleSave(record)} /><Button type="link" size="small" icon={<CloseOutlined />} onClick={handleCancel} /></Space>;
        }
        return <Space><Button type="link" size="small" icon={<EditOutlined />} onClick={() => handleEdit(record)} /><Button type="link" size="small" danger icon={<DeleteOutlined />} onClick={() => handleDelete(record.name)} /></Space>;
      },
    },
  ];

  return (
    <div>
      <div className="flex items-center justify-between mb-4">
        <h3 className="text-base font-semibold text-text-primary">行为管理</h3>
        <Button type="primary" icon={<PlusOutlined />} onClick={handleAdd} disabled={editingKey !== ''}>新增行为</Button>
      </div>
      <p className="text-text-muted text-xs mb-3">定义业务原子操作及其接口参数，该参数需要在数据引擎处与外部业务系统接口进行映射配置</p>
      <ResizableTable dataSource={dataSource} columns={columns} rowKey="_key" loading={loading} pagination={pagination} />

      <Modal title="编辑接口参数" open={paramsEditorOpen} onOk={() => { try { const parsed = JSON.parse(editData.params || '{}');
        for (const [k, v] of Object.entries(parsed)) { if (typeof v === 'object' && v !== null) { if (!('type' in (v as any))) throw new Error(`${k} 缺少 type`); } else if (typeof v !== 'string') throw new Error(`${k} 格式无效`); }
        setParamsEditorOpen(false); } catch (e: any) { message.warning('JSON 格式无效: ' + e.message); } }} onCancel={() => setParamsEditorOpen(false)} okText="确认" cancelText="取消" width={700}>
        <div className="border border-dark-border rounded overflow-hidden" style={{ minHeight: 350 }}>
          <JsonEditor value={editData.params || '{}'} onChange={v => setEditData((p: any) => ({ ...p, params: v }))} />
        </div>
      </Modal>

      <Modal title="编辑返回结构" open={responseEditorOpen} onOk={() => { try { const parsed = JSON.parse(editData.response || '{}');
        for (const [k, v] of Object.entries(parsed)) { if (typeof v === 'object' && v !== null) { if (!('type' in (v as any))) throw new Error(`${k} 缺少 type`); } else if (typeof v !== 'string') throw new Error(`${k} 格式无效`); }
        // 契约校验与保存同口径：不合法就停在弹窗里，避免保存时才被后端 400 打回
        const responseError = validateBehaviorResponse({
          name: (editData.name || '').trim(), op_type: editData.op_type || '', response: parsed as Record<string, unknown>,
        });
        if (responseError) { message.warning(responseError); return; }
        setResponseEditorOpen(false); } catch (e: any) { message.warning('JSON 格式无效: ' + e.message); } }} onCancel={() => setResponseEditorOpen(false)} okText="确认" cancelText="取消" width={700}>
        <div className="border border-dark-border rounded overflow-hidden" style={{ minHeight: 350 }}>
          <JsonEditor value={editData.response || '{}'} onChange={v => setEditData((p: any) => ({ ...p, response: v }))} />
        </div>
      </Modal>
    </div>
  );
}
