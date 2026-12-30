"""Unpackaged windows on private desktops: two user roots share neither data nor activation."""
import argparse
import json
from pathlib import Path
import tempfile
import uuid

from installed_release import InstalledClient, con, svc, wait_for_workspace, put
from window_layout import normal_close
from run import close_desktop, sha


def exercise(exe, out):
    out.mkdir(parents=True, exist_ok=False)
    evidence = []
    assert exe.is_file() and (exe.parent / 'release-manifest.json').is_file()
    with tempfile.TemporaryDirectory(dir=out) as private:
        for order in (('debug', 'work'), ('work', 'debug')):
            clients = {}
            try:
                for name in order:
                    desk_name = 'LocalAIIsolated' + uuid.uuid4().hex[:10]
                    desk = svc.CreateDesktop(desk_name, 0, con.MAXIMUM_ALLOWED, None)
                    ctl = Path(private) / (desk_name + '-control')
                    ctl.mkdir()
                    user = Path(private) / (order[0] + '-first') / name
                    client = clients[name] = InstalledClient(exe, ctl, user, (desk_name, desk))
                    client.start()
                    wait_for_workspace(client)
                    assert (user / 'local-chat/data/settings.json').is_file()
                    client.req('set', 'MessageInput', 'draft-' + name)
                for name, client in clients.items():
                    client.ensure_running()
                    client.click('SettingsButton')
                    assert client.req('info', 'CloseSettingsButton')['enabled']
                    client.click('CloseSettingsButton')
                # Close the first window while the second is still editing.
                for name in order:
                    client = clients[name]
                    client.ensure_running()
                    normal_close(client)
                    stored = (client.user_root / 'local-chat/data/sessions.json').read_text('utf-8-sig')
                    assert 'draft-' + name in stored and all('draft-' + other not in stored for other in order if other != name), stored[:350]
                evidence.append({'order': list(order), 'bothInteractive': True, 'separateDrafts': True})
                put(out / 'receipt.json', dict(runs=evidence))
            finally:
                for item in clients.values():
                    item.stop()
                    close_desktop(item.desk)
    put(out / 'receipt.json', dict(status='PASS', sha=sha(exe), runs=evidence))
    print(json.dumps(evidence))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--exe', required=True, type=Path)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    exercise(args.exe.resolve(), args.out.resolve())
