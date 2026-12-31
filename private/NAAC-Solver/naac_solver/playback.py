# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Prepare an offline review with frame files, a movie and vector overlays."""
import base64
from itertools import islice
import json
from pathlib import Path
import shutil
import struct
import subprocess
from tempfile import TemporaryDirectory
import zlib

import numpy as np
from .native import kernels
from .markers import Overlay
from .guidance import frontal_basis


WIDTH,HEIGHT=1536,960


def camera(a,b):
    """One horizontal axis, one scale and one centre track for both actions."""
    a.assert_same(b)
    basis=frontal_basis(a)
    bounds=[]
    for data in ((a,) if a is b else (a,b)):
        span=[]
        for t in range(data.n):
            p=data.x[t]@basis.T
            span.append((p.min(0),p.max(0)))
        bounds.append(np.asarray(span))
    lo=np.minimum(bounds[0][:,0],bounds[-1][:,0])
    hi=np.maximum(bounds[0][:,1],bounds[-1][:,1])
    reach=(hi-lo).max(0)
    total=hi.max(0)-lo.min(0)
    # Allow normal jumps and floorwork to remain in the same world framing.
    size=max(reach[2],min(total[2],1.5*reach[2]),1.)
    scale=min((HEIGHT-60)/size,(WIDTH/2-50)/max(reach[0],1.))
    centre=np.broadcast_to((hi.max(0)+lo.min(0))/2.,lo.shape).copy()
    for axis,budget in ((0,(WIDTH/4-20)/scale),(2,(HEIGHT/2-22)/scale)):
        if total[axis]>budget*2:
            radius=min(max(1,round(a.fps*.3)),a.n)
            filt=np.hanning(radius*2+1)
            track=np.pad((lo[:,axis]+hi[:,axis])*.5,radius,mode='edge')
            smoothed=np.convolve(track,filt/filt.sum(),mode='valid')
            centre[:,axis]=np.clip(smoothed,hi[:,axis]-budget,lo[:,axis]+budget)
    centre[:,1]=(lo[:,1]+hi[:,1])*.5
    columns=1 if a is b else 2
    return dict(basis=basis.tolist(),centres=centre.tolist(),scale=float(scale),
                width=columns*WIDTH//2,height=HEIGHT,frames=a.n,fps=a.fps,columns=columns)


class Projection:
    def __init__(self,cam):
        self.matrix=np.array(cam['basis'])*cam['scale']
        self.center=np.array(cam['centres'])*cam['scale']
        self.w=cam['width']
        self.h=cam['height']
        self.columns=cam.get('columns',2)

    def mesh(self,points,t,side):
        p=points@self.matrix.T-self.center[t]
        p[:,0]+=(side+.5)*self.w/self.columns-self.w/2
        return p

    def screen(self,points,t,side):
        p=points@self.matrix[[0,2]].T-self.center[t,[0,2]]
        p[...,0]+=(side+.5)*self.w/self.columns
        p[...,1]=self.h*.5-p[...,1]
        return np.rint(p*16).clip(0,65535).astype('<u2')


def b64(data):
    return base64.b64encode(data).decode('ascii')


def marks(projection,data,layer,t,side):
    faces,lines=layer.frame(t)
    triangles=projection.screen(data.x[t,data.f[t,faces]],t,side)
    # Consistent winding lets Canvas fill all overlapping triangles in one
    # translucent path without cancelling or darkening different skin layers.
    if len(triangles):
        a,b,c=triangles.astype(np.int64).transpose(1,0,2)
        ab,ac=b-a,c-a
        area=ab[:,0]*ac[:,1]-ab[:,1]*ac[:,0]
        triangles[area<0]=triangles[area<0,::-1]
        triangles=triangles[area!=0]
    segments=projection.screen(lines,t,side)
    return b64(triangles.tobytes()),b64(segments.tobytes())

def _png(pixels):
    """Dependency-free fallback when no system FFmpeg is available."""
    def block(name,data):
        return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data))
    height,width,_=pixels.shape
    rows=np.empty((height,width*3+1),'u1')
    rows[:,0]=1
    rows[:,1:4]=pixels[:,0,:]
    rows[:,4:]=(pixels[:,1:]-pixels[:,:-1]).reshape(height,-1)
    head=struct.pack('>IIBBBBB',width,height,8,2,0,0,0)
    return (b'\x89PNG\r\n\x1a\n'+block(b'IHDR',head)
            +block(b'IDAT',zlib.compress(rows.tobytes(),3))+block(b'IEND',b''))


class Writer:
    """Stream paired viewport frames to disk. Memory is independent of clip length."""
    def __init__(self,root,w,h,*,png=False):
        self.path=Path(root)/'Frames'
        self.path.mkdir(exist_ok=True)
        self.pipe=None
        self.count=0
        self.w,self.h=w,h
        ffmpeg=shutil.which('ffmpeg') if not png else None
        if ffmpeg:
            # Explicit image2 output preserves exact frame numbers and random
            # access. No viewer plugin, remote resources or live server needed.
            args=[ffmpeg,'-nostdin','-v','error','-y','-f','rawvideo','-pix_fmt','rgb24',
                  '-s:v',f'{w}x{h}','-i','pipe:0','-an','-c:v','libwebp','-quality','90',
                  '-compression_level','2','-start_number','0','-f','image2','%06d.webp']
            with (self.path.parent/'Encoder.log').open('ab') as log:
                self.pipe=subprocess.Popen(args,cwd=self.path,stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,stderr=log,bufsize=w*h*3,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.ext='webp' if self.pipe else 'png'

    def write(self,pixels):
        if pixels.shape!=(self.h,self.w,3) or pixels.dtype!=np.uint8:
            raise ValueError('回放画面尺寸有误')
        if self.pipe:
            self.pipe.stdin.write(memoryview(pixels).cast('B'))
        else:
            (self.path/f'{self.count:06d}.png').write_bytes(_png(pixels))
        self.count+=1

    def close(self,abort=False):
        if self.pipe:
            pipe=self.pipe
            self.pipe=None
            if abort and pipe.poll() is None:
                pipe.terminate()
            try:
                pipe.stdin.close()
            except BrokenPipeError:
                pass
            try:
                status=pipe.wait(timeout=12)
            except subprocess.TimeoutExpired:
                pipe.kill()
                pipe.wait()
                raise RuntimeError('画面压缩进程未能退出')
            if status and not abort:
                raise RuntimeError('画面压缩失败，见 Encoder.log')
        if not abort:
            for t in range(self.count):
                if (self.path/f'{t:06d}.{self.ext}').stat().st_size<32:
                    raise RuntimeError(f'回放缺失 F{t}')


def render_page(target,page,payload,overlays,count):
    """Classic script sidecars work on file:// without fetching local JSON."""
    stride=32
    overlays=iter(overlays)
    with TemporaryDirectory(dir=target.parent,prefix='.viewer-') as scratch:
        stage=Path(scratch)
        destination=target.parent/'Overlays'
        if destination.exists():
            destination=target.parent/('Overlays-'+stage.name.removeprefix('.viewer-'))
        chunks=stage/'Overlays'
        chunks.mkdir()
        for first in range(0,count,stride):
            rows=list(islice(overlays,stride))
            if len(rows)!=min(stride,count-first):
                raise ValueError(f'回放透视数据不完整 F{first}')
            script='document.currentScript.naac='+json.dumps(rows,separators=(',',':'))+';\n'
            (chunks/f'{first:06d}.js').write_text(script,encoding='utf8')
        with (stage/'ReviewData.js').open('w',encoding='utf8',newline='') as f:
            f.write('window.NAAC_REPORT=')
            f.write(payload)
            f.write(';\nwindow.NAAC_OVERLAYS=')
            json.dump(dict(folder=destination.name,stride=stride),f)
            f.write(';\n')
        (stage/target.name).write_text(page,encoding='utf8')
        chunks.replace(destination)
        (stage/'ReviewData.js').replace(target.with_name('ReviewData.js'))
        (stage/target.name).replace(target)


def overlay_frames(a,b,cam,progress):
    """Only vector coordinates go into the data sidecar, never image bytes."""
    projection=Projection(cam)
    samples=(a,) if a is b else (a,b)
    layers=[Overlay(s.src) for s in samples]
    for t in range(a.n):
        record=[]
        for side,data in enumerate(samples):
            record.extend(marks(projection,data,layers[side],t,side))
        if progress and (t%35==0 or t==a.n-1):
            progress('整理透视标记',t+1,a.n)
        yield record


def software(root,before,after,progress=None,*,png=False):
    """Software preview of the two captured triangle sequences."""
    import ctypes as ct
    import time
    started=time.perf_counter()
    cam=camera(before,after)
    proj=Projection(cam)
    dll=kernels()
    call=dll.cc_preview
    call.argtypes=[ct.c_int]*4+[ct.c_void_p]*3
    call.restype=ct.c_int
    writer=Writer(root,proj.w,proj.h,png=png)
    try:
        for t in range(before.n):
            rgb=np.empty((proj.h,proj.w,3),'u1')
            rgb[:]=[50,57,68]
            for j,d in enumerate((before,after)[:proj.columns]):
                p=np.ascontiguousarray(proj.mesh(d.x[t],t,j),dtype='f8')
                p[:,0]+=proj.w*.5
                p[:,2]=proj.h*.5-p[:,2]
                f=np.ascontiguousarray(d.f[t],dtype='i4')
                if p.shape!=(len(p),3) or f.shape!=(len(f),3): raise ValueError('人台采样维度错误')
                code=call(proj.w,proj.h,len(p),len(f),p.ctypes.data,f.ctypes.data,rgb.ctypes.data)
                if code: raise RuntimeError(f'回放网格错误 {code}，F{t}')
            if proj.columns==2:
                rgb[:,proj.w//2-1:proj.w//2+1]=[29,36,46]
            writer.write(rgb)
            if progress and (t%10==0 or t==before.n-1):progress('制作网格回放',t+1,before.n)
        writer.close()
    except Exception:
        writer.close(abort=True)
        raise
    cam.update(ext=writer.ext,seconds=time.perf_counter()-started,renderer='CPU 网格')
    return cam


def prepare(root,a,b,progress=None):
    cached=root/'Camera.json'
    if cached.exists():
        cam=json.loads(cached.read_text(encoding='utf8'))
        if (cam.get('frames')==a.n and cam.get('ext') in ('webp','png') and
                all((root/'Frames'/f"{t:06d}.{cam['ext']}").is_file() for t in range(a.n))):
            return cam
    try:
        cam=software(root,a,b,progress)
    except (OSError,RuntimeError):
        if not shutil.which('ffmpeg'): raise
        cam=software(root,a,b,progress,png=True)
    cached.write_text(json.dumps(cam,ensure_ascii=False),encoding='utf8')
    return cam
