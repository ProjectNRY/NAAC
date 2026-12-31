"""Archive the two editable Action datablocks without saving a user's scene."""
from pathlib import Path
import bpy
from .action_edit import fingerprint


def archive_actions(info,source,selected):
    slot=info['slot']
    actions=[source,selected or source]
    hashes=[fingerprint(a,slot) for a in actions]
    if hashes[0]!=info['source_hash'] or hashes[1]!=(info.get('preview_hash') or hashes[0]):
        raise RuntimeError('待存档动作与已复核动作不一致')
    root=Path(info['output'])
    library=root/'Actions.blend'
    if library.exists(): raise FileExistsError('动作库已经存在，请选用独立报告目录')
    part=root/'ActionsPending.blend'
    if part.exists(): raise FileExistsError('目录内存在未完成的动作存档')
    bpy.data.libraries.write(str(part),set(actions),fake_user=True,compress=True)
    with bpy.data.libraries.load(str(part),link=False) as (available,_):
        if not {a.name for a in actions}.issubset(available.actions):
            raise RuntimeError('动作库缺少预期动作')
    part.replace(library)
    info['archive']=dict(file=library.name,before=actions[0].name,after=actions[1].name,
                         count=len(set(actions)),size=library.stat().st_size)
    return info['archive']
