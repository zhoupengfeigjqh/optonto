'use client';

/**
 * 对象关系表（实例间有向边）：原 RelationTable 的主体，行为不变。
 *
 * 与概念关系表的区别：对象关系有基数（cardinality），关系类型为 5 值可多选
 * （大驼峰，2026-10-19 起）；概念关系见 `ConceptRelationTable.tsx`。
 */
import { errorMessage } from '@/lib/values';
import { useEffect, useState } from 'react';
import { AutoComplete, Button, Input, Select, Modal, message, Space } from 'antd';
import { PlusOutlined, DeleteOutlined, EditOutlined, CheckOutlined, CloseOutlined } from '@ant-design/icons';
import { getObjectRelations, createObjectRelation, updateObjectRelation, deleteObjectRelation, getConcepts, effectiveAttributes, relationKey, ObjectRelation, Concept } from '@/api/client';
import { CARDINALITY_PRESETS, DEFAULT_CARDINALITY, isValidCardinality } from '@/utils/cardinality';
import ResizableTable from '@/components/ResizableTable';
import { useTablePagination } from '@/lib/table-pagination';

interface Props { ontologyId: string; activeTab?: string; }

// 基数格式 `{源端 min}..{max} : {目标端 min}..{max}`（允许任意数字，预设仅作快捷建议）。
const CARDINALITY_OPTIONS = CARDINALITY_PRESETS.map(value => ({ value }));

/**
 * 对象关系类型（可多选，5 值，大驼峰）。Symmetric 与 Asymmetric 语义互斥，在 UI 层做互斥
 * （后端不拦截，保持既有的「元数据不因不自洽而阻断保存」惯例）。
 */
const RELATION_TYPE_OPTIONS = [
  { label: '非对称 (Asymmetric)', value: 'Asymmetric' },
  { label: '对称 (Symmetric)', value: 'Symmetric' },
  { label: '传递 (Transitive)', value: 'Transitive' },
  { label: '函数性 (Functional)', value: 'Functional' },
  { label: '反函数性 (InverseFunctional)', value: 'InverseFunctional' },
];

export default function ObjectRelationTable({ ontologyId, activeTab }: Props) {
  const [objectRelations, setObjectRelations] = useState<ObjectRelation[]>([]);
  const [concepts, setConcepts] = useState<Concept[]>([]);
  const [loading, setLoading] = useState(false);
  const [editingKey, setEditingKey] = useState('');
  const [editData, setEditData] = useState<Partial<ObjectRelation>>({});
  const { pagination, goToRow } = useTablePagination();

  const load = async () => {
    setLoading(true);
    try {
      const [relList, conList] = await Promise.all([getObjectRelations(ontologyId), getConcepts(ontologyId)]);
      setObjectRelations(relList); setConcepts(conList);
    } catch (e) { message.error('加载失败: ' + errorMessage(e)); } finally { setLoading(false); }
  };

  useEffect(() => { if (activeTab === 'relations') load(); }, [ontologyId, activeTab]);

  // 行标识用三元组：关系名允许重复，name 单值无法唯一确定一行
  const isEditing = (record: ObjectRelation) => relationKey(record) === editingKey;
  const conceptOptions = concepts.map(c => ({ label: c.title || c.name, value: c.name }));

  // 概念的属性下拉选项（关联概念属性列用）。spec 005：继承属性同样可作关系端点。
  const attrOptions = (conceptName?: string) =>
    effectiveAttributes(concepts.find(c => c.name === conceptName))
      .map(a => ({ label: `${a.title || a.name}（${a.type}）`, value: a.name }));
  // 属性类型查询（类型一致性校验用）
  const attrType = (conceptName?: string, attrName?: string) =>
    effectiveAttributes(concepts.find(c => c.name === conceptName)).find(a => a.name === attrName)?.type;

  const handleAdd = () => { setEditData({ name: '', title: '', source: undefined, target: undefined, cardinality: DEFAULT_CARDINALITY, relation_type: [], source_attr: undefined, target_attr: undefined, description: '' }); setEditingKey('__new__'); goToRow(objectRelations.length); };
  const handleEdit = (r: ObjectRelation) => { setEditData({ name: r.name, title: r.title || '', source: r.source, target: r.target, cardinality: r.cardinality, relation_type: r.relation_type || [], source_attr: r.source_attr || undefined, target_attr: r.target_attr || undefined, description: r.description }); setEditingKey(relationKey(r)); };
  const handleCancel = () => { setEditingKey(''); setEditData({}); };

  const handleSave = async (record: ObjectRelation) => {
    if (!editData.name?.trim()) { message.warning('请输入关系名称'); return; }
    if (!editData.source) { message.warning('请选择源概念'); return; }
    if (!editData.target) { message.warning('请选择目标概念'); return; }
    if (!editData.source_attr) { message.warning('请选择源概念关联属性'); return; }
    if (!editData.target_attr) { message.warning('请选择目标概念关联属性'); return; }
    if (!isValidCardinality(editData.cardinality)) {
      message.warning('基数格式应为 min..max : min..max（如 1..1 : 1..*），max 可为 * 且需满足 min≤max');
      return;
    }
    // 关联两端属性类型必须一致，否则报警拦截
    const sType = attrType(editData.source, editData.source_attr);
    const tType = attrType(editData.target, editData.target_attr);
    if (sType && tType && sType !== tType) {
      message.warning(`关联属性类型不一致：${editData.source}.${editData.source_attr}（${sType}）≠ ${editData.target}.${editData.target_attr}（${tType}），请重新选择`);
      return;
    }
    // 关系名即对象属性名：同名关系是同一属性的多处使用，中文名/基数/关系类型必须一致（后端同样校验）
    const nameTrimmed = editData.name.trim();
    const sameNameRows = objectRelations.filter(r => r.name === nameTrimmed && relationKey(r) !== editingKey);
    const conflict = sameNameRows.find(r =>
      (r.title || '') !== (editData.title?.trim() || '')
      || (r.cardinality || '') !== (editData.cardinality || '')
      || [...(r.relation_type || [])].sort().join(',') !== [...(editData.relation_type || [])].sort().join(','));
    if (conflict) {
      message.warning(`「${nameTrimmed}」已是既有对象属性（${conflict.title || '-'} · ${conflict.cardinality}），同名关系的 中文名/基数/关系类型 必须一致`);
      return;
    }
    try {
      const data = { name: editData.name.trim(), title: editData.title?.trim() || '', source: editData.source, target: editData.target, cardinality: editData.cardinality || DEFAULT_CARDINALITY, relation_type: editData.relation_type || [], source_attr: editData.source_attr, target_attr: editData.target_attr, description: editData.description?.trim() || '' };
      const isNew = editingKey === '__new__';
      if (isNew) {
        // 判重以三元组为准：关系名允许重复，但「源 + 名 + 目标」必须唯一
        if (objectRelations.some(r => relationKey(r) === relationKey(data as ObjectRelation))) {
          message.warning('该对象关系已存在（源概念 + 关系名 + 目标概念 完全相同）'); return;
        }
        await createObjectRelation(ontologyId, data); message.success('对象关系已添加');
      } else {
        await updateObjectRelation(ontologyId, { name: record.name, source: record.source, target: record.target }, data);
        message.success('对象关系已更新');
      }
      setEditingKey(''); setEditData({}); await load();
    } catch (e) { message.error(errorMessage(e)); }
  };

  const handleDelete = (record: ObjectRelation) => {
    Modal.confirm({
      title: <span style={{color:'#fff'}}>确认删除</span>, content: <span style={{color:'#ef4444'}}>删除对象关系「<strong>{record.name}</strong>」后不可恢复，确定要删除吗？</span>,
      okText: '确认删除', cancelText: '取消', okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await deleteObjectRelation(ontologyId, { name: record.name, source: record.source, target: record.target });
          message.success('对象关系已删除'); await load();
        } catch (e) { message.error(errorMessage(e)); }
      },
    });
  };

  const renderCell = <V extends React.ReactNode,>(val: V, record: ObjectRelation, dataIndex: string, render?: (v: V) => React.ReactNode) => {
    const editing = isEditing(record);
    const isNew = editingKey === '__new__' && record.name === '__new__';
    if (!editing && !isNew) return render ? render(val) : (val || '-');

    if (dataIndex === 'name') {
      const nameTrimmed = (editData.name || '').trim();
      const sameName = objectRelations.find(r => r.name === nameTrimmed && relationKey(r) !== editingKey);
      return (
        <div>
          <Input size="small" placeholder="如 hasDetail" value={editData.name || ''}
            onChange={e => {
              const name = e.target.value;
              const existed = objectRelations.find(r => r.name === name.trim() && relationKey(r) !== editingKey);
              // 命中同名属性 → 沿用其属性特征，保证同一属性只有一套 title/基数/关系类型
              setEditData(p => existed
                ? { ...p, name, title: existed.title || '', cardinality: existed.cardinality, relation_type: [...(existed.relation_type || [])] }
                : { ...p, name });
            }}
            className="bg-dark-bg border-dark-border text-text-primary" />
          {sameName && (
            <div className="text-[11px] text-text-secondary mt-1">同名属性：{sameName.title || '-'} · {sameName.cardinality}</div>
          )}
        </div>
      );
    }
    if (dataIndex === 'title') return <Input size="small" value={editData.title || ''} onChange={e => setEditData(p => ({...p, title: e.target.value}))} className="bg-dark-bg border-dark-border text-text-primary" />;
    if (dataIndex === 'source') return <Select size="small" placeholder="选择" options={conceptOptions} value={editData.source} onChange={v => setEditData(p => ({...p, source: v, source_attr: undefined}))} style={{width:"100%"}} popupClassName="!bg-dark-card" />;
    if (dataIndex === 'target') return <Select size="small" placeholder="选择" options={conceptOptions} value={editData.target} onChange={v => setEditData(p => ({...p, target: v, target_attr: undefined}))} style={{width:"100%"}} popupClassName="!bg-dark-card" />;
    if (dataIndex === 'cardinality') return <AutoComplete size="small" value={editData.cardinality || ''} onChange={v => setEditData(p => ({...p, cardinality: v}))} options={CARDINALITY_OPTIONS} placeholder="如 1..1 : 1..*" style={{width:"100%"}} popupClassName="!bg-dark-card" />;
    if (dataIndex === 'relation_type') {
      const onTypeChange = (vals: string[]) => {
        let v = [...vals];
        // 对称与非对称语义互斥：保留最后勾选的那个
        if (v.includes('Symmetric') && v.includes('Asymmetric')) {
          const last = v[v.length - 1];
          v = v.filter(x => x !== (last === 'Symmetric' ? 'Asymmetric' : 'Symmetric'));
        }
        setEditData(p => ({...p, relation_type: v}));
      };
      return <Select size="small" mode="multiple" allowClear placeholder="选" value={editData.relation_type || []} onChange={onTypeChange} options={RELATION_TYPE_OPTIONS} style={{width:"100%"}} popupClassName="!bg-dark-card" />;
    }
    if (dataIndex === 'link_attr') {
      return (
        <Space.Compact block>
          <Select size="small" placeholder="源属性" options={attrOptions(editData.source)} value={editData.source_attr} onChange={v => setEditData(p => ({...p, source_attr: v}))} disabled={!editData.source} style={{width:"50%"}} popupClassName="!bg-dark-card" />
          <Select size="small" placeholder="目标属性" options={attrOptions(editData.target)} value={editData.target_attr} onChange={v => setEditData(p => ({...p, target_attr: v}))} disabled={!editData.target} style={{width:"50%"}} popupClassName="!bg-dark-card" />
        </Space.Compact>
      );
    }
    if (dataIndex === 'description') return <Input size="small" value={editData.description || ''} onChange={e => setEditData(p => ({...p, description: e.target.value}))} className="bg-dark-bg border-dark-border text-text-primary" />;
    return render ? render(val) : (val || '-');
  };

  const dataSource = objectRelations.map(r => ({ ...r, _key: relationKey(r) }));
  if (editingKey === '__new__') dataSource.push({ _key: '__new__', name: '__new__', title: '', source: '', target: '', cardinality: DEFAULT_CARDINALITY, relation_type: [], source_attr: '', target_attr: '', description: '' });

  // 展示：源.源属性 = 目标.目标属性（中文展示名，yaml 仍存英文名）
  const linkAttrText = (r: ObjectRelation) => {
    if (!r.source_attr || !r.target_attr) return '-';
    const conceptName = (n: string) => concepts.find(c => c.name === n)?.title || n;
    const attrName = (cn: string, an: string) => {
      const a = effectiveAttributes(concepts.find(c => c.name === cn)).find(x => x.name === an);
      return a?.title || an;
    };
    return `${conceptName(r.source)}.${attrName(r.source, r.source_attr)} = ${conceptName(r.target)}.${attrName(r.target, r.target_attr)}`;
  };

  const columns = [
    { title: '英文名称', dataIndex: 'name', key: 'name', width: 100, render: (v: string, r: ObjectRelation) => renderCell(v, r, 'name') },
    { title: '中文名称', dataIndex: 'title', key: 'title', width: 100, render: (v: string, r: ObjectRelation) => renderCell(v, r, 'title', (v2: string) => v2 || '-') },
    { title: '源概念', dataIndex: 'source', key: 'source', width: 100, render: (v: string, r: ObjectRelation) => renderCell(v, r, 'source', (v2: string) => concepts.find(c => c.name === v2)?.title || v2 || '-') },
    { title: '目标概念', dataIndex: 'target', key: 'target', width: 100, render: (v: string, r: ObjectRelation) => renderCell(v, r, 'target', (v2: string) => concepts.find(c => c.name === v2)?.title || v2 || '-') },
    { title: '基数', dataIndex: 'cardinality', key: 'cardinality', width: 150, render: (v: string, r: ObjectRelation) => renderCell(v, r, 'cardinality', (v2: string) => <span className="text-accent-blue">{v2}</span>) },
    { title: '关系类型', dataIndex: 'relation_type', key: 'relation_type', width: 150, ellipsis: true, render: (v: string[], r: ObjectRelation) => renderCell(v, r, 'relation_type', (list: string[]) => list?.length ? list.join(', ') : '-') },
    { title: '关联概念属性', dataIndex: 'link_attr', key: 'link_attr', width: 220, ellipsis: true, render: (v: string, r: ObjectRelation) => renderCell(v, r, 'link_attr', () => linkAttrText(r)) },
    { title: '描述', dataIndex: 'description', key: 'description', width: 200, ellipsis: true, render: (v: string, r: ObjectRelation) => renderCell(v, r, 'description') },
    {
      title: '操作', key: 'actions', width: 100,
      render: (_: unknown, record: ObjectRelation) => {
        if (editingKey === relationKey(record) || (editingKey === '__new__' && record.name === '__new__')) {
          return <Space><Button type="link" size="small" icon={<CheckOutlined />} onClick={() => handleSave(record)} /><Button type="link" size="small" icon={<CloseOutlined />} onClick={handleCancel} /></Space>;
        }
        return <Space><Button type="link" size="small" icon={<EditOutlined />} onClick={() => handleEdit(record)} /><Button type="link" size="small" danger icon={<DeleteOutlined />} onClick={() => handleDelete(record)} /></Space>;
      },
    },
  ];

  return (
    <div>
      <div className="flex items-center justify-end mb-3">
        <Button type="primary" icon={<PlusOutlined />} onClick={handleAdd} disabled={editingKey !== ''}>新增对象关系</Button>
      </div>
      <ResizableTable dataSource={dataSource} columns={columns} rowKey="_key" loading={loading} pagination={pagination} />
    </div>
  );
}
