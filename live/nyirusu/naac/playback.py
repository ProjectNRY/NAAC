"""Workbench frame projection and streaming image writer."""
from pathlib import Path
import shutil
import struct
import subprocess
import zlib

import numpy as np


class MeshFrames:
    def __init__(self, folder):
        from .naac_frames import load_capture
        meta, self.x, self.f = load_capture(folder)
        self.fixed = meta['face_format']=='constant'
        self.n = len(self.x)


class Projection:
    def __init__(self,cam):
        self.matrix=np.array(cam['basis'])*cam['scale']
        self.center=np.array(cam['centres'])*cam['scale']
        self.w=cam['width']
        self.h=cam['height']

    def mesh(self,points,t,side):
        p=points@self.matrix.T-self.center[t]
        p[:,0]+=(side-.5)*self.w/2
        return p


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
