"""Version reservations and ordered scene-video assembly; no Houdini/UI imports."""
import json
import os
import re
import shutil
import subprocess
import struct
import tempfile
from pathlib import Path


def write_json(path, data):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    fd,temp_name=tempfile.mkstemp(dir=path.parent,prefix=path.stem+'.',suffix='.tmp')
    temp=Path(temp_name)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as handle:
            handle.write(json.dumps(data,indent=2,ensure_ascii=False))
        os.replace(temp,path)
    except BaseException:
        try:
            if temp.exists():temp.unlink()
        except OSError:pass
        raise


def reserve(directory, project, shots, ffmpeg, frame_stem=None):
    """Atomic mkdir reserves even interrupted versions, never reuses them."""
    parent=Path(directory);parent.mkdir(parents=True,exist_ok=True)
    numbers=[int(m[1]) for p in parent.iterdir() if (m:=re.fullmatch(r'v(\d+)',p.name))]
    number=max(numbers,default=0)+1
    while True:
        folder=parent/f'v{number:03d}'
        try:folder.mkdir();break
        except FileExistsError:number+=1
    records=[]
    stem_fn=frame_stem or (lambda frame: f'{frame:04d}')
    for shot in shots:
        target=folder/'frames'/shot.key;target.mkdir(parents=True,exist_ok=True)
        records.append(dict(id=shot.id,name=shot.name,key=shot.key,start=shot.start,end=shot.end,
            frames=[str(target/f'{stem_fn(frame)}.png') for frame in range(shot.start,shot.end+1)]))
    from .settings import resolve_shot_settings
    resolution=resolve_shot_settings(project)['karma']['resolution']
    data=dict(version=number,status='prepared',fps=project.fps,width=int(resolution[0]),height=int(resolution[1]),
        ffmpeg=str(ffmpeg),shots=records,output=str(folder/f'{project.key}_Preview_v{number:03d}.mp4'))
    write_json(folder/'manifest.json',data)
    return folder/'manifest.json'


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def mark(path,status,**extra):
    data=load(path)
    if data.get('status')=='complete' and status!='complete':
        return
    data.update(status=status,**extra);write_json(path,data)


def ordered_frames(data):
    return [Path(frame) for shot in data['shots'] for frame in shot['frames']]


def find_ffmpeg(hfs=''):
    suffix='.exe' if os.name=='nt' else ''
    candidates=[Path(hfs)/'bin'/('hffmpeg'+suffix),Path(hfs)/'bin'/('ffmpeg'+suffix)] if hfs else []
    candidates += [Path(v) for name in ('hffmpeg','ffmpeg') if (v:=shutil.which(name))]
    for candidate in candidates:
        if candidate.is_file():return str(candidate)
    raise ValueError('FFmpeg is unavailable. Install Houdini FFmpeg support or put ffmpeg on PATH.')


def encoder(ffmpeg):
    result=subprocess.run([ffmpeg,'-hide_banner','-encoders'],capture_output=True,text=True,
                          encoding='utf-8',errors='replace',
                          timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:
        raise RuntimeError('FFmpeg failed while querying encoders (exit '+str(result.returncode)+').')
    for name in ('libx264','libopenh264'):
        if re.search(r'^\s*V\S*\s+'+name+r'\b',result.stdout,re.M):return name
    raise ValueError('FFmpeg has no supported H.264 encoder (libx264 or libopenh264).')


def concat_manifest(path,frames,fps):
    if fps is None or fps<=0:raise ValueError('Preview FPS must be positive.')
    lines=['ffconcat version 1.0']
    for frame in frames:
        value=frame.resolve().as_posix()
        if any(c in value for c in '\n\r'):raise ValueError('Preview paths cannot contain newlines.')
        value=value.replace("'", "'\\''")
        lines += ["file '"+value+"'",'option framerate '+str(fps),
                  'option pattern_type none','duration '+format(1.0/fps,'.15g')]
    Path(path).write_text('\n'.join(lines)+'\n',encoding='utf-8')


def normalized_frames(frames,folder,width,height):
    """Normalize only mismatched PNGs before FFmpeg: changing decoder sizes
    mid-stream can reset filter timestamps and introduce gaps or duplicates."""
    dimensions=[]
    for path in frames:
        with path.open('rb') as source:header=source.read(24)
        if header[:8]!=b'\x89PNG\r\n\x1a\n' or len(header)<24:
            raise ValueError('Invalid preview PNG: '+str(path))
        dimensions.append(struct.unpack('>II',header[16:24]))
    if len(set(dimensions))<=1:
        return list(frames)
    result=[]
    for index,(path,size) in enumerate(zip(frames,dimensions)):
        if size==(width,height):result.append(path);continue
        from PySide6 import QtGui,QtCore
        image=QtGui.QImage(str(path))
        if image.isNull():raise ValueError('Cannot decode preview image: '+str(path))
        scaled=image.scaled(width,height,QtCore.Qt.AspectRatioMode.KeepAspectRatio,QtCore.Qt.TransformationMode.SmoothTransformation)
        canvas=QtGui.QImage(width,height,QtGui.QImage.Format.Format_RGB888);canvas.fill(QtCore.Qt.GlobalColor.black)
        painter=QtGui.QPainter(canvas)
        try:
            painter.drawImage((width-scaled.width())//2,(height-scaled.height())//2,scaled)
        finally:
            painter.end()
        target=Path(folder)/'assembly'/f'{index:08d}.png';target.parent.mkdir(parents=True,exist_ok=True)
        if not canvas.save(str(target),'PNG'):raise OSError('Cannot save normalized preview: '+str(target))
        result.append(target)
    return result


def cleanup_frames(manifest,data):
    """Remove only this version's generated PNGs after video publication."""
    version=Path(manifest).resolve().parent
    output=Path(data['output']).resolve()
    if output.parent!=version or not output.is_file() or not output.stat().st_size:
        raise ValueError('Refusing preview cleanup without a published video in this version.')
    candidates=ordered_frames(data)+[version/'assembly'/f'{i:08d}.png' for i in range(len(ordered_frames(data)))]
    roots=[version/'frames',version/'assembly']
    for folder in roots:
        if folder.is_symlink() or folder.resolve().parent!=version:
            raise ValueError('Refusing cleanup outside the preview version: '+str(folder))
    for path in candidates:
        resolved=path.resolve()
        if not any(resolved.is_relative_to(folder.resolve()) for folder in roots):
            raise ValueError('Preview cleanup path escapes the generated frame folders: '+str(path))
        if path.is_symlink():raise ValueError('Refusing preview cleanup through a symbolic link.')
    for path in candidates:
        if path.is_file():path.unlink()
    for folder in roots:
        if not folder.exists():continue
        directories=sorted((p for p in folder.rglob('*') if p.is_dir() and not p.is_symlink()),key=lambda p:len(p.parts),reverse=True)
        for directory in [*directories,folder]:
            if directory.resolve().is_relative_to(version) and not any(directory.iterdir()):directory.rmdir()


def assemble(manifest):
    data=load(manifest);output=Path(data['output'])
    if data['status']=='complete' or output.exists():
        raise ValueError('This preview version is already complete; submit a new preview version.')
    frames=ordered_frames(data)
    if not frames:raise ValueError('No preview frames to assemble.')
    for frame in frames:
        if not frame.is_file() or frame.stat().st_size==0:
            raise ValueError('Preview frame missing or empty: '+str(frame))
    # Exactly one PNG per manifest entry. Source ranges may overlap, start at
    # negative frames, or contain gaps between shots; filenames never sort us.
    width=(int(data['width'])+1)//2*2;height=(int(data['height'])+1)//2*2
    temp=output.with_name(output.stem+'.partial.mp4')
    progress=output.parent/'ffmpeg_progress.txt';log=output.parent/'ffmpeg.log'
    ordered=output.parent/'frames.ffconcat'
    published=False
    process=None
    try:
        concat_manifest(ordered,normalized_frames(frames,output.parent,width,height),data['fps'])
        codec=encoder(data['ffmpeg'])
        cmd=[data['ffmpeg'],'-hide_banner','-y','-f','concat','-safe','0','-i',str(ordered),
             '-an','-vf',
             f'scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1',
             '-c:v',codec,'-pix_fmt','yuv420p','-fps_mode','passthrough','-frames:v',str(len(frames)),
             '-movflags','+faststart','-progress',str(progress),str(temp)]
        mark(manifest,'assembling')
        with log.open('wb') as stderr:
            process=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=stderr,stderr=stderr,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:result=process.wait()
            except BaseException:
                if process.poll() is None:
                    try:process.kill()
                    except OSError:pass
                    try:process.wait()
                    except OSError:pass
                raise
        if result:raise RuntimeError('FFmpeg failed (exit '+str(result)+'). See '+str(log))
        counts=re.findall(r'^frame=\s*(\d+)\s*$',progress.read_text(encoding='utf-8',errors='replace'),re.M)
        if not counts or int(counts[-1])!=len(frames):
            raise RuntimeError('FFmpeg frame count does not match the ordered preview manifest. See '+str(log))
        if not temp.is_file() or not temp.stat().st_size:raise RuntimeError('FFmpeg produced no video.')
        # Refuse to replace an already-published result, including concurrent cooks.
        if os.name=='nt':os.rename(temp,output)  # Windows rename refuses existing targets.
        else:
            try:
                os.link(temp,output)
                temp.unlink()
            except OSError as exc:
                import errno
                if exc.errno not in (errno.EOPNOTSUPP,errno.EPERM,errno.EXDEV):raise
                if output.exists():raise FileExistsError(str(output)) from exc
                os.replace(temp,output)
        published=True
    except Exception as exc:
        if not published:
            try:
                current=load(manifest)
                if current.get('status')!='complete':
                    mark(manifest,'failed',error=str(exc)+'; FFmpeg log: '+str(log))
            except Exception:pass
        raise RuntimeError('Scene preview assembly failed. '+str(exc)+'; '+str(log)) from exc
    mark(manifest,'complete',frame_count=len(frames))
    try:
        cleanup_frames(manifest,data)
        mark(manifest,'complete',frames_removed=True)
    except (OSError,ValueError) as exc:
        try:mark(manifest,'complete',cleanup_warning=str(exc))
        except Exception:pass
    return str(output)
