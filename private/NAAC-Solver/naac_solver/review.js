// SPDX-License-Identifier: LicenseRef-NGPL-3.0
'use strict';
(() => {
const $=id=>document.getElementById(id);
const node=(tag,cls='',text='')=>{
  const el=document.createElement(tag);
  if(cls)el.className=cls;
  if(text!==''&&text!=null)el.textContent=text;
  return el;
};
const icons={
  info:'M12 8h.01M12 11v5M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0Z',
  keyboard:'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2ZM6 9h.1M10 9h.1M14 9h.1M18 9h.1M6 12h.1M10 12h.1M14 12h.1M18 12h.1M8 15.5h8',
  moon:'M20.5 14A9.2 9.2 0 0 1 10 3.5 9 9 0 1 0 20.5 14Z',
  sun:'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5',
  download:'M12 3v12m-5-5 5 5 5-5M4 15v4q0 2 2 2h12q2 0 2-2v-4',
  video:'M4 5h10a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2ZM16 10l6-4v12l-6-4',
  arrow:'M4 12h16m-6-6 6 6-6 6',down:'M4 6l6 6 4-4 7 9m-7 0h7v-7',up:'M4 18l6-6 4 4 7-9m-7 0h7v7',
  start:'M5 5v14M19 5 9 12l10 7Z',prev:'M5 6v12M18 5l-8 7 8 7',next:'M19 6v12M6 5l8 7-8 7',
  play:'M7 4.7 19 12 7 19.3Z',pause:'M6.5 5h3v14h-3zM14.5 5h3v14h-3z',
  loop:'M4 11V9q0-3 3-3h13m-3-3 3 3-3 3M20 13v2q0 3-3 3H4m3 3-3-3 3-3',
  search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15.5 15.5 21 21',
  zoom:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15.5 15.5 21 21M7 10h6M10 7v6',
  expand:'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5',
  shrink:'M9 4v5H4m11-5v5h5M9 20v-5H4m11 5v-5h5',
  out:'M6 18 18 6M7 6h11v11',sort:'M3 6h12M3 12h8M3 18h4M18 6v13m-4-4 4 4 4-4',
  forward:'m9 5 7 7-7 7',back:'m15 5-7 7 7 7',close:'M6 6l12 12M18 6 6 18',
  reset:'M4 4v6h6M4 10a8 8 0 1 1 .5 6',move:'M3 12h18M12 3v18M6 9l-3 3 3 3m12-6 3 3-3 3M9 6l3-3 3 3m-6 12 3 3 3-3',
  hand:'M6 12V6a1.6 1.6 0 0 1 3.2 0v5-7a1.6 1.6 0 0 1 3.2 0v7-6a1.6 1.6 0 0 1 3.2 0v7-4a1.6 1.6 0 0 1 3.2 0v7c0 8-9 9-12 4l-4-6a1.5 1.5 0 0 1 2-2l1.2 1Z'
};
function icon(name){
  const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),p=document.createElementNS(ns,'path');
  svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');
  p.setAttribute('d',icons[name]);p.setAttribute('stroke','currentColor');p.setAttribute('stroke-width','1.8');
  p.setAttribute('fill',['pause','play'].includes(name)?'currentColor':'none');
  p.setAttribute('stroke-linecap','round');p.setAttribute('stroke-linejoin','round');svg.append(p);
  return svg;
}
function glyph(id,name,caption){
  const b=$(id);b.replaceChildren(icon(name));b.title=caption;b.setAttribute('aria-label',caption);
}
for(const el of document.querySelectorAll('[data-icon],[data-help]')){
  if(!el.dataset.icon)el.classList.add('info');
  if(!el.textContent.trim()&&el.title)el.setAttribute('aria-label',el.title);
  el.prepend(icon(el.dataset.icon||'info'));
}
$('pose').append(icon('forward'));
const d=window.NAAC_REPORT,overlays=window.NAAC_OVERLAYS;
if(!d?.config?.playback||!overlays?.stride||!overlays.folder||d.contacts?.rows?.length!==d.config.playback.frames){
  $('busy').textContent='缺少或无法读取 ReviewData.js。请将报告目录完整解压后重新打开。';
  return;
}
function unpack(source){
  return source.rows.map((entries,frame)=>entries.map(
    ([code,before_area,after_area,before_gap,after_gap,priority])=>({
      ...source.legend[code],frame,before_area,after_area,before_gap,after_gap,priority
    })));
}
d.rows=unpack(d.contacts);
delete d.contacts;
const c=d.config,custom=c.range_mode==='CUSTOM';
const firstFrame=custom?c.repair_start:c.motion_start,lastFrame=custom?c.repair_end:c.end;
const outside=t=>custom&&t>0&&(t<firstFrame||t>lastFrame);
const H=custom?d.history.map(h=>({...h,...h.selected})):d.history,A=H[0],B=H[c.best];
const P=c.playback,n=P.frames,fps=P.fps,W=P.width,Ht=P.height,mid=W/(P.columns||2);
const imageName=t=>String(t).padStart(6,'0')+'.'+P.ext;
const imagePath=t=>P.frame_dir+'/'+imageName(t);
const player=$('video'),g=player.getContext('2d',{alpha:false});
player.width=W;player.height=Ht;
$('player').style.setProperty('--ratio',String(W/Ht));
const clamp=(x,a,b)=>Math.max(a,Math.min(b,x));
const frame=t=>'F'+t,fmt=x=>x==null?'—':Number(x).toLocaleString('en-US');
const fix=(x,n=2)=>x==null?'—':Number(x).toFixed(n);
const unit=(x,u,n=1)=>x==null?'—':fix(x,n)+' '+u;
const area=v=>v>0&&v<.01?'<0.01':fix(v,2);
const two=x=>String(x).padStart(2,'0');
const clock=t=>two(Math.floor(t/60))+':'+two(Math.floor(t%60));
const duration=s=>s==null?'—':s<60?fix(s,1)+' 秒':Math.floor(s/60)+' 分 '+two(Math.floor(s%60))+' 秒';
const span=(a,b)=>a===b?frame(a):frame(a)+'–'+frame(b);
const part=v=>String(v??'—').replaceAll(' / ','与');
const body=k=>c.controls?.[k]?.name||k;
const rank=r=>r.policy==='strict';
const scanOnly=c.iterations===0,compared=!!c.preview&&c.best>0;
const finalName=compared?'修复版':scanOnly?'仅检测':'沿用原动作';
if(!compared){
  document.body.classList.add('single');
  document.querySelector('nav [data-tab="motion"]').hidden=true;
  $('pose').hidden=true;
  $('category').querySelector('optgroup:last-child').disabled=true;
  player.setAttribute('aria-label','原动作回放');
  $('exportVideo').title='下载完整视频';
  $('exportVideo').removeAttribute('aria-haspopup');
  glyph('zoom','zoom','放大视图');
}
const gradeName=v=>v==='危险距离'?'危险近距':v;
const alertRow=r=>!r.static_near&&[r.before,r.after].some(v=>v==='穿模'||v==='危险距离');
const relevant=d.rows.map(row=>row.filter(rank).sort((a,b)=>
  Math.max(b.before_area,b.after_area)-Math.max(a.before_area,a.after_area)));
const folded=d.rows.slice(firstFrame,lastFrame+1).reduce((sum,row)=>sum+row.filter(e=>e.static_near).length,0);
const errUnit=c.projection_unit||'mm';
$('action').textContent=$('action').title=c.action;
$('nameA').title=c.action;$('nameB').textContent=finalName;$('nameB').title=c.preview||c.action;
let scoreRound=B;
$('legendB').hidden=!compared;
function scoreFor(h){
  scoreRound=h;
  const compare=h.step>0,change=$('change'),diff=h.cross.frames-A.cross.frames;
  $('scoreLabel').textContent=(h!==B?(compare?'第 '+h.step+' 轮':'原动作')+' ':'')+
    (custom?span(firstFrame,lastFrame)+' ':'')+'穿模帧';
  $('scoreNow').textContent=fmt(h.cross.frames);
  $('scoreOld').textContent=fmt(A.cross.frames);
  for(const id of ['scoreOld','scoreArrow'])$(id).hidden=!compare;
  change.hidden=!diff||!compare;
  if(!change.hidden){
    change.replaceChildren(icon(diff<0?'down':'up'),A.cross.frames?fix(Math.abs(diff/A.cross.frames)*100,1)+'%':fmt(diff)+' 帧');
    change.className='badge '+(diff<0?'good':'bad');
    change.setAttribute('aria-label',(diff<0?'减少':'增加')+fmt(Math.abs(diff))+' 帧');
  }
}
scoreFor(B);
$('frame').max=$('scrub').max=$('seek').max=n-1;
$('seek').style.width=Math.max(4.5,String(n-1).length+.5)+'ch';
$('until').textContent=clock(n/fps);
const dialog=$('dialog');
function popup(title){
  pause();
  $('dialogTitle').textContent=title;$('content').replaceChildren();
  const parent=document.fullscreenElement||document.body;
  if(dialog.parentNode!==parent)parent.append(dialog);
  if(!dialog.open)dialog.showModal();
  dialog.scrollTop=0;
  return $('content');
}
$('close').onclick=()=>dialog.close();
dialog.addEventListener('click',e=>{
  if(e.target!==dialog)return;
  const r=dialog.getBoundingClientRect();
  if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)dialog.close();
});
function pairs(parent,rows){
  const list=parent.tagName==='DL'?parent:node('dl');
  for(const [label,value] of rows){
    const line=node('div'),desc=node('dd');
    desc.append(value??'—');line.append(node('dt','',label),desc);list.append(line);
  }
  if(list!==parent)parent.append(list);
}
const help={
  about:['报告说明',
    ['报告内容',compared
      ?'本报告记录原动作与最终保留动作的全段复查结果，包含动作回放、碰撞明细、动作偏移与运行记录。请保留完整报告目录以便离线查看。'
      :'本报告记录当前动作的全段检测结果，包含动作回放、碰撞明细与运行记录。请保留完整报告目录以便离线查看。'],
    ['回放文件','完整视频保存在 '+P.video+'。网页按需读取 '+P.frame_dir+'/ 下的帧图和 '+overlays.folder+'/ 下的透视标记。统计数据保存在 ReviewData.js。'],
    ['视图说明',compared
      ?'「动作回放」提供左右同步预览与片段定位；「碰撞明细」列出各轮次与各部位组合的接触记录；「动作偏移」汇总关节位移、控制骨转角与画面投影变化；「运行记录」保留各轮统计、运行参数及导出文件。'
      :'「动作回放」提供原动作预览与片段定位；「碰撞明细」列出各部位组合的逐帧接触记录；「运行记录」保留全段统计、运行参数及导出文件。'],
    ['检测范围','检测对象为角色自身的皮肤表面（头颈、躯干、骨盆及四肢），覆盖从 F0 参考姿态至场景末帧的全部整数帧。统计结果反映上述表面在整数帧上的几何接触，不包含衣物表面与帧间插值时刻。'],
    ['求解器署名',document.querySelector('meta[name="author"]').content]],
  counts:['穿模帧统计',
    ['统计范围',custom
      ?'顶部摘要统计本次修正区间 '+span(firstFrame,lastFrame)+'。同一帧内出现多组重点相交时，均按 1 帧计入；修正区间以外的复查记录保留在「碰撞明细」中，标注为「修正范围外」。'
      :'顶部摘要统计 '+span(firstFrame,lastFrame)+' 区间。同一帧内出现多组重点相交时，均按 1 帧计入；F0 参考姿态及统计起帧之前的记录可在「碰撞明细」中查看。'],
    ['分类口径','重点穿模统计包含跨部位、腋下以及延伸出活动关节范围的相交。局部关节折叠、网格接缝、单一分区内部接触与 F0 参考姿态单列于「碰撞明细」。穿模帧数与危险近距帧数各自独立统计，同一帧的不同部位可同时计入两项。']],
  keys:['快捷键'],
  plot:['最大穿模面积',
    ['曲线含义','横轴对应从 F0 至场景末帧的完整时间轴，纵轴表示每帧所有重点接触中最大单个连通穿入片的面积（单位：cm²）。'+(compared?'灰线对应原动作，蓝线对应最终保留动作。':'曲线对应原动作的逐帧测量值。')+'点击或拖动曲线可定位至对应帧，悬停可查看该帧数值。'],
    ['纵轴缩放与面积估算','纵轴采用平方根比例缩放，以便在时间轴上同时分辨较小与较大的面积峰值。穿入面积按相交两侧中较大连通区域的表面采样结果估算；若某帧仅有表面交线而未形成封闭穿入区域，曲线数值为 0，该相交仍记录在「碰撞明细」中。']],
  queue:['复核片段',
    ['筛选与排序',(compared
      ?'列表将同一部位对或同一指标下连续命中的帧合并为片段。下拉菜单支持按修复结果、原动作穿模与动作偏移三类条件筛选；'
      :'列表将同一部位对下连续命中的帧合并为片段。下拉菜单支持按全部穿模、面积阈值与完全没入条件筛选；')+'右上角按钮可在按数值降序与按起始帧顺序之间切换。'],
    ...(compared?[['动作偏移阈值','动作偏移类别沿用「动作偏移」视图设定的位移与转角阈值，连续满足条件的帧自动合并为片段。']]:[]),
    ['定位与循环','点选条目后，播放器定位至该片段的代表帧'+(compared?'（穿模取面积最大帧，近距取间距最小帧，动作偏移取所选指标峰值帧）。':'（穿模取面积最大帧，近距取间距最小帧）。')+'开启循环播放后，播放区间会在片段首尾各扩展约 0.5 秒；手动跳转至循环区间之外时，循环状态自动解除。']],
  live:['当前帧',
    ['红色透视层','红色填充表示重点穿入区域在当前回放视角下的近似投影，红色线段表示皮肤表面的真实交线。该图层叠加于模型画面之上，被前景遮挡的穿入位置同样可见。局部关节折叠、分区内部与接缝接触不绘制于透视层中，保留在「碰撞明细」内。'],
    ['数值与显示范围','下方列表显示当前帧涉及重点穿模或未折叠危险近距的部位对。穿模项以 cm² 显示最大连通穿入面积（仅有交线而无封闭穿入面时显示为「相交」），未相交的接触以 mm 显示最小表面间距。观察区、局部接触、接缝、F0 参考姿态及已折叠的重复近距可在「查看明细」中查阅。']],
  contacts:['碰撞明细',
    ['轮次切换',H.length>1
      ?'默认显示最终保留轮次的实测结果，可切换查看原动作或任意中间轮次的全段复查数据，表中「变化」列始终相对于原动作计算。求解器尝试调整各部位的轮次编号记录在 Contacts.csv 中。点击任意条目可跳转至动作回放中的对应帧（回放画面固定对照原动作与最终版）。'
      :'表中列出全段复查的实测接触记录，点击任意条目可跳转至动作回放中的对应帧。'],
    ['只看待复核','勾选后仅保留所选轮次中仍存在穿模或危险近距的重点记录，过滤已达标、观察区、局部接触、接缝及未加重的重复近距；取消勾选可查看全部记录。'],
    ['区间合并','未输入帧号时，同一部位对在连续帧上属性相同的记录合并为一个区间。穿模区间以穿入面积最大帧为代表帧，近距区间以表面间距最小帧为代表帧，该行各列数值均取自此代表帧。输入帧号后切换为该帧的逐条明细。'],
    ['接触分级','表面相交或一个分区完全没入另一分区时记为「穿模」；表面未相交但法向相对且最小间距小于 2 mm 时记为「危险近距」；间距在 2 至 5 mm 之间记为「观察」。「无命中」表示在 5 mm 搜索半径与朝向规则内未检出接触，对应间距留空。'],
    ['基准与近距','求解器会跳过 F0 已相交的三角面组合。相同三角面的近距若未缩小，归入「重复近距」。新增的分区内部自交和加重的初始相交只在「网格警告」中提醒。'],
    ['解剖图距','人体解剖有向图以躯干为起点连接头颈与四肢各段（躯干直接指向头颈、上臂、前臂与大腿）。两部位的图距为从最近共同上游节点到两者的最短有向步数之和，例如躯干与上臂为 1，左右前臂为 2，双手之间为 4。图距大于 2 的跨部位接触优先级更高；相邻部位是否归为局部关节折叠，另依据实际关节活动与接触位置判定。']],
  motion:['动作偏移',
    ['筛选范围与阈值','对比 '+span(firstFrame,lastFrame)+' 区间内原动作与最终保留动作的姿态差异。默认筛选最大关节位移不小于 5 cm 或最大控制骨局部转角不小于 30° 的帧，达到阈值的数值以蓝色标示。两项阈值可分别开关，全部取消后显示区间内所有帧；当前筛选条件同步应用于「动作回放」中的动作偏移片段。'],
    ['区间合并与明细','默认将连续满足条件的帧合并为区间，以当前所选指标数值最大的帧作为代表帧，该行其余列均取自同一帧；取消勾选「合并连续帧」可切换为逐帧列表。点击任意行可定位至动作回放中的对应帧，点击行内信息按钮可展开该帧各关节与控制骨的详细数值。'],
    ['位移与转角','关节位移为求值后关节中心在世界空间中的三维位置偏移量；骨骼转角为同一控制骨在两版动作之间的局部旋转差。同一帧内，位移最大的关节与转角最大的控制骨可能分属不同部位。'],
    ['位移变化与急变','位移变化为修正位移在相邻帧间的一阶差分（mm/帧），位移急变为其二阶差分（mm/帧²），分别反映修复位移的帧间变化率与突跳幅度。'],
    ['投影偏移','手腕投影偏移记录左右手腕在视图平面内的位置偏移量；双腕相对变化与双手相对变化分别比较左右腕连线向量及双手指骨中心连线向量（无指骨时改用手部网格中心）的变化量，用于反映双手间距及左右相对关系的改变。指定参考相机时以像素（px）计量，未指定相机时以正面正交视图毫米（mm）计量；目标点位于相机后方而无有效投影时留空。']],
  rounds:['各轮结果',
    ['采用规则',scanOnly
      ?'本次运行仅执行原动作的全段检测，未生成修复版动作。点击表中的「原动作」可切换查看对应的碰撞明细。'
      :'最终结果采用最后一轮完成全段复查的动作。达到迭代轮次上限，或当前轮次已无符合约束的可继续修正部位时，迭代结束。点击表中的轮次名称可切换查看该轮的碰撞明细。'],
    ['耗时说明','采样与复查支持流式并行执行，两列耗时存在时间重叠；复查耗时已扣除等待采样帧的时长。每行的「下轮求解与读写」对应基于该轮结果生成下一轮候选动作的用时。右上角显示的'+(scanOnly?'检测用时':'检测与修复用时')+'为实际经过的墙钟时间，不含随后的回放渲染与报告打包。'],
    ['统计范围','表中接触数量统计 '+span(firstFrame,lastFrame)+' 区间，各阶段耗时覆盖 F0 至场景末帧的全段求值。危险近距帧按原始测量统计（含已折叠的重复近距）；远端穿模帧指解剖图距大于 2 的重点相交；新增穿模帧均相对原动作计算，包含由无命中、观察区或危险近距转为穿模的帧。']],
  options:['运行参数',
    ['范围与轮次','每轮复查均覆盖从 F0 参考姿态至场景末帧的全部整数帧。修正范围决定允许写入骨骼修正的区间；统计起帧仅控制整段数据的分段统计起点，不影响实际复查范围。迭代轮次为最大求解轮数上限，无继续修正空间时会提前结束。'],
    ['偏离约束与投影权重','偏离约束限制各轮修复相对原动作累计产生的骨骼旋转与三维位移幅度，设为 0 时仅约束单轮增量。投影权重控制求解时对关节投影位置及双手相对关系的保持力度，设为 0 时关闭投影引导。参考相机仅决定投影引导所使用的视图平面，视野之外的部位仍接受全身碰撞检测。'],
    ['采样间距','穿入面积估算时在交线及穿入表面上使用的采样步长（单位：mm），用于计算连通穿入片的面积。']],
  flow:['接触变化',
    ['计数单位','各项指标以「帧 × 重点部位对」为单位统计 '+span(firstFrame,lastFrame)+' 区间：同一帧内，同一对部位记为 1 组；若同一对部位在连续 10 帧内均发生接触，则计为 10 组。计数基于原始测量结果，包含已折叠的重复近距。'],
    ['状态说明','「已达标」指原动作中的穿模或危险近距在最终版中转为观察区或无命中；「穿模转为危险近距」指原穿模表面已分离但最小间距仍小于 2 mm 的记录；「缺少可用控制骨」指涉及部位缺少可编辑的肢体控制通道；「未尝试修复」指求解器在对应帧未对该部位组合生成直接修正请求。']],
  playback:['动作与回放',
    ['回放视角与操作',(compared
      ?'对比回放采用基于 F0 解剖朝向生成的正面全身视图，左右两栏共享相同的构图与缩放比例，独立于求解阶段指定的参考相机。'
      :'回放画面采用基于 F0 解剖朝向生成的正面全身视图。')+'在画面上滚动鼠标滚轮可'+(compared?'同步':'')+'缩放，放大后按住拖动可平移视图，双击画面可恢复完整视图。'],
    [compared?'动作存档与重建':'动作存档',compared
      ?'报告目录中的 Actions.blend 归档了原动作与保留动作，可在 Blender 中通过「文件 → 追加 → Actions.blend → Action」导入至结构匹配的骨架。如需依据数值修正量重新生成动作副本，将 Action.json 与 Repair.npz 保留在同一目录，在目标骨架上启用原动作后，于侧栏「NAAC-Plugin → 工具」中执行「从报告重建」。'
      :'报告目录中的 Actions.blend 归档了本次检测的原动作，可在 Blender 中通过「文件 → 追加 → Actions.blend → Action」导入至结构匹配的骨架。']]
};
for(const b of document.querySelectorAll('[data-help]'))b.onclick=()=>{
  const [title,...sections]=help[b.dataset.help],content=popup(title);
  if(b.dataset.help==='counts'){
    const countView=read=>scoreRound.step?fmt(read(A))+' → '+fmt(read(scoreRound)):fmt(read(A));
    pairs(content,[
      ['重点穿模帧',countView(h=>h.cross.frames)],
      ['远端穿模帧',countView(h=>h.far_cross.frames)],
      ['危险近距帧',countView(h=>h.danger.frames)],
      ['穿模面积 ≥ 50 cm² 的帧',countView(h=>h.area_bands.find(e=>e.cm2===50).frames)],
      ['最大单片面积',countView(h=>Number(fix(h.largest_cm2,2)))+' cm²']
    ]);
  }
  for(const [heading,copy] of sections)content.append(node('h3','',heading),node('p','',copy));
  if(b.dataset.help==='about')content.append($('viewerLicense').content.cloneNode(true));
  if(b.dataset.help==='keys')pairs(content,[
    ['播放或暂停','空格'],['上一帧与下一帧','←   →'],['前后跳 10 帧','Shift + ←   →'],
    ['第一帧与末帧','Home   End'],['红色透视','H'],['循环片段','L'],[compared?'同步缩放':'缩放画面','滚轮'],['平移画面','拖动'],['恢复全身','双击']
  ].map(([k,v])=>[k,node('kbd','',v)]));
};
$('files').onclick=()=>{
  const content=popup('下载');
  if(compared){
    const exportButton=node('button','ghost','导出对比视频');
    exportButton.prepend(icon('video'));exportButton.onclick=()=>openVideoExport();
    content.append(exportButton);
  }
  function section(title,files){
    const available=files.filter(([name,url,has=true])=>has);
    if(!available.length)return;
    content.append(node('h3','',title));
    for(const [name,url] of available){
      const a=node('a');a.href=url;a.download=url.split('/').pop();
      a.append(icon('download'),name,node('small','',url));content.append(a);
    }
  }
  section('回放',[['完整视频（无标记）',P.video],['当前帧图片',imagePath(shown<0?time:shown)]]);
  section('动作',[['动作库','Actions.blend',!!c.archive],['修复数据','Repair.npz',compared],['动作信息','Action.json']]);
  section('蒙皮',[['覆盖与候选材质','Surface.json',!!c.coverage]]);
  section('保护帧',[['求值偏差','ProtectedDrift.csv',H.some(h=>h.protected_drift)]]);
    section('碰撞',[['初始相交位置','InitialCrossings.csv'],['动作警告','SelfWarnings.csv'],['剩余风险','Remaining.csv'],['新增与加重','Regressions.csv'],['全部区间','Intervals.csv'],['逐帧接触','Contacts.csv'],['各轮变化','IterationChanges.csv']]);
  section('改动幅度',[['关键帧','Keys.csv'],['峰值摘要','Review.csv'],['逐帧偏移','Motion.csv'],['关节明细','Motion.json'],['投影偏移','Projection.csv'],['屈肘补偿','Elbows.csv',!!c.elbow_review],['暂缓修正','Deferred.csv',!!c.deferred_ik]]);
  section('运行数据',[['迭代记录','Iterations.csv'],['采样耗时','Timing.csv'],['完整数据','Report.json'],['报告说明','README.md'],['求解器署名','Credits.txt']]);
};
$('handInfo').onclick=()=>{
  const content=popup('手指与手腕'),f=c.fingers;
  if(!f?.curves){content.append(node('p','','原动作中未检出可核对的独立手指曲线。'));return}
  pairs(content,[['手指关键帧与手柄',f.unchanged?'一致':'存在差异'],['手指骨骼',fmt(f.controls)],['曲线',fmt(f.curves)],['关键帧',fmt(f.keys)],
    ['左腕最大转角',unit(f.max_wrist_deg?.L,'°')],['右腕最大转角',unit(f.max_wrist_deg?.R,'°')]]);
  content.append(node('p','','此项仅核对 MMD 手指骨骼的局部动作曲线与手柄数据。手臂与手腕的旋转会改变整只手在世界空间中的位置与朝向，但不改变手指自身的局部曲线。'));
};
$('pose').onclick=()=>{
  const t=shown<0?time:shown,p=d.screen_delta[t],w=d.trace[t];
  pairs(popup(frame(t)+' 手腕与投影偏移'),[
    ['左腕位移',unit(w?.[0],'mm')],['右腕位移',unit(w?.[1],'mm')],
    ['左腕投影偏移',unit(p?.[0],errUnit)],['右腕投影偏移',unit(p?.[1],errUnit)],
    ['双腕相对变化',unit(p?.[2],errUnit)],['双手相对变化',unit(p?.[3],errUnit)]]);
};

// Paired images and both overlay layers always use the same frame index.
let tab='watch',time=0,shown=-1,playing=false,speed=1,origin=0,offset=0,tickId=0;
let series=[],selected=null,chronological=false,scale=1,dx=0,dy=0,drag=null,red=true;
let looping=false,currentButton=null,hover=null;
let warningFocus=null;
const clipsAt=new Map();
let highlighted=[];
function highlightFrame(t){
  const next=clipsAt.get(t)||[];
  for(const b of highlighted)if(!next.includes(b))b.classList.remove('playing');
  for(const b of next)if(!highlighted.includes(b))b.classList.add('playing');
  highlighted=next;
}
const cache=new Map();
const blocks=new Map();
// Classic scripts can read relative files on a local drive without a server.
// Keep only the current block and its neighbours, even during long playback.
function overlayFor(t){
 const first=t-t%overlays.stride;
 let pending=blocks.get(first);
 if(pending)blocks.delete(first);
 else pending=new Promise((resolve,reject)=>{
   const script=node('script'),path=overlays.folder+'/'+String(first).padStart(6,'0')+'.js';
   const done=()=>{
     script.remove();
     const rows=script.naac;
     if(Array.isArray(rows)&&rows.length===Math.min(n-first,overlays.stride)&&
        rows.every(row=>Array.isArray(row)&&row.length>=(compared?4:2)))resolve(rows);
     else reject(Error('无法读取透视标记 '+path));
   };
   script.onload=script.onerror=done;
   script.src=path;
   document.head.append(script);
 });
 blocks.set(first,pending);
 if(blocks.size>3)blocks.delete(blocks.keys().next().value);
 return pending.then(rows=>rows[t-first]);
}
function requestOverlay(t,item){
 if(!red||item.overlay||item.loading||item.overlayError)return;
 item.loading=true;
 overlayFor(t).then(row=>{item.overlay=row},err=>{item.overlayError=err.message}).then(()=>{
   item.loading=false;
   if(cache.get(t)===item&&t===shown&&red)paint(t);
 });
}
function pathFor(encoded,step){
 if(!encoded)return null;
 const s=atob(encoded),path=new Path2D();
 const v=i=>(s.charCodeAt(i)+256*s.charCodeAt(i+1))/16;
 for(let i=0;i<s.length;i+=step){
  path.moveTo(v(i),v(i+2));path.lineTo(v(i+4),v(i+6));
  if(step===12){path.lineTo(v(i+8),v(i+10));path.closePath()}
 }
 return path;
}
function load(t){
 if(t<0||t>=n)return;
 if(cache.has(t)){
   const item=cache.get(t);
   requestOverlay(t,item);return item;
 }
 const item={img:new Image(),ready:false,paths:null};
 cache.set(t,item);
 item.img.decoding='async';
 item.img.onload=()=>{
   item.ready=true;
   if(t===time&&cache.get(t)===item)present(t);
 };
 item.img.onerror=()=>{item.failed=true;if(t===time&&cache.get(t)===item)missingFrame(t)};
 item.img.src=imagePath(t);
 requestOverlay(t,item);
 return item;
}
function missingFrame(t){
 pause();$('busy').hidden=false;
 $('busy').textContent='无法读取 '+imagePath(t)+'，请确认帧图文件夹与报告在同一目录。';
}
function resident(t){
 const count=playing?8:4;
 for(const k of cache.keys())if(k<t-3||k>t+count+1)cache.delete(k);
 const item=load(t);
 if(item.ready)present(t);
 else if(item.failed)missingFrame(t);
 for(let k=1;k<=count;k++)load(t+k);
 if(!playing){load(t-1);load(t-2)}
}
function paint(t){
 const item=cache.get(t);if(!item||!item.ready)return;
 requestOverlay(t,item);
 const note=$('overlayNote');
 note.hidden=!red||!!item.overlay;
 if(!note.hidden)note.textContent=item.overlayError||'载入透视标记…';
 drawFrame(g,t,item,red&&!!item.overlay,scale,dx,dy);
}
function drawFrame(g,t,item,red,scale=1,dx=0,dy=0){
 if(!compared&&P.columns!==1){
   g.save();
   g.drawImage(item.img,0,0,1,Ht,0,0,W,Ht);
   g.translate(mid/2,0);
 }else if(compared&&scale===1)g.drawImage(item.img,0,0);
 if(red&&!item.paths)item.paths=item.overlay.map((p,i)=>pathFor(p,i%2===0?12:8));
 for(let j=0;j<(compared?2:1);j++){
  const x=j*mid,cx=x+mid/2,cy=Ht/2;
  g.save();g.beginPath();g.rect(x,0,mid,Ht);g.clip();
  g.translate(cx+dx,cy+dy);g.scale(scale,scale);g.translate(-cx,-cy);
  if(P.columns===1)g.drawImage(item.img,0,0);
  else if(!compared)g.drawImage(item.img,0,0,mid-2,Ht,0,0,mid-2,Ht);
  else if(scale!==1)g.drawImage(item.img,0,0);
  if(red){
   const fill=item.paths[j*2],line=item.paths[j*2+1];
   if(fill){g.fillStyle='rgba(255,41,60,.78)';g.fill(fill)}
   if(line){
    g.lineJoin='round';g.lineCap='round';
    g.strokeStyle='rgba(124,6,23,.94)';g.lineWidth=3.1/Math.sqrt(scale);g.stroke(line);
    g.strokeStyle='#ff7065';g.lineWidth=1.55/Math.sqrt(scale);g.stroke(line)
   }
  }
   if(g.canvas===player&&warningFocus?.frame===t&&
      (t===0||!compared||j===Number(!!warningFocus.step))){
     const [px,py]=warningFocus.screen;
     g.translate(x+px,py);g.scale(1/scale,1/scale);
     g.beginPath();g.arc(0,0,18,0,Math.PI*2);
     g.lineWidth=7;g.strokeStyle='#522a0c';g.stroke();
     g.lineWidth=4;g.strokeStyle='#ffb42e';g.stroke();
     g.fillStyle='#ffb42e';g.beginPath();g.arc(0,0,3,0,Math.PI*2);g.fill();
   }
   g.restore()
 }
 if(!compared&&P.columns!==1)g.restore();
 if(compared){g.fillStyle='rgba(0,0,0,.35)';g.fillRect(mid-1,0,2,Ht)}
}
function value(e,k){
  const grade=e[k],m=e[k+'_area'],gap=e[k+'_gap'];
  if(grade==='穿模')return m>0?area(m)+' cm²':'相交';
  if(grade==='无命中')return '—';
  return unit(gap,'mm',gap!=null&&gap<.1?3:2);
}
const tone=grade=>grade==='穿模'?'cross':grade==='危险距离'?'near':'';
const tableHeader=headings=>{
  const row=node('tr');
  for(const name of headings)row.append(node('th','',name));
  return row;
};
const liveTable=node('table'),liveBody=node('tbody'),emptyFrame=node('div','empty','无重点穿模或危险近距');
const liveHead=node('thead');liveHead.append(tableHeader(['部位','原动作',finalName]));
liveTable.append(liveHead,liveBody);$('live').append(liveTable,emptyFrame);
function liveRows(t){
  const rows=relevant[t].filter(alertRow);
  $('liveCount').textContent=rows.length;
  $('liveCount').hidden=!rows.length;
  liveTable.hidden=!rows.length;emptyFrame.hidden=!!rows.length;
  liveBody.replaceChildren();
  for(const r of rows){
    const row=liveBody.insertRow();
    row.insertCell().textContent=part(r.name);
    for(const k of ['before','after']){
      const cell=row.insertCell();cell.textContent=value(r,k);cell.className=tone(r[k]);
      cell.title=gradeName(r[k]);
    }
  }
}
function present(t){
  if(t!==time||!cache.get(t)?.ready)return;
  shown=t;paint(t);$('busy').hidden=true;
  if(document.activeElement!==$('seek'))$('seek').value=t;
  $('scrub').value=t;$('scrub').setAttribute('aria-valuetext',frame(t));
  $('clock').textContent=clock(t/fps);
  $('now').textContent='当前帧  '+frame(t)+(outside(t)?' · 仅复查':'');
  $('traceA').textContent=area(d.plot[t][0])+' cm²';
  $('traceB').textContent=area(d.plot[t][1])+' cm²';
  liveRows(t);highlightFrame(t);draw();
}
function jump(t){
  time=clamp(Math.round(Number(t)||0),0,n-1);
  if(warningFocus&&warningFocus.frame!==time)warningFocus=null;
  resident(time)
}
function pause(){
  if(!playing)return;
  playing=false;cancelAnimationFrame(tickId);glyph('play','play','播放');
}
function range(){return looping&&selected?[selected.lo,selected.hi]:[0,n-1]}
function updateLoop(value){
  looping=value;
  $('loop').setAttribute('aria-pressed',String(looping));
  const rangeName=selected?span(selected.lo,selected.hi):'全段';
  $('loop').title=looping?'关闭循环':'循环播放 '+rangeName;
  $('loop').setAttribute('aria-label',$('loop').title);
  draw();
}
function seek(t,keep=false){
  pause();
  if(!keep&&looping&&(t<range()[0]||t>range()[1]))updateLoop(false);
  jump(t);
}
function restart(){origin=performance.now();offset=time}
function tick(now){
  if(!playing)return;
  const [lo,hi]=range(),count=hi-lo+1;
  let t=offset+Math.floor(Math.max(0,now-origin)*fps*speed/1000);
  if(t>hi){
    if(!looping){jump(hi);pause();return}
    t=lo+((t-lo)%count);
  }
  if(t!==time)jump(t);
  if(playing)tickId=requestAnimationFrame(tick);
}
function play(){
  if(playing){pause();return}
  const [a,b]=range();
  if(time>=b||time<a)jump(a);
  playing=true;glyph('play','pause','暂停');restart();resident(time);
  if(playing)tickId=requestAnimationFrame(tick);
}
function toggleRed(){
  red=!red;$('red').setAttribute('aria-pressed',String(red));paint(shown);
}
function setZoom(z,x=0,y=0){
 const prev=scale;scale=clamp(z,1,4);
 dx=x-(x-dx)*scale/prev;dy=y-(y-dy)*scale/prev;
 dx=clamp(dx,-mid*(scale-1)/2,mid*(scale-1)/2);
 dy=clamp(dy,-Ht*(scale-1)/2,Ht*(scale-1)/2);
 $('zoom').title=scale>1?'已放大 '+fix(scale,1)+' 倍，点击复位':(compared?'同步放大':'放大视图');
 $('zoom').setAttribute('aria-pressed',String(scale>1));
 player.classList.toggle('zoomed',scale>1);paint(shown)
}
player.onwheel=e=>{
 e.preventDefault();const rect=player.getBoundingClientRect();
 const pos=(e.clientX-rect.left)*W/rect.width;
 const x=compared?pos%mid-mid/2:clamp(pos-W/2,-mid/2,mid/2),y=(e.clientY-rect.top)*Ht/rect.height-Ht/2;
 setZoom(scale*Math.exp(-e.deltaY*.0017),x,y)
};
player.onpointerdown=e=>{if(scale>1){drag=[e.clientX,e.clientY,dx,dy];player.setPointerCapture(e.pointerId);player.classList.add('drag')}};
player.onpointermove=e=>{
 if(!drag)return;
 const s=W/player.clientWidth;dx=drag[2]+(e.clientX-drag[0])*s;dy=drag[3]+(e.clientY-drag[1])*s;
 setZoom(scale)
};
player.onpointerup=player.onpointercancel=()=>{drag=null;player.classList.remove('drag')};
player.ondblclick=()=>setZoom(1);
$('zoom').onclick=()=>setZoom(scale>1?1:2);

$('red').onclick=toggleRed;
$('rate').onchange=()=>{speed=+$('rate').value;restart();$('rate').blur()};
$('start').onclick=()=>{pause();updateLoop(false);jump(0);play()};
$('prev').onclick=()=>seek(time-1);$('next').onclick=()=>seek(time+1);
$('play').onclick=play;
$('seek').onfocus=()=>{pause();$('seek').select()};
$('seek').onchange=e=>{
  if(e.target.value!=='')seek(+e.target.value);
  e.target.value=time;
};
$('seek').onkeydown=e=>{if(e.key==='Enter')e.target.blur();if(e.key==='Escape'){e.target.value=time;e.target.blur()}};
$('seek').onblur=e=>{e.target.value=time};
$('loop').onclick=()=>{
  updateLoop(!looping);
  if(looping&&selected)jump(selected.lo);
  restart();
};
if(!document.fullscreenEnabled)$('expand').hidden=true;
$('expand').onclick=async()=>{
  try{
    if(document.fullscreenElement)await document.exitFullscreen();
    else await $('player').requestFullscreen();
  }catch{glyph('expand','expand','当前窗口无法全屏')}
};
document.addEventListener('fullscreenchange',()=>{
  if(document.fullscreenElement)glyph('expand','shrink','退出全屏');
  else glyph('expand','expand','全屏');
});
document.addEventListener('visibilitychange',()=>{if(document.hidden)pause()});
document.addEventListener('keydown',e=>{
  if(tab!=='watch'||dialog.open||e.ctrlKey||e.metaKey||e.altKey||
    ['TEXTAREA','SELECT'].includes(e.target.tagName)||(e.target.tagName==='INPUT'&&e.target.type!=='range'))return;
  if(e.code==='Space'){
    if(e.target.matches('button:focus-visible')&&e.target!==$('play')&&e.target.dataset.clip==null)return;
    if(!e.repeat)play();
  }else if(e.key==='ArrowRight'||e.key==='ArrowLeft')seek(time+(e.key==='ArrowRight'?1:-1)*(e.shiftKey?10:1));
  else if(e.code==='KeyH'){if(!e.repeat)toggleRed()}
  else if(e.code==='KeyL'){if(!e.repeat)$('loop').click()}
  else if(e.key==='Home')seek(0);
  else if(e.key==='End')seek(n-1);
  else return;
  e.preventDefault();
});
function selectRange(first,last,peak,button=null){
  const pad=Math.max(1,Math.round(fps*.5));
  selected={lo:Math.max(0,first-pad),hi:Math.min(n-1,last+pad),first,last,peak};
  if(currentButton){currentButton.classList.remove('chosen');currentButton.removeAttribute('aria-current')}
  currentButton=button;
  if(button){button.classList.add('chosen');button.setAttribute('aria-current','true')}
  updateLoop(looping);seek(peak,true);
}
function fromTable(row){
  if(row.motion&&$('category').value!==row.motion){
    $('category').value=row.motion;
    motionQueueDirty=true;
  }
  showTab('watch');
  const button=row.motion?clipsAt.get(row.frame)?.[0]:null;
  selectRange(row.first??row.frame,row.last??row.frame,row.frame,button);
  if(button)$('series').scrollTop=Math.max(0,button.offsetTop-$('series').firstElementChild.offsetTop-10);
  window.scrollTo({top:0,behavior:'instant'});
}

const motionNames={mm:'关节位移',angle:'骨骼转角',accel:'位移急变',wrists:'手腕投影',pair:'双腕相对变化',palms:'双手相对变化'};
const isMove=k=>k in motionNames;
const measureName=(v,k)=>k==='mm'?v.joint:k==='angle'?v.control:v.accel_joint;
const isProjected=type=>['wrists','pair','palms'].includes(type);
const motionFrames=d.motion_frames.filter(p=>p.frame>=firstFrame&&p.frame<=lastFrame);
let minCM=null,minDegrees=null,motionMatches=[],motionQueueDirty=false;
// Millimetre measurements carry four decimal places. Convert to cm without
// rounding the user's threshold or testing the display's two-decimal value.
const meetsMove=mm=>minCM!==null&&Math.round(mm*1e4)/1e5>=minCM;
const meetsTurn=deg=>minDegrees!==null&&deg>=minDegrees;
function motionEvent(p,type){
  const t=p.frame;
  if(!isProjected(type))return {
    name:body(measureName(p,type)),first:t,last:t,t,score:p[type],p,
    note:unit(p[type],type==='angle'?'°':type==='mm'?'mm':'mm/帧²')
  };
  const projection=d.screen_delta[t];
  const [l,r,pair,palms]=projection;
  const score=type==='palms'?palms:type==='pair'?pair:l==null?r:r==null?l:Math.max(l,r);
  const name=type!=='wrists'||score==null?motionNames[type]:l===score?'左腕投影':'右腕投影';
  // A missing projection is not a zero. Keep the frame, ordered after valid values.
  return {first:t,last:t,t,p,projection,name,score:score??-1,note:unit(score,errUnit)};
}
function motionEvents(type,merge=true){
  const events=[];
  for(const p of motionMatches){
    const next=motionEvent(p,type),last=events[events.length-1];
    if(!merge||!last||last.last+1!==p.frame)events.push(next);
    else if(next.score>last.score)events[events.length-1]={...next,first:last.first};
    else last.last=p.frame;
  }
  return events;
}
function matches(r,type){
  if(r.static_near)return false;
  switch(type){
    case 'left':return r.after==='穿模';
    case 'fresh':return r.after==='穿模'&&r.before!=='穿模';
    case 'far':return r.distance>2&&r.after==='穿模';
    case 'regress':return ['new','worse'].includes(r.result);
    case 'danger':return r.after==='危险距离';
    case 'resolved':return r.result==='resolved';
    case 'inside':return r.before_kind==='contained'||r.after_kind==='contained';
    case 'before':return r.before==='穿模';
    default:return r.before_area>=Number(type);
  }
}
function contactEvents(type){
  const result=[],active=new Map();
  const before=type==='before'||type==='resolved'||Number(type)>0;
  for(let t=firstFrame;t<=lastFrame;t++){
    for(const r of relevant[t]){
      if(!matches(r,type))continue;
      const partKey=r.pair.join(':'),which=type==='inside'&&r.before_kind==='contained'?'before':before?'before':'after';
      const gap=r[which+'_gap'];
      const score=r[which]==='穿模'?1+r[which+'_area']:(2-(gap??2))/2;
      let item=active.get(partKey);
      if(!item||item.last!==t-1){
        item={name:part(r.name),first:t,score:-Infinity};active.set(partKey,item);result.push(item);
      }
      item.last=t;
      if(score>item.score)Object.assign(item,{t,score,r,note:value(r,which)});
    }
  }
  return result;
}
function refreshSeries(first=true){
  const type=$('category').value;
  if(first||(motionQueueDirty&&isMove(type))){
    series=isMove(type)?motionEvents(type):contactEvents(type);
    motionQueueDirty=false;
  }
  series.sort((a,b)=>chronological?a.first-b.first:b.score-a.score||a.first-b.first);
  const container=$('series'),frag=document.createDocumentFragment();
  $('qty').textContent=fmt(series.length);
  const active=first?series[0]:series.find(item=>item.first===selected?.first&&item.t===selected?.peak);
  currentButton=null;clipsAt.clear();highlighted=[];
  series.forEach((item,i)=>{
    const b=node('button'),name=node('span','target',item.name),metric=node('output','',item.note);
    name.append(node('small','',span(item.first,item.last)));
    b.dataset.clip=i;b.title='定位到 '+frame(item.t);
    for(let t=item.first;t<=item.last;t++){
      if(!clipsAt.has(t))clipsAt.set(t,[]);
      clipsAt.get(t).push(b);
    }
    const r=item.r;
    if(r){
      const flag=r.after==='穿模'&&r.before!=='穿模'?'新增穿模':d.outcome[r.result];
      const label=compared?(flag==='已达标'?'已消除风险':flag):d.kinds[r.kind];
      metric.append(node('span','type'+(compared&&['new','worse'].includes(r.result)?' alert':''),label));
      b.title+='  原动作 '+value(r,'before')+(compared?'  '+finalName+' '+value(r,'after'):'');
    }
    b.append(name,metric);b.onclick=()=>selectRange(item.first,item.last,item.t,b);
    if(item===active){
      currentButton=b;b.classList.add('chosen');b.setAttribute('aria-current','true');
    }
    frag.append(b);
  });
  if(!series.length)frag.append(node('p','empty','没有符合条件的片段'));
  container.replaceChildren(frag);container.scrollTop=0;
  if(shown>=0)highlightFrame(shown);
  if(first){
    if(active)selectRange(active.first,active.last,active.t,currentButton);
    else{selected=null;updateLoop(false);seek(firstFrame)}
  }else if(currentButton){
    container.scrollTop=Math.max(0,currentButton.offsetTop-container.firstElementChild.offsetTop-10);
  }
}
$('category').onchange=()=>{refreshSeries();$('category').blur()};
$('order').onclick=()=>{
  chronological=!chronological;
  glyph('order','sort',chronological?'切换为按幅度排序':'切换为按时间排序');
  $('order').setAttribute('aria-pressed',String(chronological));refreshSeries(false);
};
const plot=$('plot'),chart=document.createElement('canvas');
const peak=d.plot.reduce((v,ab)=>Math.max(v,ab[0],ab[1]),.01);
const color=key=>getComputedStyle(document.documentElement).getPropertyValue('--'+key).trim();
let colors={};
function prepareChart(){
  const res=Math.min(2,window.devicePixelRatio||1),w=Math.round(plot.clientWidth*res),h=Math.round(plot.clientHeight*res);
  if(!w||!h)return;
  chart.width=plot.width=w;chart.height=plot.height=h;
  const ctx=chart.getContext('2d'),step=(w-2)/Math.max(n-1,1);
  colors={cursor:color('ink'),shade:color('blue'),hover:color('soft')};
  ctx.fillStyle=color('hover');ctx.fillRect(0,0,firstFrame*step,h);
  if(lastFrame<n-1)ctx.fillRect((lastFrame+1)*step,0,w,h);
  if(custom){
    ctx.fillStyle=color('blue');ctx.globalAlpha=.13;
    ctx.fillRect(firstFrame*step,0,Math.max(2*res,(lastFrame+1-firstFrame)*step),h);
    ctx.globalAlpha=1;
  }
  ctx.fillStyle=color('line');
  for(let i=0;i<4;i++)ctx.fillRect(0,Math.round(i*(h-7*res)/3+4*res),w,res*.7);
  for(const side of compared?[0,1]:[0]){
    const ink=color(side?'chart-b':'chart-a');
    ctx.strokeStyle=ctx.fillStyle=ink;
    // Retain sharp one-frame peaks even on a short timeline.
    const columns=new Float32Array(w);
    d.plot.forEach((ab,t)=>{
      const x=Math.round(t*step);columns[x]=Math.max(columns[x],ab[side]);
    });
    ctx.beginPath();
    if(step>1){
      d.plot.forEach((ab,t)=>ctx.lineTo(t*step,(h-7*res)*(1-Math.sqrt(ab[side]/peak))+4*res));
    }else{
      columns.forEach((v,x)=>ctx.lineTo(x,(h-7*res)*(1-Math.sqrt(v/peak))+4*res));
    }
    ctx.lineWidth=1.2*res;ctx.lineJoin='round';ctx.stroke();
    ctx.lineTo(w,h-3*res);ctx.lineTo(0,h-3*res);ctx.closePath();
    ctx.globalAlpha=.11;ctx.fill();ctx.globalAlpha=1;
  }
  draw();
}
function draw(){
  if(!plot.width||!chart.width||!colors.cursor)return;
  const ctx=plot.getContext('2d'),w=plot.width,h=plot.height,step=(w-2)/Math.max(1,n-1);
  const res=w/(plot.clientWidth||w);
  ctx.clearRect(0,0,w,h);ctx.drawImage(chart,0,0);
  if(looping&&selected){
    ctx.fillStyle=colors.shade;ctx.globalAlpha=.12;
    ctx.fillRect(selected.lo*step,0,(selected.hi+1-selected.lo)*step,h);
    ctx.globalAlpha=1;
  }
  if(hover!=null){ctx.fillStyle=colors.hover;ctx.fillRect(hover*step,0,res,h)}
  const x=Math.min(w-res,(shown>=0?shown:time)*step);
  ctx.fillStyle=colors.cursor;ctx.fillRect(x,0,1.4*res,h);
  ctx.beginPath();ctx.arc(x+.7*res,3*res,3*res,0,Math.PI*2);ctx.fill();
}
$('scrub').oninput=e=>seek(+e.target.value);
$('scrub').onpointermove=e=>{
  const rect=plot.getBoundingClientRect(),local=clamp(e.clientX-rect.left,0,rect.width);
  hover=clamp(Math.round(local/rect.width*(n-1)),0,n-1);
  const [a,b]=d.plot[hover],tip=$('tip');
  tip.textContent=frame(hover)+'    '+area(a)+(compared?' → '+area(b):'')+' cm²';
  tip.hidden=false;
  const width=tip.offsetWidth/2;tip.style.left=clamp(local,width,rect.width-width)+'px';draw();
};
$('scrub').onpointerleave=$('scrub').onpointercancel=()=>{hover=null;$('tip').hidden=true;draw()};
new ResizeObserver(prepareChart).observe(plot);
$('theme').onclick=()=>{
  const root=document.documentElement,dark=root.dataset.theme!=='dark';
  root.dataset.theme=dark?'dark':'light';
  glyph('theme',dark?'sun':'moon',dark?'切换浅色模式':'切换深色模式');prepareChart();
};

// Create only the visible page of the contact table.
function tabs(id,labels,key,apply){
  const bar=$(id);
  for(const [k,text] of Object.entries(labels)){
    const b=node('button','',text);
    b.dataset.key=k;
    b.onclick=()=>{
      for(const other of bar.children)other.setAttribute('aria-pressed',String(other===b));
      apply(k);
    };
    bar.append(b);
  }
  const pick=k=>Array.from(bar.children).find(b=>b.dataset.key===k)?.click();
  pick(key);
  return pick;
}
function cells(tr,values){
  for(const val of values){
    const td=tr.insertCell();
    if(Array.isArray(val)){
      td.textContent=val[0];td.className=val[1]||'';
      if(val[2])td.title=val[2];
    }else td.append(val??'—');
    if(!td.title&&!td.firstElementChild&&td.textContent.length>6)td.title=td.textContent;
  }
}
function pickRow(target,record,values,caption='回放 '){
  const tr=target.insertRow(),go=node('button','icon');
  go.append(icon('play'));go.title=caption+frame(record.frame);go.setAttribute('aria-label',go.title);
  tr.className='pick';tr.title=go.title;tr.onclick=()=>fromTable(record);
  cells(tr,[...values,go]);
}
function noRows(target,count,reason){
  const td=target.insertRow().insertCell();td.colSpan=count;td.className='empty';td.textContent=reason;
}
const roundPicker=$('round'),pendingOnly=$('pendingOnly'),scope=$('scope');
const levelRisk=grade=>grade==='穿模'||grade==='危险距离';
const isPending=e=>!e.static_near&&levelRisk(e.after)&&['residual','blocked','untried'].includes(e.state);
const roundTitle=step=>step?'第 '+step+' 轮':'原动作';
const scopeOption=key=>scope.querySelector('[value="'+key+'"]');
for(const h of H.slice().reverse()){
  const option=node('option','',roundTitle(h.step)+(h.step&&h.step===c.best?'（最终）':''));
  option.value=h.step;roundPicker.append(option);
}
roundPicker.hidden=roundPicker.length<2;
let pageIndex=0,filtered=[],frameFilter=false,records=d.rows,roundNumber=c.best;
const limit=40;
function useRound(step){
  roundPicker.value=String(step);
  if(step!==roundNumber){
    const source=d.contact_rounds[step];
    records=step===c.best?d.rows:unpack(source);
    roundNumber=step;
  }
  for(const key of ['regress','resolved'])scopeOption(key).hidden=!step;
  scopeOption('static').hidden=!records.some(row=>row.some(r=>r.static_near));
  scopeOption('outside').hidden=!custom;
  if(scope.selectedOptions[0]?.hidden)scope.value='all';
  $('stateHead').textContent=step?'处理':'策略';
  $('changeHead').textContent=step?'变化':'等级';
  $('beforeHead').textContent=step?'原动作':'面积';
  $('afterHead').textContent=step?roundTitle(step):'间距';
  if(tab==='contacts')scoreFor(H[step]);
}
function contactPage(){
  const target=$('list'),max=Math.max(1,Math.ceil(filtered.length/limit));
  target.replaceChildren();pageIndex=clamp(pageIndex,0,max-1);
  for(const e of filtered.slice(pageIndex*limit,(pageIndex+1)*limit)){
    const result=e.static_near?'重复近距':d.outcome[e.result];
    const style=e.static_near?'muted':e.result==='resolved'?'ok':['new','worse'].includes(e.result)?'cross':'';
    const gradeCell=k=>[value(e,k),'metric '+tone(e[k]),gradeName(e[k])];
    const measured=roundNumber?[gradeCell('before'),gradeCell('after')]:
      [e.after==='穿模'?gradeCell('after'):'—',e.after==='穿模'?'—':gradeCell('after')];
    const state=roundNumber||e.state==='outside'?d.groups[e.state]:d.policies[e.policy];
    pickRow(target,e,[
      [e.first==null?frame(e.frame):span(e.first,e.last),'metric'],part(e.name),d.kinds[e.kind],e.distance,
      state,roundNumber?[result,style]:[gradeName(e.after),tone(e.after)],
      [frame(e.frame),'metric'],...measured
    ],roundNumber!==c.best?'定位至原动作与最终版的 ':'回放 ');
  }
  if(!filtered.length)noRows(target,10,'没有符合筛选条件的记录');
  $('hits').textContent=fmt(filtered.length)+(frameFilter?' 组':' 段');
  $('prevPage').disabled=pageIndex===0;$('nextPage').disabled=pageIndex===max-1;
  $('pageNo').textContent='第 '+fmt(pageIndex+1)+' 页，共 '+fmt(max)+' 页';
  $('contactScroll').scrollTop=0;
}
// Filter individual measurements before grouping. A resolved frame splits a
// pending interval even if later frames of that pair become risky again.
function collapseContacts(rows,pending){
  const active=new Map(),ranges=[];
  for(const r of rows){
    const key=pending?[...r.pair,r.after].join(':'):
      [...r.pair,r.after,r.state,r.kind,r.result,!!r.static_near].join(':');
    const side=r.result==='resolved'?'before':'after';
    const size=r[side+'_area'],gap=r[side+'_gap']??Infinity;
    let range=active.get(key);
    if(!range||r.frame!==range.last+1){
      range={first:r.frame,last:r.frame,peak:r,size,gap};
      active.set(key,range);ranges.push(range);
    }else{
      range.last=r.frame;
      if(size>range.size||(size===range.size&&gap<range.gap)){
        range.peak=r;range.size=size;range.gap=gap;
      }
    }
  }
  return ranges.map(({first,last,peak})=>({...peak,first,last}))
    .sort((a,b)=>b.priority-a.priority||b.after_area-a.after_area||b.before_area-a.before_area||a.first-b.first);
}
function showContacts(){
  const needle=$('q').value.trim().toLowerCase(),f=$('frame').value,grade=$('grade').value,tier=$('far').value;
  const pending=pendingOnly.checked,view=scope.value;
  frameFilter=f!=='';
  const found=[];
  for(const row of frameFilter?[records[Number(f)]||[]]:records){
    for(const e of row){
      if(pending&&!isPending(e))continue;
      if(grade&&e.after!==grade)continue;
      if(tier==='far'&&e.distance<=2||tier==='two'&&e.distance!==2||tier==='one'&&e.distance>1)continue;
      if(view==='static'&&!e.static_near)continue;
      if(view==='regress'&&!['new','worse'].includes(e.result))continue;
      if(view==='local'&&e.state!=='local'&&e.policy!=='soft')continue;
      if(view==='watch'&&e.after!=='观察')continue;
      if(['resolved','reference','outside'].includes(view)&&view!==e.state)continue;
      if(needle&&!(part(e.name)+e.pair.join(' ')+e.pair.map(body).join(' ')).toLowerCase().includes(needle))continue;
      found.push(e);
    }
  }
  filtered=frameFilter?found.sort((a,b)=>b.priority-a.priority):collapseContacts(found,pending);
  pageIndex=0;contactPage();
}
roundPicker.onchange=()=>{useRound(+roundPicker.value);showContacts()};
const pendingScope=()=>['all','regress'].includes(scope.value);
const pendingGrade=()=>!$('grade').value||levelRisk($('grade').value);
pendingOnly.onchange=()=>{
  if(pendingOnly.checked){
    if(!pendingScope())scope.value='all';
    if(!pendingGrade())$('grade').value='';
  }
  showContacts();
};
scope.onchange=()=>{
  if(!pendingScope())pendingOnly.checked=false;
  if(['resolved','watch','regress','static'].includes(scope.value))$('grade').value='';
  showContacts();
};
$('grade').onchange=()=>{
  if(!pendingGrade())pendingOnly.checked=false;
  showContacts();
};
for(const id of ['frame','q','far'])$(id).oninput=showContacts;
function clearFilters(f='',step=c.best){
  $('q').value=$('grade').value='';$('frame').value=f;$('far').value=scope.value='all';
  pendingOnly.checked=f===''||(+f!==0&&!outside(+f));useRound(step);showContacts();
}
$('reset').onclick=()=>clearFilters();
$('frameDetails').onclick=()=>{clearFilters(shown>=0?shown:time);showTab('contacts')};
for(const [id,delta] of [['prevPage',-1],['nextPage',1]])$(id).onclick=()=>{
  pageIndex+=delta;contactPage();
};
clearFilters();
let motionType='mm',motionIndex=0,motionRows=[];
function boneDetails(p){
  const content=popup(frame(p.frame)+' 动作偏移'),columns=node('div','boneColumns');
  content.append(columns);
  function group(title,values,suffix,hit){
    const list=node('dl','boneValues'),section=node('section');
    const rows=Object.entries(values).sort((a,b)=>b[1]-a[1]);
    pairs(list,rows.map(([k,v])=>[body(k),node('span',hit(v)?'matched':'',unit(v,suffix,4))]));
    section.append(node('h3','',title),list);
    columns.append(section);
  }
  group('关节位移',p.per_joint_mm,'mm',meetsMove);
  group('骨骼转角',p.per_control_deg,'°',meetsTurn);
}
function motionPage(){
  const type=motionType,target=$('motionBody'),merged=$('mergeMotion').checked;
  const projected=isProjected(type),max=Math.max(1,Math.ceil(motionRows.length/limit));
  motionIndex=clamp(motionIndex,0,max-1);
  const headers=merged?['区间','代表帧']:['帧号'];
  if(projected)headers.push('左腕','右腕','双腕相对变化','双手相对变化');
  else headers.push('位移最大的关节','最大位移','转角最大的骨骼','最大转角','位移变化','位移急变');
  headers.push('','');
  const header=tableHeader(headers);
  header.cells[headers.length-2].setAttribute('aria-label','关节明细');
  header.cells[headers.length-1].setAttribute('aria-label','定位回放');
  $('motionTable').classList.toggle('projected',projected);
  $('motionHead').replaceChildren(header);target.replaceChildren();
  if(!motionRows.length)noRows(target,headers.length,'没有符合阈值的动作帧');
  for(const event of motionRows.slice(motionIndex*limit,(motionIndex+1)*limit)){
    const p=event.p,number=(v,hit=false,tip='')=>[v,hit?'metric matched':'metric',tip];
    const fields=merged?[number(span(event.first,event.last))]:[];
    fields.push(number(frame(p.frame)));
    if(projected)fields.push(...event.projection.map(v=>number(unit(v,errUnit))));
    else fields.push(body(p.joint),number(unit(p.mm/10,'cm',2),meetsMove(p.mm),unit(p.mm,'mm',4)),
      body(p.control),number(fix(p.angle,1)+'°',meetsTurn(p.angle),fix(p.angle,4)+'°'),
      number(unit(p.velocity,'mm/帧')),number(unit(p.accel,'mm/帧²'),false,body(p.accel_joint)));
    const details=node('button','info');
    details.append(icon('info'));details.title='查看 '+frame(p.frame)+' 的关节明细';
    details.setAttribute('aria-label',details.title);
    details.onclick=e=>{e.stopPropagation();boneDetails(p)};
    pickRow(target,{frame:p.frame,first:event.first,last:event.last,motion:type},[...fields,details]);
  }
  $('motionHits').textContent=merged?fmt(motionRows.length)+' 段':motionRows.length?
    '第 '+fmt(motionIndex*limit+1)+'–'+fmt(Math.min((motionIndex+1)*limit,motionRows.length))+' 项':'';
  $('motionPrev').disabled=!motionIndex;$('motionNext').disabled=motionIndex===max-1;
  $('motionPageNo').textContent='第 '+fmt(motionIndex+1)+' 页，共 '+fmt(max)+' 页';
  $('motionScroll').scrollTop=0;
}
function rankMotion(type){
  motionType=type;motionIndex=0;
  motionRows=motionEvents(type,$('mergeMotion').checked);
  motionRows.sort((a,b)=>b.score-a.score||a.t-b.t);
  motionPage();
}
const moveInput=$('minMove'),turnInput=$('minTurn');
function filterMotion(render=true){
  moveInput.disabled=!$('useMove').checked;
  turnInput.disabled=!$('useTurn').checked;
  $('motionOr').style.visibility=moveInput.disabled||turnInput.disabled?'hidden':'visible';
  if(!moveInput.validity.valid||!turnInput.validity.valid)return;
  minCM=moveInput.disabled?null:moveInput.valueAsNumber;
  minDegrees=turnInput.disabled?null:turnInput.valueAsNumber;
  motionMatches=motionFrames.filter(p=>(minCM===null&&minDegrees===null)||meetsMove(p.mm)||meetsTurn(p.angle));
  $('motionCount').textContent=fmt(motionMatches.length)+' 帧';
  motionQueueDirty=true;
  if(render)rankMotion(motionType);
}
for(const input of [moveInput,turnInput]){
  input.oninput=filterMotion;
  input.onblur=()=>{
    if(!input.validity.valid){input.value=input.defaultValue;filterMotion()}
  };
  input.onkeydown=e=>{if(e.key==='Enter')input.blur()};
}
for(const id of ['useMove','useTurn'])$(id).onchange=filterMotion;
$('mergeMotion').onchange=()=>rankMotion(motionType);
$('motionReset').onclick=()=>{
  for(const id of ['useMove','useTurn','mergeMotion'])$(id).checked=$(id).defaultChecked;
  for(const input of [moveInput,turnInput])input.value=input.defaultValue;
  filterMotion();
};
for(const [id,delta] of [['motionPrev',-1],['motionNext',1]])$(id).onclick=()=>{
  motionIndex+=delta;motionPage();
};
filterMotion(false);
tabs('modes',motionNames,'mm',rankMotion);
for(const h of H){
  const tr=$('rounds').insertRow(),tag=node('span','',h.step?'第 '+h.step+' 轮':'原动作');
  const go=node('button','roundLink',tag.textContent);
  go.title='查看'+roundTitle(h.step)+'的碰撞明细';
  go.onclick=()=>{clearFilters('',h.step);showTab('contacts')};
  tag.replaceChildren(go);
  if(h.step===c.best){
    tr.className='selected';
    tag.append(node('span','badge',scanOnly?'仅检测':'已采用'));
  }
  const seconds=v=>unit(v,'秒',1);
  cells(tr,[tag,fmt(h.cross.frames),fmt(h.danger.frames),fmt(h.far_cross.frames),
    fmt(h.new_cross.frames),unit(h.largest_cm2,'cm²'),seconds(h.capture_seconds),
    seconds(h.scan_seconds),seconds(h.solve_seconds)]);
}
$('elapsed').textContent=(scanOnly?'检测用时  ':'检测与修复用时  ')+duration(c.wall_seconds);
pairs($('config'),[
  ['角色骨架',c.rig],['检查范围',span(0,c.end)],['统计起帧',frame(c.motion_start)],
  [scanOnly?'检测选区':'修正范围',span(c.repair_start,c.repair_end)],
  ['迭代轮次',scanOnly?'仅检测':c.iterations],['参考相机',c.camera||'正面视图'],
  ...(c.simulated_meshes?[['保留刚体网格',fmt(c.simulated_meshes)+' 个']]:[]),
  ...(c.skipped_uv?.length?[['跳过 UV 修改器',fmt(c.skipped_uv.length)+' 个']]:[]),
  ...H.filter(h=>h.protected_drift).map(h=>['第 '+h.step+' 轮保护帧提示',h.protected_drift.message]),
  ...(c.warmup?[
    ['原动作预热',c.warmup.label],['预热耗时',unit(c.warmup.seconds,'秒',2)],
    ['有效参考帧',fmt(c.warmup.frames)+' 帧'],['首轮方向参考',fmt(H[0].guided_pairs||0)+' 组'],
    ...(c.warmup.alignment?[
      ['VMD 起帧','F'+fix(c.warmup.alignment.offset)],['时间缩放',fix(c.warmup.alignment.rate)+'×']
    ]:[]),
    ...c.warmup.notes.map(note=>['预热提示',note])
  ]:[]),
  ['偏离约束',fix(c.fidelity)],['投影权重',fix(c.visual)],['采样间距',unit(c.spacing,'mm',2)]
]);
const flow=c.flow;
const count=v=>v==null?'—':fmt(v)+' 组';
pairs($('flow'),[
  ...(custom?[['区间外相交',fmt(B.outside.cross.frames)+' 帧'],['区间外危险近距',fmt(B.outside.danger.frames)+' 帧']]:[]),
  ['已达标',count(flow.resolved)],['仍有穿模',count(B.cross.pairs)],['穿模转为危险近距',count(flow.cross_to_danger)],
  ['仍处于危险近距',count(flow.danger_to_danger)],['新增危险近距',count(flow.new_danger)],
  ['缺少可用控制骨',count(flow.blocked)],['未尝试修复',count(flow.untried)],
  ['折叠的重复近距',count(folded)]
]);
pairs($('output'),[
  ['原动作',c.action],['保留动作',c.preview||c.action],['回放方式',P.renderer],
  ['分辨率',W+' × '+Ht],['帧率',Number(fps.toFixed(3))+' fps'],['总帧数',fmt(n)],
  ...(P.render_fps?[['回放生成速度',fix(P.render_fps,1)+' 帧/秒'],['绘制线程',fmt(P.workers)]]:[]),
  ...(P.publish_seconds!=null?[['保存帧图与封装视频',unit(P.publish_seconds,'秒',2)]]:[]),
  ['回放渲染耗时',duration(P.seconds)],['生成时间',c.created?.replace('T',' ')]
]);
function showTab(key){
  if(!$( 'page-'+key))return;
  pause();tab=key;
  for(const button of document.querySelectorAll('[data-tab]')){
    const active=key===button.dataset.tab;
    $('page-'+button.dataset.tab).hidden=!active;
    if(active)button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');
  }
  scoreFor(key==='contacts'?H[+$('round').value]:B);
  if(key==='watch'){
    if(motionQueueDirty&&isMove($('category').value))refreshSeries(false);
    prepareChart();
  }
}
for(const b of document.querySelectorAll('[data-tab]'))b.onclick=()=>showTab(b.dataset.tab);
function setupSurfaceScope(){
  const surface=c.coverage;
  if(!surface?.regions?.length)return;
  const box=$('surfaceScope'),rows=$('surfaceRows');
  const warnings=surface.regions.filter(r=>r.warnings.length);
  box.hidden=false;
  box.classList.toggle('incomplete',!!warnings.length);
  $('surfaceSummary').textContent=fmt(surface.triangles)+' 面　·　'+
    (warnings.length?warnings.map(r=>r.label).join('、')+' 待复核':'已检查 '+surface.regions.length+' 个部位');
  const topology=surface.topology;
  const method=topology?'拓扑优先，接合 '+fmt(topology.joined_edges)+' 条边，射线加权使用 '+fmt(surface.ray_casts)+' 条射线':
    surface.base==='explicit'?'自定义主体范围':'自动识别';
  $('surfaceNotes').textContent=method+'。手动规则 '+surface.bindings.length+' 条。每个骨段检查 '+
    surface.rings+' 个截面，每个截面统计 '+surface.directions+' 个方向。可在「下载」中获取 Surface.json 查看所有候选材质。';
  if(surface.timing_ms)$('surfaceNotes').append(' F0 选面 '+fix(surface.timing_ms.selection,1)+
    ' ms，其中射线加权 '+fix(surface.timing_ms.rays,1)+' ms。');
  const methods={topology:'拓扑',topology_rays:'拓扑 + 射线加权',manual:'手动替换',explicit:'自定义范围'};
  for(const r of surface.regions){
    const row=rows.insertRow();
    const label=row.insertCell();
    label.textContent=r.label;
    if(methods[r.selection?.method])label.append(node('small','',methods[r.selection.method]));
    const coverage=row.insertCell();
    coverage.textContent=r.rings==null?'未测':r.rings+' / '+surface.rings;
    if(r.sections?.length)coverage.title='各截面覆盖方向数  '+r.sections.join(' · ');
    if(r.neck_sections?.length){
      coverage.append(node('small','','颈部 '+r.neck_sections.filter(n=>n>=surface.directions/4).length+' / '+surface.rings));
      coverage.title+='\n颈部各截面覆盖方向数  '+r.neck_sections.join(' · ');
    }
    row.insertCell().textContent=fmt(r.triangles);
    row.insertCell().textContent=fix(r.area_cm2,1);
    const slots=row.insertCell();
    for(const s of r.slots.filter(s=>s.selected)){
      const label=s.object+' · '+s.slot+' · '+(s.material||'无材质')+'　'+fmt(s.selected)+' 面';
      const weight=s.head_weight==null?'':' · 头骨权重 '+fix(100*s.head_weight,1)+'%';
      slots.append(node('div','',label+weight+(s.manual?'（手动 '+fmt(s.manual)+' 面）':'')));
    }
    row.insertCell().textContent=r.warnings.join('、');
  }
}
setupSurfaceScope();
function setupMeshWarnings(){
  const {initial=[],fields}=d.warnings||{};
  const later=fields?d.warnings.later.map(values=>
    Object.fromEntries(fields.map((k,i)=>[k,values[i]]))):(d.warnings?.later||[]);
  if(!initial.length&&!later.length)return;
  const box=$('meshWarnings'),kind=$('warningKind'),region=$('warningRegion');
  const counts=new Map(),groups=[];
  const add=(title,rows,filename)=>{
    if(!rows.length)return;
    kind.add(new Option(title,String(groups.length)));
    groups.push({rows,filename});
  };
  const summary=[];
  if(initial.length){
    for(const r of initial)counts.set(r.name,(counts.get(r.name)||0)+1);
    summary.push('F0 初始相交 '+fmt(initial.length)+' 对');
    add('F0 初始相交',initial,'InitialCrossings.csv');
  }
  for(const step of [...new Set(later.map(r=>r.step))]){
    const rows=later.filter(r=>r.step===step),title=step?'最终版':'原动作';
    summary.push(title+'警告 '+fmt(new Set(rows.map(r=>r.frame)).size)+' 帧');
    add(title+'动作警告',rows,'SelfWarnings.csv');
  }
  $('warningCount').textContent=summary.join('　·　');
  $('warningParts').textContent=[...counts].map(([name,count])=>name+' '+fmt(count)+' 对').join('　');
  $('warningParts').hidden=!counts.size;
  const size=6;
  let page=0;
  function locate(r){
    const t=r.frame??0,[px,py]=r.screen;
    box.open=false;
    showTab('watch');
    warningFocus={frame:t,step:r.step,screen:r.screen};
    selectRange(t,t,t);
    setZoom(1);
    setZoom(4,(px-mid/2)*4/3,(py-Ht/2)*4/3);
    $('player').scrollIntoView({block:'nearest'});
  }
  function populate(){
    const group=groups[kind.selectedIndex],body=$('warningRows');
    const rows=group.rows.filter(r=>!region.value||r.name===region.value);
    const pages=Math.max(1,Math.ceil(rows.length/size));
    page=clamp(page,0,pages-1);
    $('warningFile').href=group.filename;
    $('warningPrev').disabled=page===0;
    $('warningNext').disabled=page===pages-1;
    $('warningPage').textContent=(page+1)+' / '+pages;
    body.replaceChildren();
    for(const r of rows.slice(page*size,(page+1)*size)){
      const tr=body.insertRow(),label=tr.insertCell(),mesh=tr.insertCell();
      label.append(frame(r.frame??0)+'　'+r.name);
      if(r.frame)label.append(node('small','','新增 '+r.new+' 对 · 加重 '+r.worse+' 对'));
      for(const side of ['a','b']){
        const face=r['polygon_'+side],material=r['material_'+side];
        const name=r['object_'+side]+(material?' · '+material:'');
        mesh.append(node('div','',name+(face!=null?' · 面 '+face:'')+' · 三角面 '+r['triangle_'+side]));
      }
      tr.insertCell().textContent=r.midpoint.map(v=>fix(v,3)).join(', ');
      const distance=tr.insertCell();
      distance.textContent=unit(r.length,'mm',3);
      if(r.frame)distance.append(node('small','',r.previous?'F0 '+unit(r.previous,'mm',3):'新增示例'));
      const go=node('button','ghost','定位');
      go.setAttribute('aria-label','定位 '+frame(r.frame??0)+' '+r.name+' 三角面 '+r.triangle_a+' 和 '+r.triangle_b);
      go.onclick=()=>locate(r);
      tr.insertCell().append(go);
    }
    body.parentElement.parentElement.scrollTop=0;
  }
  kind.onchange=()=>{
    const rows=groups[kind.selectedIndex].rows;
    region.replaceChildren(new Option('全部部位',''));
    for(const name of new Set(rows.map(r=>r.name)))region.add(new Option(name,name));
    page=0;populate();
  };
  region.onchange=()=>{page=0;populate()};
  $('warningPrev').onclick=()=>{page--;populate()};
  $('warningNext').onclick=()=>{page++;populate()};
  box.hidden=false;
  kind.onchange();
}
setupMeshWarnings();
function seekFragment(){
  const m=location.hash.match(/^#F(\d+)$/i);
  if(m){
    const t=clamp(+m[1],0,n-1);
    showTab('watch');selectRange(t,t,t);
  }else if(location.hash==='#motion'&&compared){
    showTab('motion');
  }else if(/^#detail(?:\?|$)/.test(location.hash)){
    const params=new URLSearchParams(location.hash.split('?')[1]||'');
    const step=Number(params.get('round')??c.best),s=params.get('frame');
    const f=s&&/^\d+$/.test(s)&&Number(s)<n?Number(s):'';
    clearFilters(f,H[step]?step:c.best);
    showTab('contacts');
  }
}
const category=$('category');
if(!compared){
  category.querySelector('optgroup').disabled=true;
  category.value='before';
}else if(!B.cross.frames)category.value=A.cross.frames?'before':'danger';
__EXPORT__
prepareChart();refreshSeries();seekFragment();
addEventListener('hashchange',seekFragment);
})();
