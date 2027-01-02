"""Check synthetic media API interruption evidence, without starting the app.

Use only private test histories and a sanitized request journal. The journal is a
JSON array of {"method": "POST"|"GET", "taskId": "..."}; it must be collected
at the fake service, not inferred from client state. No URL or key is printed.
"""
import argparse
import json
from pathlib import Path


def check(image_doc, batch_id, video_doc, video_id, journal):
    rows = [r for r in image_doc['sessions'] if r.get('batchId') == batch_id]
    by_index = {r['batchIndex']: r for r in rows}
    assert len(rows) == len(by_index) == 3 and set(by_index) == {1, 2, 3}, 'expected three original batch records'
    assert all(by_index[i]['state'] == 'Completed' and by_index[i].get('result') for i in (1, 2)), 'first two must be completed'
    third = by_index[3]
    assert third['state'] in ('Failed', 'Cancelled', 'Interrupted') and third.get('apiSubmissionStartedAt'), 'third must be unknown after send'
    assert third['batchSize'] == 4, 'expected four images'
    continuation = next((r for r in image_doc['sessions'] if r['id'] == third.get('unsentContinuationId')), None)
    assert continuation and continuation['state'] == 'Draft' and continuation['draftCount'] == 1, 'only fourth may be prepared'
    session = next(r for r in video_doc['sessions'] if r['id'] == video_id)
    pending = session['apiPending']
    task = pending['taskId']
    assert task and pending.get('submittedAt') and pending.get('lastCheckedAt'), 'missing durable task observations'
    posts = [r for r in journal if r.get('method') == 'POST']
    gets = [r for r in journal if r.get('method') == 'GET']
    assert len(posts) == 1 and gets and all(r.get('taskId') == task for r in gets), 'expected one submission and lookups of the same task'
    return 'PASS: two completed records, third unknown, one unsent draft; one video submit and same-task lookups'


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--images', required=True, type=Path)
    p.add_argument('--batch-id', required=True)
    p.add_argument('--videos', required=True, type=Path)
    p.add_argument('--video-id', required=True)
    p.add_argument('--journal', required=True, type=Path)
    a = p.parse_args()
    load = lambda path: json.loads(path.read_text(encoding='utf-8-sig'))
    print(check(load(a.images), a.batch_id, load(a.videos), a.video_id, load(a.journal)))


if __name__ == '__main__':
    main()
