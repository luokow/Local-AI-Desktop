"""Time-resolved controls for bone and support-foot checks. Run with the video Python."""
from pathlib import Path
import runpy
import numpy as np

g = runpy.run_path(str(Path(__file__).parents[2]/"src/QwenLocalChat.Core/VideoGait.py"))


def track(drift=0, pan=0, low=False, swing=False, break_at=None, occlude=False):
    floor = np.random.default_rng(715).integers(75, 145, (240, 384), dtype=np.uint8)
    rows = []
    for i in range(15):
        # A support foot and a moving, raised foot. Only the ground and
        # the planted foot share the camera translation.
        cam = i*pan
        foot = 120+cam+round(drift*max(0,min(i-3,7))/7)
        y = 201-(i*2 if swing else 0)
        c = .2 if low else .91
        body = 105+cam+2*i
        wrist = body+(38 if i==break_at else 0)
        p = {"left_ankle":(foot,y,c),"left_toe":(foot+14,y+6,c),"left_heel":(foot-5,y+6,c),
             "right_ankle":(body+38,181,c),"right_heel":(body+36,187,c),"right_toe":(body+52,186,c),
             "left_hip":(body,116,c),"left_knee":(body+5,157,c),
             "left_shoulder":(body,55,c),"left_elbow":(body,83,c),"left_wrist":(wrist,112,c)}
        a = np.roll(floor,cam,axis=1)
        a[y-6:y+9,foot-8:foot+16] = 208
        a[104:118,wrist-7:wrist+8] = 30
        rows.append(dict(index=i,t=i/24,p={} if occlude and i%3==1 else p,
                         h=187,gray=a))
    return rows


def check(rows, skip=False):
    history, events = [],[]
    for row in rows:
        g["_advance"](history,events,row,"person",skip,24)
    return events


def test():
    subject = (.8,(30,90,95,308))
    distant = (.47,(375,120,390,160))
    assert g["_main_box"]([distant,subject])==subject[1]
    assert g["_main_box"]([subject,(.8,(140,90,210,310))]) is None
    assert g["_main_box"]([]) is None
    for kwargs in ({},{"drift":1},{"pan":2},{"drift":9,"low":True},
                   {"drift":9,"swing":True},{"drift":9,"occlude":True}):
        assert not check(track(**kwargs)), kwargs
    assert not check(track(drift=9), True)
    slide = check(track(drift=9))
    assert slide and slide[0]["code"]=="foot-slide" and len(slide[0]["fixes"])>=3, slide
    assert all(abs(f["dx"])<=6 for f in slide[0]["fixes"])
    assert check(track(drift=9,pan=1))[0]["code"]=="foot-slide"
    broken = check(track(break_at=6))
    assert [e["code"] for e in broken]==["limb-break"] and broken[0]["fixes"][0]["frame"]==6
    # An estimator glitch alone must never produce a repair.
    rows=track(break_at=6)
    rows[6]["gray"]=track()[6]["gray"]
    assert not any(e["fixes"] for e in check(rows))
    rows=track(break_at=6)
    rows[7]["index"]+=2
    assert not check(rows)
    print("PASS anatomy, planted drift, moving ground, swing, confidence, occlusion and pose-only glitch")


if __name__=="__main__":
    test()
