"""Local service for exercising the actual Windows video queue, timeline and interruption UI."""
from contextlib import contextmanager
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import time
import pywintypes
import win32file

import run

SERVER = r"""
import asyncio, hashlib, json, shutil, sys
from pathlib import Path
from aiohttp import web
root = Path(sys.argv[1])
out = root / 'stub/output'
n=0
cancelled=set()
def log(item):
    with (root/'events.txt').open('a',encoding='utf8') as f:
        print(item,file=f,flush=True)
async def handle(r):
    global n
    path = r.path
    if (root/'trace').exists():
        with (root/'http.txt').open('a',encoding='utf8') as f:
            print(path,file=f)
    if path.startswith('/object_info/'):
        return web.json_response({path.split('/')[-1]:{}})
    if path == '/system_stats':
        return web.json_response(dict(system=dict(ram_free=3221225472),devices=[dict(vram_free=2147483648)]))
    if path == '/queue':
        return web.json_response(dict(queue_running=[],queue_pending=[]))
    if path.startswith('/upload/'):
        payload=await r.post()
        binary=payload['image'] if 'image' in payload else payload['file']
        data=binary.file.read()
        name=hashlib.sha256(data).hexdigest()[:24]+Path(binary.filename).suffix
        (root/name).write_bytes(data)
        log('upload '+name)
        return web.json_response(dict(name=name,subfolder='',type='input'))
    if path == '/prompt':
        n+=1
        name='sent'+str(n)
        graph = (await r.json())['prompt']
        (root/(name+'.json')).write_text(json.dumps(graph))
        log('submit '+name)
        if (root/('pause-post'+str(n))).exists():
            for i in range(360):
                if (root/'done').exists() or not (root/('pause-post'+str(n))).exists():break
                await asyncio.sleep(.1)
        if (root/('empty-response'+str(n))).exists():return web.json_response({})
        if (root/('reject'+str(n))).exists():
            return web.Response(status=422,text='controlled failure')
        shutil.copyfile(root/'source.mp4',out/(name+'.mp4'))
        return web.json_response(dict(prompt_id=name))
    if path == '/ws':
        name = 'sent'+str(n)
        ws=web.WebSocketResponse()
        await ws.prepare(r)
        if (root/'drop-socket').exists():
            log('socket closed '+name)
            await ws.close()
            return ws
        for i in range(900):
            if (root/'done').exists() or not (root/('hold-'+name)).exists() or name in cancelled:break
            await asyncio.sleep(.1)
        if not ws.closed:
            await ws.send_json(dict(type='execution_interrupted' if name in cancelled else 'execution_success',data=dict(prompt_id=name)))
        await ws.close()
        return ws
    if path.startswith('/api/jobs/') and path.endswith('/cancel'):
        job=path.split('/')[-2]
        if (root/'cancel-denied').exists():
            log('cancel refused '+job)
            return web.Response(status=503)
        cancelled.add(job)
        log('cancel '+job)
        return web.json_response({})
    if path.startswith('/api/jobs/'):
        job=path.split('/')[-1]
        log('lookup '+job)
        if (root/'wait-lookup').exists():
            for i in range(300):
                if (root/'done').exists() or not (root/'wait-lookup').exists():break
                await asyncio.sleep(.1)
        if (root/'unreachable').exists():return web.Response(status=503)
        if (root/'bad-reply').exists():return web.Response(text='backend busy')
        if job=='failed': return web.json_response(dict(status='failed',error='controlled failure'))
        return web.Response(status=404)
    if path.startswith('/history/'):
        job=path.split('/')[-1]
        if (root/'unreachable').exists():return web.Response(status=503)
        if not (out/(job+'.mp4')).exists() or job in cancelled or (root/('hold-'+job)).exists():
            return web.json_response({})
        return web.json_response({job:dict(status='completed',
            outputs={'13':{'images':[dict(filename=job+'.mp4',subfolder='',type='output')]}})})
    return web.json_response({})
async def main():
    app=web.Application(client_max_size=128*1024*1024)
    app.router.add_route('*','/{all:.*}',handle)
    runner=web.AppRunner(app)
    await runner.setup()
    site=web.TCPSite(runner,'127.0.0.1',0)
    await site.start()
    (root/'port').write_text(str(runner.addresses[0][1]))
    for i in range(9000):
        if (root/'done').exists():break
        await asyncio.sleep(.1)
    await runner.cleanup()
asyncio.run(main())
"""


def events(root):
    file=root/'events.txt'
    return file.read_text(encoding='utf8').splitlines() if file.exists() else []


def read(path):
    try:
        handle=win32file.CreateFile(str(path),win32file.GENERIC_READ,win32file.FILE_SHARE_READ |
            win32file.FILE_SHARE_WRITE | win32file.FILE_SHARE_DELETE,None,win32file.OPEN_EXISTING,0,None)
        try:
            return json.loads(win32file.ReadFile(handle,win32file.GetFileSize(handle))[1])
        finally:
            handle.Close()
    except (FileNotFoundError,PermissionError,json.JSONDecodeError):
        return {}
    except pywintypes.error as e:
        if e.winerror not in (2,5,32):raise
        return {}


def paths(root):
    data=root/'local-chat/data'
    return data/'video-sessions.json',data/'video-job-runtime.json'


def configure(root,page='video', *, service_home=None):
    file=root/'runtime/video-model-profiles.json'
    doc=run.get(file)
    service_home=service_home or root
    port=int((service_home/'port').read_text())
    stub=service_home/'stub'
    doc['profiles'][0]['Service'].update(bindHost='127.0.0.1',port=port,comfyUiRoot=str(stub),
        outputDirectory=str(stub/'output'),BaseUri=f'http://127.0.0.1:{port}/')
    run.put(file,doc)
    config=root/'local-chat/data/settings.json'
    run.put(config,dict(run.get(config),startup_page=page,startup_model='none'))


@contextmanager
def fixture(args):
    runtime=args.comfy/'.venv/Scripts/python.exe'
    with tempfile.TemporaryDirectory(prefix='film-probe-',ignore_cleanup_errors=True) as tmp:
        root=Path(tmp)
        stub=root/'stub'
        env=stub/'.venv'
        (env/'Scripts').mkdir(parents=True)
        packages=env/'Lib/site-packages'
        packages.mkdir(parents=True)
        shutil.copyfile(runtime,env/'Scripts/python.exe')
        shutil.copyfile(args.comfy/'.venv/pyvenv.cfg',env/'pyvenv.cfg')
        (packages/'runtime.pth').write_text(str(args.comfy/'.venv/Lib/site-packages')+'\n',encoding='utf8')
        (stub/'output').mkdir()
        shutil.copyfile(args.video,root/'source.mp4')
        with (root/'server.log').open('w',encoding='utf8') as log:
            server=subprocess.Popen([str(runtime),'-I','-B','-c',SERVER,str(root)],
                creationflags=subprocess.CREATE_NO_WINDOW,stdout=log,stderr=subprocess.STDOUT)
            try:
                until=time.monotonic()+20
                while not (root/'port').exists():
                    assert server.poll() is None and time.monotonic()<until,'Fixture not listening'
                    time.sleep(.1)
                yield root
            finally:
                (root/'done').touch()
                try:server.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    server.terminate()
                    server.wait(timeout=10)
                    raise
                if (root/'server.log').stat().st_size:
                    print((root/'server.log').read_text(encoding='utf8')[-1600:])
