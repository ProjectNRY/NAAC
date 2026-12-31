# SPDX-License-Identifier: LicenseRef-NGPL-3.0
"""Publish ordinary frame files and a seekable movie from the same encoded bytes."""
from fractions import Fraction
from pathlib import Path
import struct
from tempfile import TemporaryDirectory


def _uint(value):
    return value.to_bytes(max(1, (value.bit_length()+7)//8), 'big')


def _element(tag, body):
    """EBML IDs include the length marker. Sizes reserve the all-ones value."""
    n = len(body)
    width = ((n+1).bit_length()+6)//7
    return _uint(tag) + _uint((1 << (7*width)) | n) + body


def _number(tag, value):
    return _element(tag, _uint(value))


def _vp8(pic, width, height):
    if pic[:4] != b'RIFF' or pic[8:12] != b'WEBP':
        raise ValueError('无效 WebP 文件')
    pos = 12
    while pos+8 <= len(pic):
        size = int.from_bytes(pic[pos+4:pos+8], 'little')
        end = pos+8+size
        if end > len(pic):
            break
        if pic[pos:pos+4] == b'VP8 ' and size >= 10:
            data = memoryview(pic)[pos+8:end]
            w, h = struct.unpack_from('<HH', data, 6)
            if (data[0] & 1 or data[3:6] != b'\x9d\x01\x2a' or
                    (w & 0x3fff, h & 0x3fff) != (width, height)):
                break
            return data
        pos = end+(size & 1)
    raise ValueError('回放需要与构图尺寸一致的 VP8 关键帧')


def _webm(file, frames, width, height, fps, count):
    """Remux the VP8 keyframes from libwebp without decoding or re-encoding."""
    e, num = _element, _number
    file.write(e(0x1a45dfa3, num(0x4286,1)+num(0x42f7,1)+num(0x42f2,4)+num(0x42f3,8)
                 +e(0x4282,b'webm')+num(0x4287,2)+num(0x4285,2)))
    file.write(_uint(0x18538067)+b'\x01'+b'\xff'*7)
    start = file.tell()
    app = b'NAAC-Solver'
    file.write(e(0x1549a966, num(0x2ad7b1,1000000)+e(0x4489,struct.pack('>d',count*1000/fps))
                 +e(0x4d80,app)+e(0x5741,app)))
    track = (num(0xd7,1)+num(0x73c5,1)+num(0x83,1)+num(0x9c,0)+e(0x86,b'V_VP8')
             +num(0x23e383,round(1e9/fps))+e(0xe0,num(0xb0,width)+num(0xba,height)))
    file.write(e(0x1654ae6b, e(0xae,track)))
    cues = bytearray()
    for t, pic in enumerate(frames):
        stamp = round(t*1000/fps)
        offset = file.tell()-start
        try:
            data = _vp8(pic, width, height)
        except ValueError as exc:
            raise ValueError(f'回放 F{t}，{exc}') from exc
        block = e(0xa3, b'\x81\x00\x00\x80'+data)
        file.write(e(0x1f43b675, num(0xe7,stamp)+block))
        cues.extend(e(0xbb, num(0xb3,stamp)+e(0xb7,num(0xf7,1)+num(0xf1,offset))))
    file.write(e(0x1c53bb6b, cues))
    size = file.tell()-start
    file.seek(start-8)
    file.write((size | (1 << 56)).to_bytes(8, 'big'))


def _png_movie(file, frames, width, height, fps, count):
    """QuickTime PNG track for machines without an external video encoder."""
    def u32(*values):
        return struct.pack('>'+str(len(values))+'I', *values)

    def atom(tag, data):
        return u32(8+len(data))+tag+data

    def full(tag, data):
        return atom(tag, u32(0)+data)

    rate = Fraction(str(fps)).limit_denominator(10000)
    scale, tick = rate.numerator, rate.denominator
    duration = count*tick
    file.write(atom(b'ftyp', b'qt  '+u32(0)+b'qt  '))
    mdat = file.tell()
    file.write(struct.pack('>I4sQ', 1, b'mdat', 0))
    offset = file.tell()
    sizes = bytearray()
    for t, pic in enumerate(frames):
        if (pic[:8] != b'\x89PNG\r\n\x1a\n' or pic[12:16] != b'IHDR'
                or pic[16:24] != u32(width,height) or pic[-8:-4] != b'IEND'):
            raise ValueError(f'回放 F{t} 的 PNG 格式或尺寸有误')
        sizes.extend(u32(len(pic)))
        file.write(pic)
    end = file.tell()
    file.seek(mdat+8)
    file.write(struct.pack('>Q',end-mdat))
    file.seek(end)
    matrix = u32(65536,0,0,0,65536,0,0,0,1<<30)
    mvhd = full(b'mvhd', u32(0,0,scale,duration,65536,1<<24,0,0)+matrix+bytes(24)+u32(2))
    tkhd = atom(b'tkhd', u32(7,0,0,1,0,duration)+bytes(16)+matrix+u32(width<<16,height<<16))
    mdhd = full(b'mdhd', u32(0,0,scale,duration,0))
    hdlr = full(b'hdlr', b'mhlrvide'+bytes(13))
    vmhd = atom(b'vmhd', u32(1,0,0))
    dinf = atom(b'dinf', full(b'dref', u32(1)+atom(b'alis',u32(1))))
    desc = atom(b'png ', bytes(6)+struct.pack('>H',1)+bytes(16)+struct.pack('>HH',width,height)
                +u32(72<<16,72<<16,0)+struct.pack('>H',1)+b'\x03PNG'+bytes(28)
                +struct.pack('>HH',24,65535))
    stbl = atom(b'stbl', full(b'stsd',u32(1)+desc)+full(b'stts',u32(1,count,tick))
                +full(b'stsc',u32(1,1,count,1))+full(b'stsz',u32(0,count)+sizes)
                +full(b'stco',u32(1,offset)))
    mdia = atom(b'mdia', mdhd+hdlr+atom(b'minf',vmhd+dinf+stbl))
    file.write(atom(b'moov', mvhd+atom(b'trak',tkhd+mdia)))


def publish_media(out, cam, images, progress=None):
    """Consume each image exactly once. Never publish a partial movie or frame set."""
    ext = cam['ext']
    if ext not in ('webp','png'):
        raise ValueError('未知回放格式')
    write_movie, name = ((_webm, 'Playback.webm') if ext == 'webp'
                         else (_png_movie, 'Playback.mov'))
    count = int(cam['frames'])
    if count < 1 or not (0 < cam['fps'] <= 1000):
        raise ValueError('回放帧数或帧率有误')
    out = Path(out)
    with TemporaryDirectory(dir=out, prefix='.replay-') as staging:
        stage = Path(staging)
        # A re-export must leave the previous report's frames usable until
        # the replacement has been written. Never delete user-added files.
        frames = stage/'Frames'
        frames.mkdir()
        destination = out/'Frames'
        if destination.exists():
            destination = out/('Frames-'+stage.name.removeprefix('.replay-'))

        def save_frames():
            seen = 0
            for t, pic in enumerate(images):
                if t >= count:
                    raise ValueError('回放帧数超出范围')
                (frames/f'{t:06d}.{ext}').write_bytes(pic)
                seen += 1
                if progress and (t % 35 == 0 or seen == count):
                    progress('保存帧图与视频', seen, count)
                yield pic
            if seen != count:
                raise ValueError(f'缺少回放画面 F{seen}')

        with (stage/name).open('wb') as file:
            write_movie(file, save_frames(), cam['width'], cam['height'], cam['fps'], count)
        frames.replace(destination)
        (stage/name).replace(out/name)
    return dict(frame_dir=destination.name, video=name)
