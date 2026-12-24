"""Conservative, bounded CPU checks in original pixel coordinates."""
import math
import time
import numpy as np


def _valid_points(row, names, threshold=.45):
    return all(row["p"].get(n, (0,0,0))[2] >= threshold for n in names)


def _joint(row, name):
    return np.asarray(row["p"][name][:2], dtype=float)


def _box(points, padding):
    lo, hi = np.min(points,axis=0)-padding, np.max(points,axis=0)+padding
    return [int(v) for v in (*np.floor(lo), *np.ceil(hi))]


def _inside(rect, image):
    l,t,r,b = rect
    h,w = image.shape
    return 2 <= l < r <= w-2 and 2 <= t < b <= h-2 and (r-l)*(b-t) <= w*h*.16


def _limb(before, frame, after):
    """Require both a local skeletal discontinuity and matching image evidence."""
    h = frame["h"]
    best = None
    for side in ("left_", "right_"):
        for start,end in (("shoulder","elbow"),("elbow","wrist"),("hip","knee"),("knee","ankle")):
            names = [side+start, side+end]
            rows = [before, frame, after]
            if not all(_valid_points(row,names) for row in rows):
                continue
            a,b,c = [np.array([_joint(row,n) for n in names]) for row in rows]
            lengths = np.linalg.norm(np.array([a,b,c])[:,0]-np.array([a,b,c])[:,1],axis=1)
            normal = .5*(lengths[0]+lengths[2])
            if normal < max(9,h*.08) or abs(lengths[0]-lengths[2]) > normal*.22:
                continue
            error = abs(lengths[1]/normal-1)
            offset = np.linalg.norm(b-(a+c)/2, axis=1)
            if (error < .22 or (error < .42 and max(offset)<h*.08) or
                    max(offset)<max(9,h*.065) or max(np.linalg.norm(a-c,axis=1)) > h*.105):
                continue
            # Exclude side swaps at crossings and joints next to an occlusion.
            endpoint = int(offset.argmax())
            opposite = names[endpoint].replace(side,"right_" if side=="left_" else "left_")
            if opposite in frame["p"] and any(np.linalg.norm(_joint(row,opposite)-b[endpoint]) < h*.055
                                               for row in rows if _valid_points(row,[opposite])):
                continue
            region = [a,b,c]
            if end=="ankle":
                for row in rows:
                    region.extend(_joint(row,n) for n in (side+"toe",side+"heel") if _valid_points(row,[n]))
            rect = _box(np.vstack(region),max(8,h*.075))
            if not _inside(rect,frame["gray"]):
                continue
            l,t,r,d = rect
            x,y,z = [row["gray"][t:d,l:r].astype(np.float32) for row in rows]
            bridge = np.abs(x-z)
            anomaly = np.abs(y-(x+z)*.5)-bridge*.5
            strength = float(np.maximum(anomaly,0).mean())
            if strength < 3 or np.mean(anomaly>22)<.04 or strength < bridge.mean()*.55:
                continue
            fixes = []
            if (strength >= 6 and strength > bridge.mean()*1.1 and
                    all(_valid_points(row,names,.53) for row in rows)):
                fixes.append(dict(kind="limb-break",frame=frame["index"],box=rect,dx=0,dy=0,joints=names))
            if best is None or strength>best["value"]:
                best = dict(code="limb-break",at=frame["t"],value=strength,fixes=fixes)
    return best


def _ground_shift(first, last, foot, scale):
    """Track textured floor to either side, separately from the moving subject.

    Reject inconsistent directions, featureless surfaces and large camera moves.
    """
    h,w = first.shape
    y = round(foot[1])
    span = max(20,round(scale*.22))
    pad = max(24,round(scale*.24))
    # Look below the sole so the other, swinging foot cannot vote as ground.
    t = y+max(11,round(scale*.061))
    b = min(h-5,t+22)
    if b-t<12:
        return None
    moves = []
    origin = round(foot[0])
    for x in (origin-pad-span,origin+pad,origin-span//2,origin-pad-2*span,origin+pad+span):
        if x<13 or x+span+13>w:
            continue
        a = first[t:b:2,x:x+span:2].astype(np.float32)
        if a.std()<5:
            continue
        def cost(dx,dy):
            diff = a-last[t+dy:b+dy:2,x+dx:x+dx+span:2]
            return float(np.mean(np.abs(diff-diff.mean())))
        base = cost(0,0)
        if base<3.0:
            moves.append((0,0))
            continue
        score,dx,dy = min((cost(u,v),u,v) for u in range(-12,13) for v in range(-3,4))
        if score>max(4,base*.6) or abs(dx)>=12 or abs(dy)>=3:
            continue
        moves.append((dx,dy))
    if len(moves)<3:
        return None
    centre = np.median(moves,axis=0)
    return centre if np.sum(np.linalg.norm(moves-centre,axis=1)<=1.5)>=3 else None


def _support(rows, side, animal):
    other = "right_" if side=="left_" else "left_"
    names = [side+"ankle"] if animal else [side+"heel",side+"toe",side+"ankle"]
    if not all(_valid_points(row,names+[other+"ankle",side+"hip"]) for row in rows):
        return None
    h = float(np.median([r["h"] for r in rows]))
    points = np.array([[_joint(r,n) for n in names] for r in rows])
    other_foot = np.array([_joint(r,other+"ankle") for r in rows])
    feet = points.mean(axis=1)
    # Stance: the same foot stays low, level, and separate from the swinging foot.
    if (np.ptp(points[:,:,1],axis=0).max()>max(3,.023*h) or
        np.median(points[:,-1,1]-other_foot[:,1]) < .025*h or
        np.min(np.linalg.norm(other_foot-feet,axis=1)) < .12*h):
        return None
    delta = points[-1,:,0]-points[0,:,0]
    if np.ptp(delta)>max(3,h*.024):
        return None
    first, last = rows[0]["gray"],rows[-1]["gray"]
    ground = _ground_shift(first,last,feet[0],h)
    if ground is None:
        return None
    path = feet-feet[0]-np.linspace(0,1,len(rows))[:,None]*ground
    distance = path[-1,0]
    if (abs(distance)<max(5,h*.032) or np.ptp(path[:,1])>max(3,h*.02) or
        np.max(np.abs(path[:,0]-np.linspace(0,distance,len(rows))))>max(2.5,abs(distance)*.32)):
        return None
    # Both feet translating together or an unloaded, lifted paw are inconclusive.
    if abs(other_foot[-1,0]-other_foot[0,0]-(feet[-1,0]-feet[0,0]))<.025*h:
        return None
    # Verify that actual shoe texture follows the predicted displacement.
    x,y = np.rint(feet[0]).astype(int)
    dx,dy = np.rint(feet[-1]-feet[0]).astype(int)
    gx,gy = np.rint(ground).astype(int)
    u,v = max(10,round(h*.075)),max(7,round(h*.043))
    if not all(_inside([x+i-u,y+j-v,x+i+u,y+j+v],first) for i,j in ((0,0),(dx,dy),(gx,gy))):
        return None
    ref = first[y-v:y+v,x-u:x+u].astype(np.float32)
    def diff(i,j):
        return float(np.abs(ref-last[y+j-v:y+j+v,x+i-u:x+i+u]).mean())
    if ref.std()<8 or diff(dx,dy) >= diff(gx,gy)*.78:
        return None
    fixes = []
    if (abs(distance)<=min(15,h*.068) and diff(dx,dy)<diff(gx,gy)*.6 and
        all(_valid_points(row,names,.54) for row in rows)):
        # Fit one bounded correction across stance. Never copy single-frame
        # landmark jitter into the shoe movement.
        span = min(6,abs(distance)*.5)*np.sign(distance)
        for row,pts,offset in zip(rows,points,np.linspace(span,-span,len(rows))):
            rect = _box(pts,max(13,.085*h))
            amount = round(float(offset))
            if not _inside(rect,first):
                fixes = []
                break
            if amount:
                fixes.append(dict(kind="foot-slide",frame=row["index"],box=rect,dx=amount,dy=0,joints=names))
    return dict(code="foot-slide",at=rows[len(rows)//2]["t"],value=abs(distance),fixes=fixes)


def _main_box(boxes):
    # A distant background pedestrian must not disable the foreground track.
    def area(box):
        l,t,r,b = box[1]
        return (r-l)*(b-t)
    ranked = sorted(boxes,key=area,reverse=True)
    if not ranked or (len(ranked)>1 and area(ranked[1])>.15*area(ranked[0])):
        return None
    return ranked[0][1]


def _advance(rows,events,row,subject,skip_slide,fps):
    stamp = row["t"]
    if rows and (rows[-1]["index"]+1!=row["index"] or not .5<(stamp-rows[-1]["t"])*fps<1.5):
        rows.clear()
    rows.append(row)
    while stamp-rows[0]["t"]>.35 or len(rows)>16:
        rows.pop(0)
    if len(rows)>=3:
        found = _limb(*rows[-3:])
        if found:
            events.append(found)
    if skip_slide or len(rows)<5 or (events and stamp-events[-1]["at"]<.47):
        return
    a = len(rows)-5
    while a>0 and stamp-rows[a]["t"]<.24:
        a-=1
    if stamp-rows[a]["t"]<.225:
        return
    for side in ("left_","right_"):
        item = _support(rows[a:],side,subject!="person")
        if item:
            events.append(item)
            break


class GaitReview:
    """Reuse subject boxes. Keep only a rolling window and sample dense bursts on long takes."""
    def __init__(self, request, clip, pose_type):
        self.request = request
        self.pose_type = pose_type
        self.subject = request["subject"]
        self.fps = float(clip["rate"])
        self.pose = None
        self.rows, self.events = [], []
        self.confirmed = set()
        self.box = self.shot = None
        self.samples = self.feet = self.attempts = 0
        self.cost = 0.
        self.status = "insufficient"
        # Continuous short clips, evenly spaced half-second windows otherwise.
        self.count = round(float(clip["length"])*self.fps)
        self.window = min(20,max(10,math.ceil(.6*self.fps)))
        self.interval = max(self.window,math.ceil(self.count/(150//self.window)))
        self.disabled = set(request.get("skipSlideShots",[]))

    def observe(self, frame, index, stamp, shot, boxes, skip):
        if self.status=="unavailable" or self.attempts>=150 or self.cost>9:
            return
        start = time.perf_counter()
        try:
            if shot!=self.shot or skip:
                self.shot,self.box = shot,None
                self.rows.clear()
            if skip:
                return
            if boxes is not None:
                self.box = _main_box(boxes)
                self.box_time = stamp
            if self.box is None or stamp-self.box_time>.6 or index%self.interval>=self.window:
                self.rows.clear()
                return
            x,y,u,v = self.box
            if v-y<68 or u-x<20 or frame.width*frame.height>1920*1080:
                return
            if self.pose is None:
                self.pose = self.pose_type(self.request["detectorRoot"],self.subject)
            self.attempts += 1
            p = self.pose.estimate(frame.to_image(),self.box)
            if sum(j[2]>=.45 for j in p.values())<4:
                self.rows.clear()
                return
            self.status = "sampled"
            self.samples+=1
            row = dict(index=index,t=stamp,h=v-y,p=p,gray=frame.reformat(format="gray").to_ndarray())
            if index in self.request.get("verifyFrames",()) and _valid_points(row,self.request["verifyJoints"]):
                self.confirmed.add(index)
            if _valid_points(row,["left_ankle","right_ankle"]):
                self.feet+=1
            _advance(self.rows,self.events,row,self.subject,
                     self.request.get("skipSlide") or shot in self.disabled,self.fps)
        except Exception:
            # Missing or incompatible optional weights must not disable general review.
            self.status = "unavailable"
            self.events.clear()
            self.rows.clear()
        finally:
            self.cost += time.perf_counter()-start

    def finish(self, mark):
        self.rows.clear()
        for item in self.events:
            mark(item["code"],item["at"],item["value"])
        return dict(poseStatus=self.status,poseSamples=self.samples,footSamples=self.feet,
                    poseSeconds=round(self.cost,4))

    def fixes(self):
        # No speculative edits during occlusion, clusters, transitions, or a long export.
        if (self.request.get("occlusion") or self.count>480 or self.status!="sampled" or
                len(self.events)!=1 or self.attempts<5):
            return []
        item = self.events[0]
        if any(abs(item["at"]-c)<.35 for c in self.request.get("cuts",[])):
            return []
        return item["fixes"]
