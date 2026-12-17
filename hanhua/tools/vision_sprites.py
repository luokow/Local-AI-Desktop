"""Match visible lettering to local, unpacked Unity UI sprites without running the game."""
from __future__ import annotations

from dataclasses import dataclass
import math
import stat
import struct

from vision_service import Cancelled


def plain_path(root, path):
    """Ignore links inside the selected directory, including Windows junctions."""
    try:
        for p in (path, *path.parents):
            s = p.lstat()
            if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                return False
            if p == root:
                return True
    except OSError:
        pass
    return False


@dataclass(frozen=True)
class Button:
    scene: str
    control: str
    sprite: str
    bundle: str
    container: str
    sprite_id: int
    texture_id: int
    inactive: str = ""
    colors: tuple = ()


@dataclass(frozen=True)
class Match:
    box: tuple
    button: Button
    score: float
    tinted: bool


@dataclass(frozen=True)
class Caption:
    """A possible region for OCR, never proof that a control is on screen."""
    scene: str
    control: str
    source: str
    box: tuple
    button: bool


def _screen_rect(objects, path, canvas, size):
    """Project unrotated RectTransforms on a scale-with-screen-size canvas."""
    if canvas.get("m_UiScaleMode")!=1:
        return
    w,h=size
    ref=canvas["m_ReferenceResolution"]
    sx,sy=w/ref["x"],h/ref["y"]
    mode=canvas["m_ScreenMatchMode"]
    if min(sx,sy)<=0 or mode not in (0,1,2):
        return
    if mode==0:
        t=canvas["m_MatchWidthOrHeight"]
        if not 0<=t<=1:
            return
        scale=sx**(1-t)*sy**t
    else:
        scale=(min if mode==1 else max)(sx,sy)
    if not math.isfinite(scale):
        return
    origin=[0.,0.]
    extent=[w,h]
    for node in reversed(path[:-1]):
        tr=objects[_local(objects[node]["m_Component"][0]["component"])]
        if (any(abs(tr["m_LocalRotation"][k])>.0001 for k in "xyz")
                or any(tr["m_LocalScale"][k]!=1 for k in "xy")):
            return
        for i,k in enumerate("xy"):
            a,b=tr["m_AnchorMin"][k],tr["m_AnchorMax"][k]
            delta=tr["m_SizeDelta"][k]*scale
            origin[i]+=a*extent[i]+tr["m_AnchoredPosition"][k]*scale-tr["m_Pivot"][k]*delta
            extent[i]=(b-a)*extent[i]+delta
    x,y=origin
    width,height=extent
    if 12<=width<=min(w*.6,1200) and 8<=height<=min(h*.25,200):
        box=round(x),round(h-y-height),round(x+width),round(h-y)
        if 0<=box[0]<box[2]<=w and 0<=box[1]<box[3]<=h:
            return box


def _captions(objects, size, scene):
    """Only use active, bounded UI labels. Runtime visibility still requires OCR."""
    from unity_xuat import UI_REFERENCES
    active=[o for o in objects.values() if o.get("m_Enabled")]
    canvases={_local(o.get("m_GameObject")):o for o in active if "m_ReferenceResolution" in o}
    buttons={_local(o.get("m_GameObject")) for o in active if "m_OnClick" in o}
    for obj in active:
        text=obj.get("m_text") or obj.get("m_Text")
        if not isinstance(text,str) or text not in UI_REFERENCES:
            continue
        try:
            path,visible=_hierarchy(objects,_local(obj.get("m_GameObject")))
            if (not path or not visible or path[-1] not in canvases
                    or obj.get("m_Color",{}).get("a",1)<=0):
                continue
            box=_screen_rect(objects,path,canvases[path[-1]],size)
            if box:
                button=next((n for n in path if n in buttons),None)
                parent=button or path[min(1,len(path)-1)]
                yield Caption(scene,objects[parent]["m_Name"],text,box,button is not None)
        except (KeyError,TypeError,ValueError,ArithmeticError,IndexError,AttributeError):
            # A missing or incompatible transform must not suppress sprite checks.
            continue


def _resolve(obj, ptr, files, kind):
    """A path ID is unique only inside its own serialized file."""
    if not ptr or not ptr.get("m_PathID"):
        return None
    owner = obj.assets_file
    i = ptr["m_FileID"]
    if i:
        if i<1 or i>len(owner.externals):
            return None
        owner = files.get(owner.externals[i-1].path.split("/")[-1])
    ref = owner.objects.get(ptr["m_PathID"]) if owner else None
    return ref if ref and ref.type.name==kind else None


def _local(ptr):
    return ptr.get("m_PathID") if ptr and ptr.get("m_FileID")==0 else None


def _hierarchy(objects, node):
    path = []
    active = True
    while node and node not in path and len(path)<48:
        obj = objects.get(node,{})
        if not obj.get("m_Component"):
            return (),False
        active &= bool(obj.get("m_IsActive"))
        path.append(node)
        transform = objects.get(_local(obj["m_Component"][0]["component"]),{})
        parent = _local(transform.get("m_Father"))
        if parent==0:
            return tuple(path),active
        node = _local(objects.get(parent,{}).get("m_GameObject"))
    return (),False


def _colors(button):
    palette = button.get("m_Colors")
    if not palette or button.get("m_Transition")!=1:
        return ()
    return tuple(tuple(round(255*palette[k][c]) for c in "rgb")
                 for k in ("m_NormalColor","m_SelectedColor","m_HighlightedColor") if k in palette)


def _mask(texture, rect, np):
    t = texture.read()
    if (t.m_Width!=rect["width"] or t.m_Height!=rect["height"] or rect["x"] or rect["y"]
            or not 8<=t.m_Height<=1024 or not 12<=t.m_Width<=4096 or t.m_Width*t.m_Height>1_500_000):
        return None
    # No searching the file system for a missing texture stream.
    stream = getattr(t,"m_StreamData",None)
    if stream and stream.size:
        name = texture.assets_file.name + ".resS"
        if (stream.path.split("/")[-1]!=name or name not in texture.assets_file.parent.files
                or stream.size>8*1024**2):
            return None
    rgba = np.asarray(t.image.convert("RGBA"))
    a = rgba[:,:,3]
    ys,xs = np.where(a>128)
    if not len(xs) or np.mean(rgba[ys,xs,:3])<185:
        return None
    crop = a[ys.min():ys.max()+1,xs.min():xs.max()+1]
    if crop.shape[0]>=8 and crop.shape[1]>=crop.shape[0] and .02<(crop>128).mean()<.57:
        return crop.copy()


def _scene(env, relative, session, np, *, layouts=None, size=None):
    files = {o.assets_file.name:o.assets_file for o in env.objects}
    if not any(o.type.name=="Sprite" for o in env.objects):
        return
    scenes = {str(k) for o in env.objects if o.type.name=="AssetBundle"
              for k,_ in o.read_typetree().get("m_Container",()) if str(k).lower().endswith(".unity")}
    if len(scenes)!=1:
        return
    for f in files.values():
        if f.name.endswith(".sharedAssets"):
            continue
        objects = {}
        disabled = []
        for i,o in enumerate(f.objects.values()):
            if not i%128:
                session.wait()
            if o.type.name in ("GameObject","RectTransform","Transform","MonoBehaviour"):
                try:
                    objects[o.path_id] = o.read_typetree()
                except (ValueError, TypeError, KeyError, AttributeError):
                    continue
        if layouts is not None:
            scene=next(iter(scenes))
            labels=layouts.setdefault((relative,scene),[])
            for caption in _captions(objects,size,scene):
                if len(labels)>=24:
                    break
                labels.append(caption)
        for entry in objects.values():
            text = entry.get("m_text") or entry.get("m_Text")
            if isinstance(text,str) and 1<=len(text.strip())<=64:
                path,active = _hierarchy(objects,_local(entry.get("m_GameObject")))
                if path and (not active or not entry.get("m_Enabled")):
                    disabled.append((path,text.strip()))
        for button in objects.values():
            target = _local(button.get("m_TargetGraphic"))
            if not target or "m_OnClick" not in button or not button.get("m_Enabled"):
                continue
            graphic = objects.get(target,{})
            node = _local(button.get("m_GameObject"))
            path,active = _hierarchy(objects,_local(graphic.get("m_GameObject")))
            if not active or node not in path or not graphic.get("m_Enabled") or graphic.get("m_Color",{}).get("a",1)<=0:
                continue
            sprite = _resolve(f.objects[target],graphic.get("m_Sprite"),files,"Sprite")
            if not sprite:
                continue
            meta = sprite.read_typetree()
            texture = _resolve(sprite,meta.get("m_RD",{}).get("texture"),files,"Texture2D")
            if not texture or _local(meta.get("m_SpriteAtlas"))!=0:
                continue
            mask = _mask(texture,meta["m_Rect"],np)
            if mask is None:
                continue
            alternatives = {label for group,label in disabled if node in group}
            yield Button(next(iter(scenes)), objects[node]["m_Name"], meta["m_Name"], relative,
                         sprite.assets_file.name, sprite.path_id, texture.path_id,
                         next(iter(alternatives)) if len(alternatives)==1 else "", _colors(button)),mask


def _scene_bytes(stream, size):
    """Check the small UnityFS directory and bound expansion before loading a scene."""
    import unity_xuat as xu
    header = stream.read(1024)
    if not xu._unityfs_header_is_valid(header,size):
        return 0
    _,packed,expanded,flags,end = xu._unityfs_header_fields(header)
    if packed>128*1024 or expanded>512*1024 or flags&63 not in (0,2,3):
        raise ValueError("不支持该资源目录")
    if int.from_bytes(header[8:12],"big")>=7:
        end = (end+15)&~15
    stream.seek(size-packed if flags&128 else end)
    meta = stream.read(packed)
    if flags&63:
        import lz4.block
        meta = lz4.block.decompress(meta,uncompressed_size=expanded)
    if len(meta)!=expanded or len(meta)<24:
        raise ValueError("资源目录不完整")
    count = int.from_bytes(meta[16:20],"big")
    if 24+10*count>len(meta) or count>8192:
        raise ValueError("资源块数异常")
    if b".sharedAssets\0" not in meta[24+10*count:]:
        return 0
    total = 0
    for i in range(count):
        amount,compressed,codec = struct.unpack_from(">IIH",meta,20+10*i)
        total += amount
        if total>64*1024**2 or compressed>size or codec&63 not in (0,2,3):
            raise ValueError("资源块超出读取范围")
    return total


def _index(session, data, notices, UnityPy, np, *, layouts=None, screen_size=None):
    aa = data / "StreamingAssets/aa"
    if not plain_path(data,aa):
        return []
    found = []
    budget = 96*1024**2
    expansion = 256*1024**2
    count = skipped = 0
    # Only consider bundles with a visible scene directory. Others are out of scope.
    for folder in aa.glob("StandaloneWindows*"):
        if not plain_path(data,folder) or not folder.is_dir():
            continue
        for i,p in enumerate(sorted(folder.glob("*.bundle"))):
            session.wait()
            if i>=10000 or count>=80 or len(found)>=256 or budget<=0:
                notices.append("资源较多，只对照了部分场景。")
                return found
            try:
                if not plain_path(folder,p) or not p.is_file():
                    continue
                with p.open("rb") as f:
                    size = p.stat().st_size
                    required = _scene_bytes(f,size)
                    if not required:
                        continue
                    if size>min(budget,24*1024**2) or required>expansion:
                        skipped += 1
                        continue
                    budget -= size
                    expansion -= required
                    count += 1
                    if count%10==0:
                        session.report(f"正在比对按钮贴图，已读 {count} 个场景包")
                    f.seek(0)
                    env = UnityPy.load(f.read(size))
                for item in _scene(env,p.relative_to(data.parent).as_posix(),session,np,
                                   layouts=layouts,size=screen_size):
                    found.append(item)
                    if len(found)>=256:
                        notices.append("场景按钮较多，未能全部核对。")
                        return found
            except Cancelled:
                raise
            except Exception:
                # Engine versions, stripped type trees and unsupported texture codecs vary by game.
                skipped += 1
    if skipped:
        notices.append(f"{skipped} 个场景包未能完整读取，其他画面仍需另查。")
    return found


def _bands(signal, np, cv2):
    """Suggest line bounds independently of OCR. Joining spaced handwriting matters here."""
    height,width = signal.shape
    ink = (signal>128).astype("uint8")
    seen = set()
    for scale in (.042,.024,.063):
        size = max(9,round(scale*height))
        spread = cv2.dilate(ink,np.ones((max(1,size//4),size),np.uint8))
        count,_,stats,_ = cv2.connectedComponentsWithStats(spread)
        for x,y,w,h,area in stats[1:min(count,2000)].tolist():
            if w<14 or h<8 or w*h>height*width*.18:
                continue
            ys,xs = np.where(ink[y:y+h,x:x+w])
            if not len(xs):
                continue
            box = (x+int(xs.min()),y+int(ys.min()),x+int(xs.max())+1,y+int(ys.max())+1)
            left,top,right,bottom = box
            if box not in seen and 8<=bottom-top<=height*.35 and right-left>=bottom-top:
                seen.add(box)
                yield box
                if len(seen)>=256:
                    return


def _match(index, pixels, np):
    h,w = pixels.shape[:2]
    signal = pixels.max(axis=2)
    if not .02<(signal>128).mean()<.57 or h*w>500_000:
        return
    values = signal.astype("float32")
    values -= values.mean()
    variance = (values*values).sum()
    best = second = 0.
    for button,mask in index:
        mh,mw = mask.shape
        if not .74<=(w*mh)/(h*mw)<=1.35:
            continue
        yy,xx = np.ix_(np.linspace(0,mh-1,h).round().astype(int),np.linspace(0,mw-1,w).round().astype(int))
        sample = mask[yy,xx].astype("float32")
        sample -= sample.mean()
        norm = (variance*(sample*sample).sum())**.5
        score = float((sample*values).sum()/norm) if norm else 0.
        if score>best:
            winner,second,best = button,best,score
        else:
            second = max(second,score)
    # If the same art is shared across buttons, position and text alone cannot choose the owner.
    if best<.76 or best-second<.12:
        return
    tinted = False
    if len(winner.colors)>1:
        color = np.median(pixels[signal>128],axis=0)
        delta = np.abs(np.asarray(winner.colors)-color).max(axis=1)
        tinted = bool(delta[0]>55 and delta[1:].min()<=25)
    return winner,round(best,3),tinted


def locate(session,data,image,notices,*,captions=None):
    """Do not cache across runs. A new game build can keep the same path and word list."""
    if not plain_path(data,data/"StreamingAssets/aa"):
        return []
    try:
        import cv2
        import numpy as np
        import UnityPy
    except (ImportError, OSError):
        notices.append("当前环境无法读取 Unity 贴图，保留文字结果。")
        return []
    if image.width*image.height>9_000_000:
        notices.append("截图超过 900 万像素，这次只核对文字。")
        return []
    session.report("正在查找场景中的按钮和贴图")
    layouts={} if captions is not None else None
    index = _index(session,data,notices,UnityPy,np,layouts=layouts,screen_size=image.size)
    if not index:
        return []
    rgb = np.asarray(image.convert("RGB"))
    matches = []
    for box in _bands(rgb.max(axis=2),np,cv2):
        session.wait()
        x,y,r,b = box
        result = _match(index,rgb[y:b,x:r],np)
        if result:
            matches.append(Match(box,*result))
    selected = []
    for m in sorted(matches,key=lambda m:-m.score):
        x,y,r,b = m.box
        if not any(min(r,u)>max(x,l) and min(b,v)>max(y,t) for l,t,u,v in (s.box for s in selected)):
            selected.append(m)
    selected=sorted(selected[:32],key=lambda m:(m.box[1],m.box[0]))
    if captions is not None:
        scenes={(m.button.bundle,m.button.scene) for m in selected}
        if len(scenes)==1 and len({m.button.control for m in selected})>=2:
            labels=layouts.get(next(iter(scenes)),[])
            for label in labels:
                # Ambiguous or overlapping labels cannot provide a unique association.
                x,y,r,b=label.box
                if not any(min(r,u)>max(x,l) and min(b,v)>max(y,t)
                           for l,t,u,v in (a.box for a in [*labels,*selected] if a is not label)):
                    captions.append(label)
    return selected
