let inDock=false;// 仅演示交互，所有任务和文件都留在浏览器内存。
const q=$('questions'), initial=q.value, modal=$('modal')
const esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const box=html=>'<div class="box">'+html+'</div>'
function panel(name,html){if(inDock){$("dock").innerHTML='<div class="inside">'+html+'</div>';return}$('title').textContent=name;$('detail').innerHTML=html;if(!modal.open)modal.showModal();modal.scrollTop=0}
function save(name,text){
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob([text]));a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500)
}
const stages=['输入解析','CQ 原子化','术语精炼','公理生成','测试生成','TBox 生成','本地校验','产出打包']
const options=['CQ 原子化','术语识别','术语精炼','公理生成','测试生成']
const groups=['术语表','参考本体','领域文档','建模约束'],formats=['.csv,.tsv,.md,.txt,.json','.owl,.rdf,.ttl,.xml','.md,.txt,.csv,.json','.yaml,.yml,.txt']
const defaults=()=>({mode:'标准',model:'在线 API',lang:'中文',uri:'',opts:options.map(()=>true)})
let cfg=defaults(),files=[[],[],[],[]],version=1,step=8,timer,rule='暂不确定',pending
const sample={id:1,text:initial,cfg:defaults(),files:[[],[],[],[]],rule,step:8,state:'已生成'}
records=[sample]
let current=sample
const dirty=()=>rule!==current.rule
const skip=(c,i)=>c.mode==='快速'?i===4:c.mode==='自定义'&&!c.opts[i]
const lines=t=>t.split(/\r?\n/).map(x=>x.trim()).filter(x=>x&&!x.startsWith('#'))
function count(){
 const a=lines(q.value),n=new Set(a).size
 $('count').textContent='预检 · '+n+' 题'+(a.length>n?' · 重复 '+(a.length-n):'')+' ›'
 $('upload').textContent='＋ 辅助资料'+(files.flat().length?' ('+files.flat().length+')':'')
 $('settings').textContent=cfg.mode+' · '+cfg.model+' ›'
 $('hint').textContent=busy?'演示运行中，右侧保留上一版预览。':'仅模拟生成，预览固定为设备维护示例。'
 $('run').disabled=!busy&&(!n||n>100||a.some(x=>x.length>1000)||dirty())
}
q.oninput=count
$('reset').onclick=()=>{q.value=initial;count()}
$('template').onclick=()=>save('CQ.json',JSON.stringify([{id:'CQ1',value:'每台设备安装在哪个车间？'},{id:'CQ2',value:'设备包含哪些零部件？'}],null,2))
$('file').accept='.md,.txt,.json,.csv'
$('importQ').onclick=()=>$('file').click()
$('file').onchange=async e=>{
 const f=e.target.files[0];if(!f)return;e.target.value=''
 if(f.size>5242880||files.flat().length>=8)return show('无法导入','单文件最多 5 MiB，共计最多 8 个文件。')
 try{
 let text=await f.text()
 if(/\.json$/i.test(f.name))text=JSON.parse(text).map(r=>typeof r==='string'?r:'[CQ:'+r.id+'] '+r.value).join('\n')
 if(/\.csv$/i.test(f.name))text=lines(text).filter(r=>!/^id,/i.test(r)).map(x=>x.replace(/^([^,]+),/,'[CQ:$1] ')).join('\n')
 if(!busy){q.value=text;count();precheck()}
 }catch{show('无法读取问题','请使用模板中的 JSON 数组或纯文本文件。')}
}
function precheck(){
 const a=lines(q.value),u=[...new Set(a)]
 panel('输入预检 · 浏览器演示',box('<b>'+u.length+' 条不同问题</b>　'+(a.length-u.length)+' 条完全重复<br>辅助资料 '+files.flat().length+' 份 · '+cfg.mode+' · '+cfg.model+'<br>本原型不发送数据。正式生成时，问题和辅助资料会提供给选定模型。')+
 (u.length>100||a.some(x=>x.length>1000)?'<p class="warn">最多 100 题，每题最多 1000 字。</p>':'')+
 u.map((x,i)=>'<p>Q'+(i+1)+'　'+esc(x)+'</p>').join('')+'<small>仅检查行数、长度和完全重复行。实际解析、截断与指纹以服务端为准。</small>')
}
$('count').onclick=precheck
function materials(){
 panel('辅助资料 · 可选',groups.map((g,i)=>box('<b>'+g+'</b>　<small>'+formats[i]+'</small><br><input type="file" multiple accept="'+formats[i]+'" onchange="attach('+i+',this)">'+files[i].map((f,j)=>'<div>'+esc(f.name)+' <button class="link" onclick="files['+i+'].splice('+j+',1);materials()">移除</button></div>').join(''))).join('')+'<small>单文件最多 5 MiB，含问题文件最多 8 个。仅记录文件名，不上传。</small>');count()
}
function attach(i,input){
 const a=[...input.files]
 if(a.length+files.flat().length>8||a.some(f=>f.size>5242880||!formats[i].split(',').includes('.'+f.name.split('.').pop().toLowerCase())))return show('请选择符合要求的资料','检查格式、文件大小及总数量。')
 files[i].push(...a.map(f=>({name:f.name})));materials()
}
$('upload').onclick=materials
const menu=(label,id,values,value)=>'<label>'+label+'　<select id="'+id+'">'+values.map(x=>'<option '+(x===value?'selected':'')+'>'+x+'</option>').join('')+'</select></label>'
$('settings').onclick=()=>{
 panel('生成设置',box(menu('模型服务','provider',['在线 API','Ollama'],cfg.model)+menu('生成模式','mode',['标准','快速','自定义'],cfg.mode)+'<div id="modeHelp"></div><div id="opts">'+options.map((x,i)=>'<label><input type="checkbox" '+(cfg.opts[i]?'checked':'')+'> '+x+'</label>').join('')+'</div>')+
 '<details><summary>高级设置</summary>'+menu('CLaRO 模板语言','lang',['中文','English'],cfg.lang)+'<label>命名空间 URI<input type="text" id="uri" placeholder="留空使用默认值" value="'+esc(cfg.uri)+'"></label></details><div class="actions"><button class="primary" id="apply">应用设置</button></div>')
 $('mode').onchange=()=>{$('opts').hidden=$('mode').value!=='自定义';$('modeHelp').textContent=['执行全部 8 个阶段和 6 项检查。','跳过测试生成和 Themis 测试。','关闭的环节显示为未执行。'][$('mode').selectedIndex]}
 $('mode').onchange()
 $('apply').onclick=()=>{cfg={model:$('provider').value,mode:$('mode').value,lang:$('lang').value,uri:$('uri').value,opts:Array.from($('opts').querySelectorAll('input'),x=>x.checked)};count();modal.close()}
}
function showHealth(){panel('服务状态 · 模拟',box('引擎就绪 · 6 项工具可用<br>运行中 '+Number(busy)+'　排队 0')+'<button class="outline" onclick="showHealth()">重新检测</button> <button onclick="document.getElementById(\'settings\').click()">返回设置</button>')}
function render(){
 $("process").classList.toggle("live",busy);$("reportBtn").disabled=busy;const r=busy?pending:current,fast=skip(r.cfg,4)
 $('status').textContent='V'+r.id+' · '+(busy?'模拟生成中':dirty()?'修改未生效':'示例已生成')
 $('run').textContent=busy?'取消生成':dirty()?'请先处理业务复核':'✧　生成初稿'
 $('summary').textContent=busy?(step+1)+' / 8　'+stages[step]:dirty()?'选择尚未生效，重新生成后可下载。':'必检 3/3 通过 · CQ 待复核'+(fast?' · Themis 未执行':'')
 $('items').innerHTML=names.map((x,i)=>{
 const off=i===5&&fast
 return '<button onclick="inspectCheck('+i+')" '+(busy?'disabled':'')+'>'+x+'<span class="'+(off||busy?'muted':i===3?'warn':'')+'">'+(off?'— 未执行':busy?'等待检查':i===3?'!　4 / 5 已覆盖':'✓　通过')+'</span></button>'
 }).join('')
 document.querySelectorAll('.input button:not(#run),#newRun,#review,#download').forEach(b=>b.disabled=busy)
 $('download').disabled=busy||dirty();q.disabled=busy;count();updateScene()
}
function inspectCheck(i){show(names[i]+(i<3?' · 必检':' · 参考检查'),i===5&&skip(current.cfg,4)?'本次模式跳过测试生成，未执行 Themis。':desc[i])}
function begin(base,choice='暂不确定'){
 if(busy)return
 modal.close();pending={...structuredClone(base),rule:choice,id:++version,step:0,state:'运行中'}
 $("scene").selectedIndex=0;tab("quality");pending.started=Date.now();records.unshift(pending);step=0;busy=true;render();tab("process")
 timer=setInterval(()=>{
 step++;pending.step=step
 if(step===8){clearInterval(timer);current=pending;current.state='已生成';rule=current.rule;busy=false}
 render();if($("dock").querySelector("#logRows"))refreshLog()
 },900)
}
$('run').onclick=()=>{
 if(busy){clearInterval(timer);pending.state='已取消';pending.cancelled=Date.now();busy=false;render();tab("quality");if(modal.open)modal.close();show('已取消 V'+pending.id,'已保留这次模拟记录。当前预览仍为 V'+current.id+'。');return}
 begin({text:q.value,cfg,files})
}
function historyList(){
 panel('历史初稿 · 当前会话',records.map(r=>box('<b>V'+r.id+'　'+r.state+'</b>　'+r.cfg.mode+'　'+(r.id===current.id?'当前预览':'')+'<br>'+esc(r.text.split('\n')[0])+'<div class="actions">'+
 ['查看','载入输入','重跑','删除','生成过程'].map((a,k)=>'<button class="outline" '+((busy&&k!==0&&k!==4)||(k===3&&r.id===current.id)?'disabled':'')+' onclick="actionRun('+r.id+','+k+')">'+a+'</button>').join('')+'</div>')).join('')+'<small>当前预览的版本受保护。切换版本后可删除。</small>')
}
$('historyBtn').onclick=historyList
function leave(){return !dirty()||confirm('放弃尚未生效的规则修改？')}
function loadInput(r){q.value=r.text;cfg=structuredClone(r.cfg);files=structuredClone(r.files);count();modal.close();q.focus()}
function actionRun(id,k){
 const r=records.find(x=>x.id===id)
 if(k===4)return tab("process",r);if(k===3){if(confirm('删除本地模拟记录 V'+id+'？'))records=records.filter(x=>x!==r);historyList();return}
 if(!k&&(r.state!=='已生成'||busy)){tab("process",r);return}
 if(!leave())return
 rule=current.rule
 if(!k){$("scene").selectedIndex=0;tab("quality");current=r;rule=r.rule;modal.close()}
 if(k===1)loadInput(r)
 if(k===2)begin(r,r.rule)
 render()
}
$('newRun').onclick=()=>{if(leave()){rule=current.rule;loadInput({text:'',cfg:defaults(),files:[[],[],[],[]]});q.placeholder='请输入业务问题，每行一个，也可以导入文件。';render()}}
function review(){if(!inDock&&!modal.open)return tab("review");
 panel('业务复核 · V'+current.id,box('<b>示例 Q5　每张工单由谁负责，维修费用是多少？</b><br>已写入「负责人」，尚未覆盖「维修费用」。建议补充费用属性和单位。')+
 box(menu('每张维修工单必须有负责人吗？','choice',['暂不确定','允许暂时没有','每张至少一个'],rule)+'当前版本的选择　'+current.rule)+
 '<p id="dirtyNote"></p><div class="actions"><button class="primary" id="revise">修改后重新生成</button><button id="undo">撤销修改</button><button id="copy">复制摘要</button><button id="edit">载入原问题以新建</button></div>')
 function sync(){
 $('revise').disabled=$('undo').disabled=!dirty();$('copy').disabled=dirty()
 $('dirtyNote').textContent=dirty()?'修改尚未生效。重新生成将创建新版本，旧稿保留。':'规则确认与 CQ 覆盖分别记录。原型仅演示版本变化。'
 render()
 }
 $('choice').onchange=()=>{rule=$('choice').value;sync()}
 $('undo').onclick=()=>{rule=current.rule;review()}
 $('revise').onclick=()=>begin(current,rule)
 $('edit').onclick=()=>actionRun(current.id,1)
 $('copy').onclick=async()=>{try{await navigator.clipboard.writeText(summaryText());$('copy').textContent='已复制'}catch{show('请手动复制摘要',summaryText())}}
 sync()
}
$('review').onclick=review
const relation=([a,r,b])=>nodes[a]+' → '+r+' → '+nodes[b]
function trace(i=edges.findIndex(([a,,b])=>[a,b].includes(selected))){
 const e=edges[i]
 panel('问题与公理溯源 · 固定示例','<div class="actions">'+edges.map((_,j)=>'<button class="'+(i===j?'active':'')+'" onclick="trace('+j+')">Q'+(j+1)+'</button>').join('')+'</div>'+box('<b>'+initial.split('\n')[i]+'</b><br>原子问题　'+(i===4?'谁负责工单？费用是多少？':initial.split('\n')[i])+'<br>术语绑定　'+relation(e)+'<br>对象属性　'+e[1]+'<br>定义域　'+nodes[e[0]]+'　值域　'+nodes[e[2]])+(i===4?'候选属性「维修费用」未写入。':'已提取 · 已写入示例 OWL')+'<div class="actions"><button class="outline" onclick="select('+e[0]+');draw(false);modal.close()">定位到结构图</button></div>')
}

function summaryText(){return '设备维护 · 固定模拟产物 V'+current.id+'\n6 个类，5 个对象属性，0 个数据属性。\n示例 CQ 覆盖 4/5，待补充维修费用。\n负责人规则选择：'+current.rule+'（仅演示，不改变示例公理）\nThemis：'+(skip(current.cfg,4)?'未执行':'模拟通过')+'\n'+edges.map(relation).join('\n')}
function artifacts(){
 const ns='https://example.org/demo#'
 const owl='<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" xmlns:owl="http://www.w3.org/2002/07/owl#" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">\n'+nodes.map(n=>'<owl:Class rdf:about="'+ns+n+'"/>').join('\n')+'\n'+edges.map(([a,r,b])=>'<owl:ObjectProperty rdf:about="'+ns+r+'">\n  <rdfs:domain rdf:resource="'+ns+nodes[a]+'"/>\n  <rdfs:range rdf:resource="'+ns+nodes[b]+'"/>\n</owl:ObjectProperty>').join('\n')+'\n</rdf:RDF>'
 const ttl='@prefix : <'+ns+'> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .\n'+nodes.map(n=>':'+n+' a owl:Class .').join('\n')+'\n'+edges.map(([a,r,b])=>':'+r+' a owl:ObjectProperty ; rdfs:domain :'+nodes[a]+' ; rdfs:range :'+nodes[b]+' .').join('\n')
 return {'report.md':report(),'draft.owl':owl,'draft.ttl':ttl,'terms.csv':'类型,名称\n'+nodes.map(n=>'类,'+n).concat(edges.map(e=>'对象属性,'+e[1])).join('\n')}
}
function outputs(i=1){
 const data=artifacts(),key=Object.keys(data)[i]
 panel('示例产物 · V'+current.id, '<small>固定示例，与实际输入无关。ZIP 包含报告、OWL 和 Turtle。</small><div class="actions">'+['报告','RDF/XML','Turtle','术语表'].map((n,j)=>!j?'':'<button class="'+(i===j?'active':'')+'" onclick="outputs('+j+')">'+n+'</button>').join('')+'</div><pre>'+esc(data[key])+'</pre><div class="actions"><button class="primary" id="single">下载 '+key+'</button><button class="outline" id="zip">下载示例 ZIP</button></div>')
 $('single').onclick=()=>save(key,data[key])
 $('zip').onclick=()=>save('demo-v'+current.id+'.zip',bundle(Object.entries(data).slice(0,3)))
}
$('download').onclick=()=>outputs()
// 在浏览器内打包三个小型示例文件，使用 ZIP 的无压缩模式。
function bundle(entries){
 const bytes=[],directory=[],encode=s=>new TextEncoder().encode(s)
 const u16=n=>[n&255,(n>>>8)&255],u32=n=>[...u16(n),...u16(n>>>16)]
 for(const [name,content] of entries){
  const file=encode(name),body=encode(content)
  let crc=-1
  for(const b of body){crc^=b;for(let i=0;i<8;i++)crc=crc&1?(crc>>>1)^0xedb88320:crc>>>1}
  const header=[20,0,0,0,0,0,0,0,33,0,...u32(~crc),...u32(body.length),...u32(body.length),...u16(file.length),0,0]
  directory.push(80,75,1,2,20,0,...header,...Array(10).fill(0),...u32(bytes.length),...file)
  bytes.push(80,75,3,4,...header,...file,...body)
 }
 return new Uint8Array([...bytes,...directory,80,75,5,6,0,0,0,0,...u16(entries.length),...u16(entries.length),...u32(directory.length),...u32(bytes.length),0,0])
}
render()

sample.started=Date.now()-8000
const omitted=(r,i)=>[1,3,4].includes(i)&&skip(r.cfg,i===1?0:i)
function checkResult(r,i){return i===5&&skip(r.cfg,4)?'未执行 · 当前模式关闭了测试生成':i===3?'待复核 · 4/5，缺少维修费用':'通过'}
function eventRows(r){
 const rows=[]
 function add(i,ms,actor,message,detail,warn=false){
 rows.push({seq:rows.length+1,ts:new Date(ms).toLocaleTimeString('zh-CN',{hour12:false}),stage:stages[i],actor,message,detail,warn})
 }
 const results=['已整理输入','已拆分业务问题','术语处理完成','已整理公理','已准备测试','已生成示例 TBox','必检通过，CQ 待复核','已生成报告和示例文件']
 const notes=[lines(r.text).length+' 行问题，'+r.files.flat().length+' 份辅助资料','示例 Q5 拆分为负责人和维修费用两个问题','术语识别'+(skip(r.cfg,1)?'关闭':'开启')+'，精炼'+(skip(r.cfg,2)?'关闭':'开启'),'区分已写入公理与候选关系','准备 Themis 测试','固定示例包含 6 个类和 5 个对象属性','维修费用未覆盖，不阻止本次示例交付','draft.owl、draft.ttl、report.md']
 for(let i=0;i<8&&i<=r.step;i++){
 const t=r.started+i*900
 if(omitted(r,i)){add(i,t,'调度器','未执行',r.cfg.mode+'模式已关闭此环节');continue}
 add(i,t,'调度器','开始'+stages[i],r.cfg.mode+'模式 · '+r.cfg.model+'（模拟）')
 if(i===r.step){
 if(r.failed)add(i,t+800,'引擎','模型响应超时','术语精炼未完成。请检查模型服务与网络后重试。',true)
 break
 }
 if(i===6)names.forEach((n,j)=>add(i,t+100*j,'校验器',n+' · '+checkResult(r,j),j===5&&skip(r.cfg,4)?'本次不执行测试':desc[j],j===3))
 add(i,t+890,'引擎',results[i],notes[i],i===6)
 }
 if(r.cancelled)add(r.step,r.cancelled,'调度器','任务已取消','保留已完成阶段的模拟记录',true)
 return rows
}
let logRun,stageIndex=-1
function openLogs(r){
 logRun=r;stageIndex=-1
 $('dock').innerHTML='<div class="runGrid"><div id="steps">'+['全部阶段',...stages].map((x,j)=>'<button onclick="filterStage('+(j-1)+')"><b>'+(j?'0'+j:'≡')+'</b>'+x+'<span></span></button>').join('')+'</div><div><div class="row"><b id="runMeta"></b><select id="severity" class="push" aria-label="事件类型"><option>全部事件</option><option>仅告警</option><option>仅错误</option></select><button id="logSave" class="outline">下载日志</button></div><div id="logRows" aria-live="polite"></div><small id="logState"></small></div></div>'
 $('severity').onchange=()=>filterStage(stageIndex)
 $('logSave').onclick=()=>save('demo-v'+r.id+'-events.json',JSON.stringify(eventRows(r),null,2))
 refreshLog()
}
function filterStage(i){stageIndex=i;refreshLog();$('logRows').scrollTop=0}
function refreshLog(){
 const r=logRun,view=$('logRows'),level=$('severity').selectedIndex
 const rows=eventRows(r).filter(e=>(stageIndex<0||stages[stageIndex]===e.stage)&&(!level||e.warn&&level===(e.message==='模型响应超时'?2:1)))
 const ms=r.cancelled?r.cancelled-r.started:r.failed?2600:r.step===8?7200:Date.now()-r.started
 $('runMeta').textContent='V'+r.id+' · '+r.state+'　'+Math.min(8,r.step+1)+'/8　'+(ms/1000).toFixed(1)+' 秒'
 ;[...$('steps').children].forEach((btn,j)=>{
 const i=j-1;btn.setAttribute('aria-pressed',i===stageIndex)
 if(!j)return
 const el=btn.lastElementChild
 el.textContent=omitted(r,i)?'跳过':i<r.step?'✓':i>r.step?'○':r.failed?'失败':r.cancelled?'取消':'运行中'
 el.className=omitted(r,i)||i>r.step?'wait':i<r.step?'':r.failed?'error':'now'
 })
 const expanded=[...view.querySelectorAll('details[open]')].map(x=>x.dataset.seq)
 const follow=view.scrollTop+view.clientHeight>=view.scrollHeight-12
 $('logState').textContent=rows.length+' 条模拟事件 · 点击展开详情'+(r.step===8?'　生成完成，可查看质量检查。':'')
 view.innerHTML=rows.map(e=>'<details data-seq="'+e.seq+'" '+(expanded.includes(String(e.seq))?'open':'')+'><summary><small>'+e.ts+'</small><b>'+e.stage+'</b><span class="'+(e.message==='模型响应超时'?'error':e.warn?'warn':'')+'">'+esc(e.message)+'</span></summary><p>#'+e.seq+' · '+e.actor+'　'+esc(e.detail)+'</p></details>').join('')||'当前筛选条件下暂无事件'
 if(follow&&r.state!=='已取消')view.scrollTop=view.scrollHeight
}

function sections(){
 const r=current
 return [
 ['结论与边界',summaryText().split('\n').slice(0,5).join('\n')+'\n仅展示 TBox，不含实例。报告基于固定示例，不是对输入材料的实际分析。'],
 ['逐题状态汇总',edges.map((e,i)=>'Q'+(i+1)+'　'+(i===4?'部分覆盖 · 费用缺失':'已覆盖')+'　'+relation(e)).join('\n')],
 ['覆盖诊断',desc[3]],
 ['逐题审阅',initial.split('\n').map((x,i)=>'Q'+(i+1)+'　'+x+'\n已写入关系　'+relation(edges[i])+(i===4?'\n负责人规则　'+r.rule+'。维修费用未写入。':'')).join('\n\n')],
 ['校验矩阵与未执行原因',names.map((n,i)=>n+'　'+checkResult(r,i)).join('\n')],
 ['自动修正记录','本次模拟没有执行自动修正。'],
 ['阶段执行情况',r.cfg.mode+'模式 · '+r.cfg.model+'（模拟）\n'+stages.map((s,i)=>s+'　'+(omitted(r,i)?'未执行 · 模式设置':'已完成')).join('\n')],
 ['未决问题与下一步','明确维修费用的单位及适用范围，补充输入后重新生成。'+(r.rule==='暂不确定'?'\n请确认每张工单是否必须有负责人。':'')]
 ]
}
function report(){return '# 生成报告 · 示例 V'+current.id+'\n\n'+sections().map(([h,t])=>'## '+h+'\n\n'+t).join('\n\n')}
$('reportBtn').onclick=()=>{
 const scene=$('scene').selectedIndex
 const action=(id,text)=>'<button class="link push" data-tab="'+id+'">'+text+' ›</button>'
 const jump=()=>document.querySelectorAll('[data-tab]').forEach(btn=>btn.onclick=()=>tab(btn.dataset.tab))
 const root=$('dock')
 if(scene){
  const tip=['','下载前请核对业务语义。','如需完整验证，请使用标准模式重新生成。','补充负责人数量规则后重新生成。','检查互相矛盾的数量限制，修改后重新校验。','检查模型连接后重新运行。'][scene]
  root.innerHTML='<div class="overview"><h2>'+ $('status').textContent+'</h2><p>'+$('summary').textContent+'</p><div class="todo row">'+tip+action(scene===5?'process':'quality',scene===5?'定位异常':'查看检查')+'</div><small>独立状态演示 · '+(scene>=3?'无可交付文件':'无对应示例文件')+'，不展示上版统计。</small></div>'
  jump();return
 }
 const waiting=current.rule==='暂不确定',fast=skip(current.cfg,4)
 const total=initial.split('\n').length,covered=total-1
 const stats=[['本体类',nodes.length],['对象属性',edges.length],['数据属性',0],['域与值域公理',edges.length*2],['业务问题',total]]
 root.innerHTML=`<div class="overview">
 <div class="row"><div><small>设备维护　/　V${current.id}　·　固定示例</small><h2>初稿已生成，维修费用尚未覆盖</h2>
 <small>${dirty()?'当前展示原稿，规则修改尚未生效。':'可下载审阅。使用前请补充费用信息'+(waiting?'，并确认负责人规则':'')+'。'}</small></div>
 <button class="outline push" id="mdSave" ${dirty()?'disabled':''}>下载完整报告 ↓</button></div>
 <div class="numbers">${stats.map(([label,n])=>'<div><b>'+n+'</b><small>'+label+'</small></div>').join('')}</div>
 <div class="pair"><article><div class="row"><b>业务问题完整覆盖率　${Math.round(covered/total*100)}%</b>${action('matrix','逐题审阅')}</div>
 <div class="meter"><div style="width:${covered/total*100}%"></div></div>
 <small>完整覆盖 ${covered} 题　 ·　 <span class="warn">部分覆盖 1 题</span>　 ·　 未覆盖 0 题</small></article>
 <article><div class="row"><b>技术检查</b>${action('quality','检查详情')}</div>
 <p><span class="pass">✓ 必要检查 3/3 通过</span></p><small>辅助检查　${fast?'1 项通过，CQ 待复核，Themis 未执行':'2 项通过，CQ 待复核'}</small></article></div>
 <div class="todo"><b>待处理事项 · ${1+Number(waiting)}</b>
 <div class="row"><div>Q5　缺少维修费用属性<small>请补充费用的单位及适用范围。</small></div><button class="link push" id="openQ">查看原题 ›</button></div>
 ${waiting?'<div class="row"><div>Q5　每张工单是否必须有负责人？<small>该选择会影响工单与负责人的数量约束。</small></div>'+action('review','确认规则')+'</div>':''}</div>
 <details><summary>技术详情</summary><p>${current.cfg.mode}模式 · ${current.cfg.model}（模拟） · 7.2 秒 · 无自动修正</p><small>仅含 TBox，不含实例。公理统计只计算示例 OWL 的定义域和值域，不含声明。负责人规则选择为「${current.rule}」，演示选择不改变示例文件。</small></details></div>`
 jump()
 $('openQ').onclick=()=>trace(4)
 $('mdSave').onclick=()=>save('report.md',report())
}

function updateScene(){
 const i=$('scene').selectedIndex
 $('scene').disabled=busy||dirty()
 $('matrix').disabled=busy
 $('view').parentElement.querySelector('h2').textContent=busy||i?'上版预览':'本体预览'
 $('status').parentElement.classList.toggle('bad',i>=3)
 $('reportBtn').disabled=busy||i===6; $('process').disabled=i!==0&&i!==5
 if(!i){
 if(!busy&&!dirty())$('status').textContent='V'+current.id+' · 待复核'
 return
 }
 $('status').textContent=['','自动检查通过','部分检查未执行','需要澄清','未生成合规文件','生成失败','排队中'][i]
 $('summary').textContent=['','6 项检查通过，建议业务复核。','快速模式跳过 Themis，不计为通过。','请明确工单能否暂时没有负责人。','逻辑冲突，请检查工单负责人的数量限制。','术语精炼阶段模型超时，请检查模型连接后重试。','前方有 2 个任务，尚未开始生成。'][i]
 for(const id of ['run','download','review','matrix'])$(id).disabled=true
 $('run').textContent='场景预览中'
 $('hint').textContent='切回「模拟 · 待复核」可继续交互。'
 const states=['','✓ 通过','✓ 通过','待澄清','未执行','未执行','等待中']
 $('items').innerHTML=names.map((n,j)=>{
 const state=i===2&&j===5?'未执行':i===4?['✓ 通过','✓ 通过','一致性失败','未执行','未执行','未执行'][j]:states[i]
 return '<button disabled>'+n+'<span class="'+(state.includes('通过')?'':'warn')+'">'+state+'</span></button>'
 }).join('')
}
function matrix(){
 $('dock').innerHTML='<table><thead><tr><th>示例问题 · 点击溯源</th><th>提取</th><th>规则确认</th><th>写入</th><th>验证</th></tr></thead><tbody>'+initial.split('\n').map((t,i)=>'<tr><td><button class="link" onclick="trace('+i+')">Q'+(i+1)+'　'+t+'</button></td><td>✓</td><td>'+(i===4?(current.rule==='暂不确定'?'待确认':current.rule):'无需确认')+'</td><td>'+(i===4?'部分':'✓')+'</td><td>'+(i===4?'缺少费用':skip(current.cfg,4)?'未执行':'通过')+'</td></tr>').join('')+'</tbody></table>'
}
const actions={quality:()=>{},matrix,review,process:openLogs,reportBtn:$('reportBtn').onclick}
function tab(id,r){
 if(modal.open)modal.close()
 for(const key in actions)$(key).classList.toggle('active',key===id)
 $('items').hidden=id!=='quality'
 $('dock').hidden=id==='quality'
 $('dock').replaceChildren()
 inDock=true
 try{
 if(id==='process')openLogs(r||(busy?pending:$('scene').selectedIndex===5?{...sample,failed:true,step:2,state:'失败'}:current))
 else actions[id]()
 }finally{inDock=false}
}
for(const id in actions)$(id).onclick=()=>tab(id)
$('scene').onchange=()=>{const keep=$('reportBtn').classList.contains('active');render();tab(keep&&!$('reportBtn').disabled?'reportBtn':'quality')}
$('historyBtn').onclick=()=>{tab('quality');historyList()}
$('newRun').addEventListener('click',()=>{tab('quality');$('scene').selectedIndex=0;render()})



if(new URLSearchParams(location.search).get('view')==='report'){
 tab('reportBtn')
 $('tabs').scrollIntoView({block:'start'})
}
