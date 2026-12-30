"""Use the real WinUI review host and selected module set on a disposable game."""
import argparse, json, tempfile, sys
from pathlib import Path
import native_review as nr
import run

def exercise(client,out):
    holder={}
    client.start(configure=lambda root:holder.update(nr.game_fixture(root)))
    nr.wait_for_workspace(client)
    client.resize(1020,790)
    window=nr.open_native_review(client,"正文复核")
    rows=[r for r in window.rows() if "ミルノア、待って。" in r["values"]]
    assert len(rows)==2 and rows[0]["id"]!=rows[1]["id"]
    window.select(rows[1]["id"])
    nr.wait_until(client,lambda:window.info(window.editor()).get("text")=="请等一等。")
    window.set_editor("米露诺娅，请留步。")
    window.click("下一处同句")
    nr.wait_until(client,lambda:window.info(window.list_view()).get("selected")==rows[0]["id"])
    assert window.info(window.editor())["text"]=="请等一等。"
    window.click("下一处同句")
    nr.wait_until(client,lambda:window.info(window.list_view()).get("selected")==rows[1]["id"])
    assert window.info(window.editor())["text"]=="米露诺娅，请留步。"
    nr.capture_review(window,out,"different-speakers")
    before=nr.read_game_lines(holder["dest"])
    window.click("只改此处")
    assert nr.read_game_lines(holder["dest"])==before
    window.click("写回中文副本")
    target=["请等一等。","米露诺娅，请留步。"]
    nr.wait_until(client,lambda:nr.read_game_lines(holder["dest"])==target)
    assert nr.read_game_lines(holder["source"])==["ミルノア、待って。"]*2
    window.click("撤回此处")
    window.click("写回中文副本")
    nr.wait_until(client,lambda:nr.read_game_lines(holder["dest"])==["请等一等。"]*2)
    return dict(originalIntact=True,before=before,after=target,undo=nr.read_game_lines(holder["dest"]),keys=[r["id"] for r in rows])

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("--exe",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--tools",type=Path,required=True)
    a=p.parse_args()
    nr.TOOLS=a.tools.resolve(strict=True)
    a.out.mkdir(exist_ok=False,parents=True)
    with tempfile.TemporaryDirectory(dir=a.out,ignore_cleanup_errors=True) as t:
        c=run.Client(a.exe,Path(t),False,history=False)
        try:
            data=exercise(c,a.out)
            data.update(toolSha256=__import__("hashlib").sha256((nr.TOOLS/"rm_text_window.py").read_bytes()).hexdigest(),exe=run.sha(a.exe))
            run.put(a.out/"result.json",data)
            print("PASS",data)
        finally:c.stop()
