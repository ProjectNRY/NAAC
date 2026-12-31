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
const dataFrom=id=>{
  const el=$(id),value=JSON.parse(el.textContent);
  el.remove();
  return value;
};
const d=dataFrom('data'),c=d.config,custom=c.range_mode==='CUSTOM';
const firstFrame=custom?c.repair_start:c.motion_start,lastFrame=custom?c.repair_end:c.end;
const outside=t=>custom&&t>0&&(t<firstFrame||t>lastFrame);
const H=custom?d.history.map(h=>({...h,...h.selected})):d.history,A=H[0],B=H[c.best];
const pages=dataFrom('media'),P=c.playback,n=pages.length,fps=P.fps,W=P.width,Ht=P.height,mid=W/2;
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
  $('exportVideo').hidden=true;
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
  about:['如何复核动作',
    ['从大面积穿模开始','先看左右两栏的动作关系。右侧列表按所选指标排序，点片段会停在最值得看的那一帧。开启循环后，可以连同前后的动作一起判断，观察修复有没有改变姿势或节奏。'],
    ['把新增风险单独看一遍','选择「新增穿模」，检查原来没有相交、修复后却相交的位置。再到「动作偏移」看改动最大的片段。即使相交已经消失，手的位置、朝向和动作连贯性仍需要你判断。'],
    ['求解器署名',document.querySelector('meta[name="author"]').content],
    ['检测范围','这里检查角色自身的头颈、躯干和四肢，覆盖全部整数帧。报告没有模拟衣物，也没有计算两个整数帧之间的每个瞬间。用它准备布料解算时，还要为衣物的厚度留出空间。']],
  counts:['穿模帧如何统计',
    ['统计范围','当前统计 '+span(firstFrame,lastFrame)+'。同一帧无论有多少组重点部位发生相交，都只算一帧。区间外的接触可在碰撞明细中单独查看。'],
    ['哪些情况单独记录','腋下、跨部位和超出关节的穿模列入重点统计。关节局部、接缝、同一分区内的接触和参考姿态可以在碰撞明细中查看。危险近距和穿模可能在同一帧的不同部位出现，两项帧数不能直接相加。']],
  keys:['快捷键'],
  plot:['最大穿模面积',
    ['怎样读曲线','横轴是从 F0 开始的完整动作。灰线表示原动作，蓝线表示保留的修复版。每一帧取最大的重点穿入片，按平方厘米显示。点击或拖动曲线可以定位，悬停可看这一帧的数值。'],
    ['为什么很小的穿模也能看到','纵轴用平方根缩放，便于找到小面积的尖峰。面积取连续穿入区域两侧中较大的一侧，受网格开口和采样精度影响。只有交线、没有可测面积时，仍可能存在真实相交。']],
  queue:['复核片段',
    ['选择与排序','默认优先展示修复后仍有穿模的片段。下拉菜单可改看原动作、危险近距或改动幅度。右上角的排序按钮在按数值和按时间排序之间切换。'],
    ['动作偏移','复核片段沿用「动作偏移」中的位移和转角阈值。连续命中的帧合并为一段，点选时定位到所选指标数值最大的帧。'],
    ['循环播放','点击列表会定位到片段的代表帧。开启循环时，片段前后各加入约半秒的动作。使用空格播放，手动跳出循环区间会解除循环。']],
  live:['当前帧',
    ['红色区域','红色填充是重点穿入区域在画面中的近似投影，线条表示皮肤交线。即使部位被另一侧挡住，也能看到标记。关节局部折叠另列在明细中。'],
    ['数值与单位','穿模用平方厘米表示，未相交的近距用毫米表示。表中只列重点穿模和危险近距。点击「查看明细」还能看到观察区、接缝、参考姿态和折叠的重复记录。']],
  contacts:['碰撞明细',
    ['复查轮次','默认显示最终版。改选轮次可看该轮全段复查的实测结果，变化始终相对原动作计算。尝试调整骨骼的轮次只记录在逐帧接触表中。点击任意一行会定位到原动作和最终版的同一帧。'],
    ['只看待复核','仅列所选轮次仍有穿模或危险近距的待处理部位。已达标、观察区、关节局部、接缝和未加重的静态近距另列。取消勾选可查看完整记录。'],
    ['合并连续帧','同一对部位的连续同级风险合成一段，穿模取面积最大的一帧，近距取间距最小的一帧。每列都对应这个代表帧。输入帧号可查看这一帧的精确记录。'],
    ['穿模、近距与观察','表面交叉或完全没入属于穿模。表面分开但间距不足 2 mm 属于危险近距，2 至 5 mm 属于观察区。无命中表示当前搜索范围内没有符合条件的接触，不能据此推算具体间距。'],
    ['重复近距','逐对比对 F0 的三角面。修复前后都只出现同一位置的近距且未加重时，提示折叠在「重复近距」中。真实穿模、出现新接触或间距缩小都要单独复核。'],
    ['图距','图距从两个身体部位最近的共同起点算起，两条路径的步数相加。较大的图距意味着部位可以相对独立地活动。关节是否放宽还取决于实际骨骼活动和接触位置。']],
  motion:['动作偏移',
    ['筛选范围','比较 '+span(firstFrame,lastFrame)+' 的原动作和最终版。默认列出最大关节位移达到 5 cm 或最大局部转角达到 30° 的帧。蓝色数值表示达到阈值。取消一项只看另一项，两项都取消可看全部帧。筛选也适用于回放里的动作偏移片段。'],
    ['逐帧与片段','默认合并连续命中的帧。每段以所选指标最大的一帧为代表，其他数值都取自同一帧。取消「合并连续帧」可逐帧查看。点行回放，点行内的信息按钮查看各关节和控制骨的数值。'],
    ['位移与转角','位移衡量关节中心的三维位置变化。转角衡量同一控制骨在两版中的局部旋转差。两项最大值可能来自不同部位。'],
    ['如何判断突然跳动','位移急变衡量修复带来的位移在相邻帧之间变化得有多突然。数值高时，建议循环查看动作是否有顿挫。'],
    ['投影误差','手腕投影偏移看单只手移动了多远。双腕和双手的相对变化比较左右连线向量，可以发现双手分离或位置互换。绑定相机时以像素计，正面参考视图用毫米。没有有效投影时留空。']],
  rounds:['各轮结果',
    ['采用的动作','采用最后完成全段复查的一轮。没有可继续修复的部位时会提前结束。若希望减少修正，请在 Blender 调低迭代轮次并从原动作重新运行。'],
    ['表格中的时间','采样与复查可能同时进行，两个数字不宜相加。每行的求解用时包含读写，作用是生成下一轮候选。检测与修复总用时按实际经过时间记录，不含随后生成回放与报告的时间。'],
    ['计数范围','危险近距按原始测量计数，包含已折叠的重复近距。远端穿模指图距大于 2 的重点相交。新增穿模是相对原动作而言，包含从近距变为穿模的情形。']],
  options:['运行参数',
    ['范围与轮次','始终从 F0 开始检查。统计起帧只影响正式动作的统计。迭代轮次是上限，没有可继续修正的内容时可以提前结束。'],
    ['如何保持原来的姿势','偏离约束限制多轮修正积累的位移和旋转。投影权重决定求解时对画面中关节位置和双手关系的重视程度。参考相机只影响投影判断，镜头外仍会做碰撞检查。']],
  flow:['接触变化',
    ['一组代表什么','同一帧内，同一对重点部位只算一组。两只手在连续十帧内相交，就会计入十组。这里使用原始测量，包含重复近距。'],
    ['从穿模变为近距','两块皮肤已经分开，但间距仍不足 2 mm，不能算作已消除风险。已达标包含进入观察区或不再命中的记录。缺少控制骨和未尝试表示算法在对应帧没有直接修正该组合。']],
  playback:['动作与回放',
    ['回放视角','左右使用相同的全身视角。求解用的参考相机可能和回放视角不同。滚轮同步放大两侧，拖动可以平移，双击恢复全身。'],
    ['在 Blender 中使用','从下载列表取得 Actions.blend，在 Blender 里使用「文件 → 追加」进入 Action，选择需要的动作。用报告重建时，把 Action.json 和 Repair.npz 放在一起，在相同骨架上启用原动作，再从插件的「工具」中选择「从报告重建」。']]
};
for(const b of document.querySelectorAll('[data-help]'))b.onclick=()=>{
  const [title,...sections]=help[b.dataset.help],content=popup(title);
  if(b.dataset.help==='counts'){
    const countView=read=>scoreRound.step?fmt(read(A))+' → '+fmt(read(scoreRound)):fmt(read(A));
    pairs(content,[
      ['重点穿模帧',countView(h=>h.cross.frames)],
      ['远端穿模帧',countView(h=>h.far_cross.frames)],
      ['危险近距帧',countView(h=>h.danger.frames)],
      ['面积至少 50 cm² 的帧',countView(h=>h.area_bands.find(e=>e.cm2===50).frames)],
      ['最大面积',countView(h=>Number(fix(h.largest_cm2,2)))+' cm²']
    ]);
  }
  for(const [heading,copy] of sections)content.append(node('h3','',heading),node('p','',copy));
  if(b.dataset.help==='about')content.append($('viewerLicense').content.cloneNode(true));
  if(b.dataset.help==='keys')pairs(content,[
    ['播放或暂停','空格'],['上一帧与下一帧','←   →'],['前后跳 10 帧','Shift + ←   →'],
    ['第一帧与末帧','Home   End'],['红色透视','H'],['循环片段','L'],['同步缩放','滚轮'],['平移画面','拖动'],['恢复全身','双击']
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
      const a=node('a');a.href=url;a.download=url;
      a.append(icon('download'),name,node('small','',url));content.append(a);
    }
  }
  section('动作',[['动作库','Actions.blend',!!c.archive],['修复数据','Repair.npz',compared],['动作信息','Action.json']]);
  section('碰撞',[['剩余风险','Remaining.csv'],['新增与加重','Regressions.csv'],['全部区间','Intervals.csv'],['逐帧接触','Contacts.csv'],['各轮变化','IterationChanges.csv']]);
  section('改动幅度',[['关键帧','Keys.csv'],['峰值摘要','Review.csv'],['逐帧偏移','Motion.csv'],['关节明细','Motion.json'],['投影偏移','Projection.csv'],['屈肘补偿','Elbows.csv',!!c.elbow_review],['暂缓修正','Deferred.csv',!!c.deferred_ik]]);
  section('运行数据',[['迭代记录','Iterations.csv'],['采样耗时','Timing.csv'],['完整数据','Report.json'],['报告说明','README.md'],['求解器署名','Credits.txt']]);
};
$('handInfo').onclick=()=>{
  const content=popup('手指与手腕'),f=c.fingers;
  if(!f?.curves){content.append(node('p','','本次没有可比对的独立手指曲线。'));return}
  pairs(content,[['手指关键帧与手柄',f.unchanged?'一致':'有变化'],['手指骨骼',fmt(f.controls)],['曲线',fmt(f.curves)],['关键帧',fmt(f.keys)],
    ['左腕最大转角',unit(f.max_wrist_deg?.L,'°')],['右腕最大转角',unit(f.max_wrist_deg?.R,'°')]]);
  content.append(node('p','','手指的局部动作与整只手在画面中的位置需要分开判断。即使手指曲线完全一致，手臂和手腕的转动也会改变手势的朝向。'));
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
const clipsAt=new Map();
let highlighted=[];
function highlightFrame(t){
  const next=clipsAt.get(t)||[];
  for(const b of highlighted)if(!next.includes(b))b.classList.remove('playing');
  for(const b of next)if(!highlighted.includes(b))b.classList.add('playing');
  highlighted=next;
}
const cache=new Map();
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
 if(cache.has(t))return cache.get(t);
 const item={img:new Image(),ready:false,paths:null};
 cache.set(t,item);
 item.img.decoding='async';
 item.img.onload=()=>{
   item.ready=true;
   if(t===time&&cache.get(t)===item)present(t);
 };
 item.img.onerror=()=>{item.failed=true;if(t===time&&cache.get(t)===item){pause();$('busy').hidden=false;$('busy').textContent='无法加载 F'+t+' 的画面'}};
 item.img.src='data:image/'+P.ext+';base64,'+pages[t][0];
 return item;
}
function resident(t){
 const count=playing?8:4;
 for(const k of cache.keys())if(k<t-3||k>t+count+1)cache.delete(k);
 const item=load(t);
 if(item.ready)present(t);
 else if(item.failed){pause();$('busy').hidden=false;$('busy').textContent='无法加载 '+frame(t)}
 for(let k=1;k<=count;k++)load(t+k);
 if(!playing){load(t-1);load(t-2)}
}
function paint(t){
 const item=cache.get(t);if(!item||!item.ready)return;
 drawFrame(g,t,item,red,scale,dx,dy);
}
function drawFrame(g,t,item,red,scale=1,dx=0,dy=0){
 if(!compared){
   g.save();
   g.drawImage(item.img,0,0,1,Ht,0,0,W,Ht);
   g.translate(mid/2,0);
 }else if(scale===1)g.drawImage(item.img,0,0);
 if(red&&!item.paths)item.paths=pages[t].slice(1).map((p,i)=>pathFor(p,i%2===0?12:8));
 for(let j=0;j<(compared?2:1);j++){
  const x=j*mid,cx=x+mid/2,cy=Ht/2;
  g.save();g.beginPath();g.rect(x,0,mid,Ht);g.clip();
  g.translate(cx+dx,cy+dy);g.scale(scale,scale);g.translate(-cx,-cy);
  if(!compared)g.drawImage(item.img,0,0,mid-2,Ht,0,0,mid-2,Ht);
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
  g.restore()
 }
 if(!compared)g.restore();
 else{g.fillStyle='rgba(0,0,0,.35)';g.fillRect(mid-1,0,2,Ht)}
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
function jump(t){time=clamp(Math.round(Number(t)||0),0,n-1);resident(time)}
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
 $('zoom').title=scale>1?'已放大 '+fix(scale,1)+' 倍，点击复位':'同步放大';
 $('zoom').setAttribute('aria-pressed',String(scale>1));
 player.classList.toggle('zoomed',scale>1);paint(shown)
}
player.onwheel=e=>{
 e.preventDefault();const rect=player.getBoundingClientRect();
 const pos=(e.clientX-rect.left)*W/rect.width;
 const x=compared?pos%mid-mid/2:clamp(pos-mid,-mid/2,mid/2),y=(e.clientY-rect.top)*Ht/rect.height-Ht/2;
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
      b.title+='  原动作 '+value(r,'before')+'  '+finalName+' '+value(r,'after');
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
    records=step===c.best?d.rows:source.rows.map((entries,frame)=>entries.map(
      ([code,before_area,after_area,before_gap,after_gap,priority])=>({
        ...source.legend[code],frame,before_area,after_area,before_gap,after_gap,priority
      })));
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
$('elapsed').textContent=(scanOnly?'检测用时  ':'检测与修复  ')+duration(c.wall_seconds);
pairs($('config'),[
  ['角色骨架',c.rig],['检查范围',span(0,c.end)],['统计起帧',frame(c.motion_start)],
  [scanOnly?'检测选区':'修正范围',span(c.repair_start,c.repair_end)],
  ['迭代轮次',scanOnly?'仅检测':c.iterations],['参考相机',c.camera||'正面视图'],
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
  ['制作回放',duration(P.seconds)],['生成时间',c.created?.replace('T',' ')]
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
