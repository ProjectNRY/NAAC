// SPDX-License-Identifier: LicenseRef-NGPL-3.0
// The full movie is already on disk. Encode only customized comparisons.
const openVideoExport=(()=>{
  const bytes=(...v)=>new Uint8Array(v);
  const ascii=s=>new TextEncoder().encode(s);
  const zeros=n=>new Uint8Array(n);
  const u16=v=>bytes(v>>>8,v);
  const u32=v=>bytes(v>>>24,v>>>16,v>>>8,v);
  const sizeOf=parts=>parts.reduce((sum,p)=>sum+(p.size??p.byteLength),0);
  const words=values=>{
    const out=new Uint8Array(values.length*4),dv=new DataView(out.buffer);
    values.forEach((v,i)=>dv.setUint32(i*4,v));return out;
  };
  const wait=ms=>new Promise(resolve=>setTimeout(resolve,ms));
  const stamp=i=>Math.round(i*1000000/fps);
  function box(type,...parts){
    const length=sizeOf(parts)+8;
    if(length>0xffffffff)throw Error('视频过大，请缩短导出范围');
    return new Blob([u32(length),ascii(type),...parts]);
  }
  // A single non-reordered AVC track in one chunk. The decoder configuration
  // and keyframe flags come from the encoder, not a guessed SPS/profile.
  function mp4(samples,description){
    if(!description?.length||!samples.length||!samples[0].key)throw Error('缺少 H.264 编码信息，请选择 WebM');
    const full=(id,...p)=>box(id,u32(0),...p);
    const scale=90000,tick=i=>Math.round(i*scale/fps),duration=tick(samples.length);
    if(duration>0xffffffff)throw Error('视频过长，请缩短导出范围');
    const matrix=words([65536,0,0,0,65536,0,0,0,1073741824]);
    const ftyp=box('ftyp',ascii('isom'),u32(512),ascii('isomiso2avc1mp41'));
    const mvhd=full('mvhd',zeros(8),u32(scale),u32(duration),u32(65536),u16(256),zeros(10),matrix,zeros(24),u32(2));
    const tkhd=box('tkhd',u32(7),zeros(8),u32(1),u32(0),u32(duration),zeros(16),matrix,u32(W*65536),u32(Ht*65536));
    const mdhd=full('mdhd',zeros(8),u32(scale),u32(duration),u16(0x55c4),u16(0));
    const hdlr=full('hdlr',u32(0),ascii('vide'),zeros(12),ascii('VideoHandler'),bytes(0));
    const vmhd=box('vmhd',u32(1),zeros(8));
    const dinf=box('dinf',full('dref',u32(1),box('url ',u32(1))));
    const avc=box('avc1',zeros(6),u16(1),zeros(16),u16(W),u16(Ht),u32(72*65536),u32(72*65536),
      u32(0),u16(1),zeros(32),u16(24),u16(65535),box('avcC',description));
    const runs=[],keys=[];
    samples.forEach((s,i)=>{
      const delta=tick(i+1)-tick(i);
      if(runs.length&&runs[runs.length-1]===delta)runs[runs.length-2]++;
      else runs.push(1,delta);
      if(s.key)keys.push(i+1);
    });
    const stbl=box('stbl',full('stsd',u32(1),avc),full('stts',u32(runs.length/2),words(runs)),
      full('stss',u32(keys.length),words(keys)),full('stsc',words([1,1,samples.length,1])),
      full('stsz',u32(0),u32(samples.length),words(samples.map(s=>s.data.length))),
      full('stco',u32(1),u32(ftyp.size+8)));
    const mdia=box('mdia',mdhd,hdlr,box('minf',vmhd,dinf,stbl));
    const moov=box('moov',mvhd,box('trak',tkhd,mdia));
    const mdat=box('mdat',new Blob(samples.map(s=>s.data)));
    return new Blob([ftyp,mdat,moov],{type:'video/mp4'});
  }
  // WebM / VP8. Cluster and cue positions use byte offsets from the segment.
  function uint(v){
    const a=[];
    do{a.unshift(v%256);v=Math.floor(v/256)}while(v);
    return new Uint8Array(a);
  }
  function ebmlSize(v){
    for(let size=1;size<=7;size++){
      const flag=2**(7*size);
      if(v<flag-1)return uint(flag+v);
    }
    throw Error('视频过大，请缩短导出范围');
  }
  const element=(id,...parts)=>new Blob([uint(id),ebmlSize(sizeOf(parts)),...parts]);
  const integer=(id,v)=>element(id,uint(v));
  function webm(samples){
    const header=element(0x1a45dfa3,integer(0x4286,1),integer(0x42f7,1),integer(0x42f2,4),
      integer(0x42f3,8),element(0x4282,ascii('webm')),integer(0x4287,2),integer(0x4285,2));
    const app=ascii('NAAC-Solver'),duration=zeros(8);
    new DataView(duration.buffer).setFloat64(0,samples.length*1000/fps);
    const info=element(0x1549a966,integer(0x2ad7b1,1000000),element(0x4489,duration),
      element(0x4d80,app),element(0x5741,app));
    const tracks=element(0x1654ae6b,element(0xae,integer(0xd7,1),integer(0x73c5,1),
      integer(0x83,1),integer(0x9c,0),element(0x86,ascii('V_VP8')),integer(0x23e383,Math.round(1e9/fps)),
      element(0xe0,integer(0xb0,W),integer(0xba,Ht))));
    const clusters=[],cues=[];
    let offset=info.size+tracks.size,blocks=[],start=0;
    const finishCluster=()=>{
      if(!blocks.length)return;
      const cluster=element(0x1f43b675,integer(0xe7,start),...blocks);
      cues.push(element(0xbb,integer(0xb3,start),element(0xb7,integer(0xf7,1),integer(0xf1,offset))));
      clusters.push(cluster);offset+=cluster.size;blocks=[];
    };
    samples.forEach(({key,data},i)=>{
      const ms=Math.round(i*1000/fps);
      if(key&&ms-start>=1800){finishCluster();start=ms}
      if(ms-start>32767)throw Error('视频关键帧间隔过长');
      blocks.push(element(0xa3,bytes(0x81),u16(ms-start),bytes(key?0x80:0),data));
    });
    finishCluster();
    const segment=element(0x18538067,info,tracks,...clusters,element(0x1c53bb6b,...cues));
    return new Blob([header,segment],{type:'video/webm'});
  }
  function webpFrame(data){
    const view=new DataView(data.buffer,data.byteOffset,data.byteLength);
    for(let i=12;i+8<=data.length;){
      const len=view.getUint32(i+4,true);
      if(i+8+len>data.length)break;
      if(view.getUint32(i)===0x56503820)return data.subarray(i+8,i+8+len);
      i+=8+len+(len%2);
    }
    return null;
  }
  async function rawImage(t,files,signal){
    if(files){
      const file=files.get(imageName(t));
      if(!file)throw Error('找不到 '+imagePath(t)+'，请重新选择帧图文件夹');
      return new Uint8Array(await file.arrayBuffer());
    }
    const response=await fetch(imagePath(t),{signal});
    if(!response.ok)throw Error('无法加载 '+imagePath(t));
    return new Uint8Array(await response.arrayBuffer());
  }
  function stampLabels(ctx,t){
    const size=Math.max(14,Math.round(Ht/43)),pad=Math.round(size*.72);
    ctx.save();ctx.font='500 '+size+'px "Microsoft YaHei UI", sans-serif';
    ctx.textBaseline='middle';
    for(const [x,text] of [[pad,'原动作'],[mid+pad,'最终版   '+roundTitle(c.best)]]){
      const width=Math.ceil(ctx.measureText(text).width)+2*pad;
      ctx.fillStyle='rgba(0,0,0,.50)';ctx.fillRect(x,pad,width,2*size);
      ctx.fillStyle='#fff';ctx.fillText(text,x+pad,pad+size);
    }
    ctx.textAlign='right';ctx.fillStyle='#fff';ctx.fillText(frame(t),W-pad*1.5,pad+size);
    ctx.restore();
  }
  async function encoderOptions(format){
    if(!window.VideoEncoder||!window.VideoFrame)return null;
    const config={codec:format==='mp4'?'avc1.42002a':'vp8',width:W,height:Ht,framerate:fps,
      bitrate:Math.round(clamp(W*Ht*fps*.15,2500000,24000000)),latencyMode:'realtime'};
    if(format==='mp4')config.avc={format:'avc'};
    try{
      const support=await VideoEncoder.isConfigSupported(config);
      return support.supported?config:null;
    }catch{return null}
  }
  async function raster(ctx,t,marks,labels,raw){
    const file=new Blob([raw],{type:'image/'+P.ext});
    const img=await createImageBitmap(file);
    try{
      drawFrame(ctx,t,{img,overlay:marks},Boolean(marks));
      if(labels)stampLabels(ctx,t);
    }finally{img.close()}
  }
  async function encode({first,last,format,overlay,labels,signal,progress,files}){
    const canvas=node('canvas');canvas.width=W;canvas.height=Ht;
    const ctx=canvas.getContext('2d',{alpha:false});
    const samples=[],all=last-first+1;
    const passThrough=format==='webm'&&!overlay&&!labels&&P.ext==='webp';
    const config=passThrough||format==='compat'?null:await encoderOptions(format);
    let encoder,description,failed=null,wake=null;
    const check=()=>{
      if(signal.aborted)throw new DOMException('已取消','AbortError');
      if(failed)throw failed;
    };
    let lastYield=performance.now();
    try{
      check();
      if(config){
        encoder=new VideoEncoder({
          error:e=>{failed=e;wake?.()},
          output:(chunk,meta)=>{
            if(failed||signal.aborted)return;
            if(chunk.timestamp!==stamp(samples.length)){
              failed=Error('编码器跳过或重排了帧，请改用兼容模式');return;
            }
            const descr=meta?.decoderConfig?.description;
            if(descr){
              const bytes=new Uint8Array(descr);
              if(description&&(description.length!==bytes.length||description.some((v,i)=>v!==bytes[i]))){
                failed=Error('编码参数发生变化，请改用兼容模式');return;
              }
              description=bytes;
            }
            const data=new Uint8Array(chunk.byteLength);chunk.copyTo(data);
            samples.push({key:chunk.type==='key',data});
          }
        });
        encoder.configure(config);
      }else if(format==='mp4')throw Error('当前浏览器不支持 H.264，请选择 WebM');
      for(let i=0;i<all;i++){
        check();
        const t=first+i;
        const [raw,marks]=await Promise.all([rawImage(t,files,signal),overlay?overlayFor(t):null]);
        check();
        const direct=!encoder&&!labels&&P.ext==='webp'&&!marks?.some(Boolean)?webpFrame(raw):null;
        if(direct)samples.push({key:true,data:direct});
        else{
          await raster(ctx,t,marks,labels,raw);check();
          if(encoder){
            if(encoder.encodeQueueSize>=4){
              await new Promise(resolve=>{
                const done=()=>{wake=null;encoder.removeEventListener('dequeue',done);signal.removeEventListener('abort',done);resolve()};
                wake=done;
                encoder.addEventListener('dequeue',done,{once:true});
                signal.addEventListener('abort',done,{once:true});
                if(encoder.encodeQueueSize<4||failed)done();
              });
              check();
            }
            const input=new VideoFrame(canvas,{timestamp:stamp(i),duration:stamp(i+1)-stamp(i)});
            try{encoder.encode(input,{keyFrame:i%Math.max(1,Math.round(2*fps))===0})}
            finally{input.close()}
          }else{
            const blob=await new Promise(resolve=>canvas.toBlob(resolve,'image/webp',.94));
            const vp8=blob?.type==='image/webp'&&webpFrame(new Uint8Array(await blob.arrayBuffer()));
            if(!vp8)throw Error('浏览器无法编码 WebP，请使用支持 WebCodecs 的浏览器');
            samples.push({key:true,data:vp8});
          }
        }
        const now=performance.now();
        if(now-lastYield>125||i===all-1){
          progress(samples.length,all);
          if(direct)await wait(0);
          lastYield=now;
        }
      }
      if(encoder)await encoder.flush();
      check();
      if(samples.length!==all||!samples[0].key)throw Error('导出的帧数不完整，请改用兼容模式');
      progress(all,all);
      return format==='mp4'?mp4(samples,description):webm(samples);
    }finally{
      if(encoder&&encoder.state!=='closed')encoder.close();
      canvas.width=canvas.height=1;
    }
  }
  function open(){
    const movie=node('a','ghost','下载完整视频（无标记）');
    movie.href=P.video;movie.download=P.video;
    if(!compared){movie.click();return}
    const content=popup('导出对比视频'),form=node('form','exportForm');
    content.append(movie);
    const select=(id,items)=>{
      const el=node('select');el.id=id;
      for(const [value,text] of items){
        const option=node('option','',text);option.value=value;el.append(option);
      }
      return el;
    };
    const field=(label,el)=>{
      const line=node('label','exportRow');
      line.append(node('span','',label),el);form.append(line);
    };
    const box=(id,text,checked)=>{
      const label=node('label','check'),cb=node('input');
      cb.id=id;cb.type='checkbox';cb.checked=checked;
      label.append(cb,text);return label;
    };
    const range=select('exportRange',[['all','完整动作'],['clip','当前片段'],['custom','自定义帧段']]);
    range.options[1].disabled=!selected;
    const format=select('exportFormat',[['mp4','MP4 (H.264)'],['webm','WebM (VP8)'],['compat','WebM 兼容模式']]);
    const first=node('input'),last=node('input'),bounds=node('div','bounds');
    for(const [el,key,label] of [[first,'exportFirst','起始帧'],[last,'exportLast','结束帧']]){
      el.type='number';el.min=0;el.max=n-1;el.required=true;el.id=key;el.setAttribute('aria-label',label);
    }
    bounds.append(first,node('span','','至'),last);
    const flags=node('div','exportFlags'),info=node('div','exportInfo');
    flags.append(box('exportRed','红色透视',red),box('exportLabels','版本和帧号',true));
    const header=node('div','exportNames');
    header.append(node('span','','原动作'),icon('arrow'),node('span','','最终版（'+roundTitle(c.best)+'）'));
    form.append(header);
    field('范围',range);field('帧号',bounds);field('格式',format);form.append(flags,info);
    // Local images may be displayed in a canvas but browsers block reading
    // the pixels back. A user-selected folder supplies origin-clean Blobs.
    let files=null;
    if(location.protocol==='file:'){
      const picker=node('input');
      picker.type='file';picker.multiple=true;picker.required=true;
      picker.setAttribute('webkitdirectory','');
      picker.onchange=()=>{
        files=new Map();
        for(const file of picker.files){
          const path=file.webkitRelativePath||file.name;
          if(path.split('/').length<=2&&file.name.endsWith('.'+P.ext))files.set(file.name,file);
        }
      };
      form.append(node('p','exportInfo','自定义导出需选择本报告的 '+P.frame_dir+' 文件夹。图片仅在本机读取。下载上方完整视频无需选择文件。'));
      field('帧图文件夹',picker);
    }
    const bar=node('progress'),status=node('div','exportStatus'),actions=node('div','exportActions');
    const start=node('button','solid','开始导出'),cancel=node('button','ghost','取消');
    const again=node('a','ghost','重新下载');
    start.id='startExport';start.type='submit';cancel.type='button';cancel.hidden=again.hidden=bar.hidden=true;
    status.setAttribute('role','status');bar.setAttribute('aria-label','导出进度');
    actions.append(again,cancel,start);form.append(bar,status,actions);content.append(form);
    let job=null,url=null,closed=false;
    const rangeInfo=()=>{
      const length=+last.value-Number(first.value)+1;
      last.min=first.value||0;
      info.textContent=length>0?W+' × '+Ht+'　'+Number(fps.toFixed(3))+' fps　'+fmt(length)+' 帧　'+duration(length/fps):'结束帧不能早于起始帧';
    };
    const setRange=()=>{
      if(range.value!=='custom'){
        first.value=range.value==='clip'?selected.lo:0;
        last.value=range.value==='clip'?selected.hi:n-1;
      }
      rangeInfo();
    };
    range.onchange=setRange;
    first.oninput=last.oninput=()=>{range.value='custom';rangeInfo()};
    setRange();
    let chosen=false;
    format.onchange=()=>{chosen=true};
    start.disabled=true;
    encoderOptions('mp4').then(config=>{
      if(closed)return;
      format.options[0].disabled=!config;
      if(!config&&!chosen)format.value='webm';
      start.disabled=false;
    });
    const revoke=()=>{
      if(url){
        const old=url;setTimeout(()=>URL.revokeObjectURL(old),15000);
        url=null;
      }
      again.hidden=true;again.removeAttribute('href');
    };
    const clear=()=>{
      if(!job){revoke();status.textContent='';bar.hidden=true}
    };
    form.addEventListener('input',clear);
    const stop=()=>job?.abort();
    cancel.onclick=stop;
    dialog.addEventListener('close',()=>{closed=true;stop();revoke()},{once:true});
    form.onsubmit=async event=>{
      event.preventDefault();
      if(job||!form.reportValidity())return;
      const begin=+first.value,end=+last.value;
      const overlay=$('exportRed').checked,labels=$('exportLabels').checked;
      if(location.protocol==='file:'){
        for(let t=begin;t<=end;t++){
          if(!files?.has(imageName(t))){
            status.textContent='缺少 '+imageName(t)+'，请选择对应的 '+P.frame_dir+' 文件夹';
            status.classList.add('cross');return;
          }
        }
      }
      const ext=format.value==='mp4'?'mp4':'webm';
      const name=String(c.action).replace(/[\\/:*?"<>|\u0000-\u001f]/g,'_').slice(0,110);
      const stem=name+'_R'+c.best+'_F'+begin+'-F'+end+(overlay?'_Red':'');
      const controls=form.querySelectorAll('input,select');
      const toggle=busy=>{
        for(const el of controls)el.disabled=busy;
        start.disabled=busy;start.textContent=busy?'导出中…':'开始导出';
        cancel.hidden=!busy;
      };
      clear();job=new AbortController();toggle(true);
      bar.hidden=false;bar.max=end-begin+1;bar.value=0;
      status.classList.remove('cross');status.textContent='正在准备画面…';
      const progress=(count,total)=>{
        if(closed)return;
        bar.value=count;
        status.textContent=count===total?'正在封装视频…':
          Math.floor(count*100/total)+'%　'+fmt(count)+' / '+fmt(total)+' 帧';
      };
      try{
        const file=await encode({first:begin,last:end,format:format.value,overlay,labels,signal:job.signal,progress,files});
        if(closed||job.signal.aborted)return;
        url=URL.createObjectURL(file);
        again.download=stem+'.'+ext;again.href=url;again.hidden=false;
        status.textContent='已导出 '+fmt(end-begin+1)+' 帧，'+fix(file.size/1048576,1)+' MB';
        again.click();
      }catch(err){
        bar.hidden=true;
        if(closed)return;
        if(job.signal.aborted)status.textContent='已取消';
        else{
          status.classList.add('cross');
          status.textContent=err.message||'导出失败';
          if(format.value!=='compat'){
            format.value='compat';
            status.textContent+='。已切换到 WebM 兼容模式，可重新导出。';
          }
        }
      }finally{job=null;toggle(false)}
    };
  }
  return open;
})();
$('exportVideo').onclick=openVideoExport;
