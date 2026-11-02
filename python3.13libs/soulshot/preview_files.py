"""Version reservations and ordered scene-video assembly; no Houdini/UI imports."""
import json
import os
import re
import shutil
import subprocess
import struct
from pathlib import Path


def write_json(path, data):
    path=Path(path);temp=path.with_suffix('.tmp')
    temp.write_text(json.dumps(data,indent=2,ensure_ascii=False),encoding='utf-8')
    os.replace(temp,path)


def reserve(directory, project, shots, ffmpeg):
    """Atomic mkdir reserves even interrupted versions, never reuses them."""
    parent=Path(directory);parent.mkdir(parents=True,exist_ok=True)
    numbers=[int(m[1]) for p in parent.iterdir() if (m:=re.fullmatch(r'v(\d+)',p.name))]
    number=max(numbers,default=0)+1
    while True:
        folder=parent/f'v{number:03d}'
        try:folder.mkdir();break
        except FileExistsError:number+=1
    records=[]
    for shot in shots:
        target=folder/'frames'/shot.key;target.mkdir(parents=True)
        records.append(dict(id=shot.id,name=shot.name,key=shot.key,start=shot.start,end=shot.end,
            frames=[str(target/f'{frame:04d}.png') for frame in range(shot.start,shot.end+1)]))
    data=dict(version=number,status='prepared',fps=project.fps,width=project.width,height=project.height,
        ffmpeg=str(ffmpeg),shots=records,output=str(folder/f'{project.key}_Preview_v{number:03d}.mp4'))
    write_json(folder/'manifest.json',data)
    return folder/'manifest.json'


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def mark(path,status,**extra):
    data=load(path);data.update(status=status,**extra);write_json(path,data)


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
                          timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    for name in ('libx264','libopenh264'):
        if re.search(r'\b'+name+r'\b',result.stdout):return name
    raise ValueError('FFmpeg has no supported H.264 encoder (libx264 or libopenh264).')


def concat_manifest(path,frames,fps):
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
    result=[]
    for index,path in enumerate(frames):
        with path.open('rb') as source:header=source.read(24)
        if header[:8]!=b'\x89PNG\r\n\x1a\n' or len(header)<24:
            raise ValueError('Invalid preview PNG: '+str(path))
        if struct.unpack('>II',header[16:24])==(width,height):result.append(path);continue
        from PySide6 import QtGui,QtCore
        image=QtGui.QImage(str(path))
        if image.isNull():raise ValueError('Cannot decode preview image: '+str(path))
        scaled=image.scaled(width,height,QtCore.Qt.AspectRatioMode.KeepAspectRatio,QtCore.Qt.TransformationMode.SmoothTransformation)
        canvas=QtGui.QImage(width,height,QtGui.QImage.Format.Format_RGB888);canvas.fill(QtCore.Qt.GlobalColor.black)
        painter=QtGui.QPainter(canvas)
        painter.drawImage((width-scaled.width())//2,(height-scaled.height())//2,scaled);painter.end()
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
    concat_manifest(ordered,normalized_frames(frames,output.parent,width,height),data['fps'])
    codec=encoder(data['ffmpeg'])
    cmd=[data['ffmpeg'],'-hide_banner','-y','-f','concat','-safe','0','-i',str(ordered),
         '-an','-vf',
         f'scale={width}:{height}:force_original_aspect_ratio=decrease,pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1',
         '-c:v',codec,'-pix_fmt','yuv420p','-fps_mode','passthrough','-frames:v',str(len(frames)),
         '-movflags','+faststart','-progress',str(progress),str(temp)]
    mark(manifest,'assembling')
    process=None
    try:
        with log.open('wb') as stderr:
            process=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=stderr,stderr=stderr,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:result=process.wait()
            except BaseException:
                process.kill();process.wait();raise
        if result:raise RuntimeError('FFmpeg failed (exit '+str(result)+'). See '+str(log))
        counts=re.findall(r'^frame=(\d+)$',progress.read_text(),re.M)
        if not counts or int(counts[-1])!=len(frames):
            raise RuntimeError('FFmpeg frame count does not match the ordered preview manifest. See '+str(log))
        if not temp.is_file() or not temp.stat().st_size:raise RuntimeError('FFmpeg produced no video.')
        # Refuse to replace an already-published result, including concurrent cooks.
        if os.name=='nt':os.rename(temp,output)  # Windows rename refuses existing targets.
        else:
            os.link(temp,output)
            temp.unlink()
        mark(manifest,'complete',frame_count=len(frames))
        try:
            cleanup_frames(manifest,data)
            mark(manifest,'complete',frames_removed=True)
        except (OSError,ValueError) as exc:
            mark(manifest,'complete',cleanup_warning=str(exc))
        return str(output)
    except BaseException as exc:
        mark(manifest,'failed',error=str(exc)+'; FFmpeg log: '+str(log))
        raise RuntimeError('Scene preview assembly failed. '+str(exc)+'; '+str(log)) from exc
