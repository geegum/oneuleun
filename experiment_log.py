"""Participant-scoped experiment events shared by the CLI and public server."""
import argparse
import fcntl
import json
import os
import re
import sys
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DIRECTORY = ROOT / 'data' / 'experiment_logs'


def timestamp():
    return datetime.now().astimezone().isoformat(timespec='milliseconds')


@contextmanager
def locked():
    DIRECTORY.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (DIRECTORY / '.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def read_active():
    path = DIRECTORY / 'active.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else None


def append(state, event, **fields):
    record = {'time': timestamp(), 'participant': state['participant'], 'event': event, **fields}
    path = DIRECTORY / state['file']
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    with os.fdopen(fd, 'a', encoding='utf-8') as out:
        out.write(json.dumps(record, ensure_ascii=False) + '\n')


def record(event, *, session_file=None, session_token=None, **fields):
    """Write only during an active session; logging failures must not break the app."""
    try:
        with locked():
            state = read_active()
            if state and (session_file is None or state['file'] == session_file) and (session_token is None or state.get('token') == session_token):
                append(state, event, **fields)
                return state['file']
    except (OSError, ValueError) as exc:
        print(f'experiment log error: {exc}', file=sys.stderr, flush=True)


def current_token():
    try:
        with locked():
            state = read_active()
            return state.get('token') if state else None
    except (OSError, ValueError) as exc:
        print(f'experiment log error: {exc}', file=sys.stderr, flush=True)
        return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['start', 'end', 'status', 'view', 'note', 'wait_start', 'wait_end'])
    parser.add_argument('text', nargs='*')
    args = parser.parse_args()
    value = ' '.join(args.text).strip()
    try:
        with locked():
            state = read_active()
            if args.action == 'start':
                if not re.fullmatch(r'p\d+', value):
                    raise ValueError('참가자 ID는 p01, p02처럼 입력하세요.')
                if state:
                    raise ValueError(f"이미 {state['participant']} 기록 중입니다. 먼저 testend를 실행하세요.")
                name = f"{value}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}.jsonl"
                state = {'participant': value, 'file': name, 'started_unix': time.time(), 'views': [], 'wait_started': None, 'token': uuid.uuid4().hex}
                append(state, 'session_start')
                (DIRECTORY / 'active.json').write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
                os.chmod(DIRECTORY / 'active.json', 0o600)
                print(f'기록 시작: {value}\n파일: {DIRECTORY / name}')
                return
            if not state:
                raise ValueError('진행 중인 실험이 없습니다.')
            if args.action == 'status':
                path = DIRECTORY / state['file']
                rows = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
                ui = [row for row in rows if row['event'].startswith('ui_')]
                print(f"기록 중: {state['participant']} / 앱 동작 {len(ui)}건 / 파일: {path}")
                if ui:
                    print('최근 앱 동작: ' + json.dumps(ui[-1], ensure_ascii=False))
                else:
                    print('아직 앱 동작 로그가 없습니다. 서버 재시작과 앱 새로고침을 확인하세요.')
                return
            if args.action == 'end':
                append(state, 'session_end', elapsed_seconds=round(time.time() - state['started_unix'], 3),
                       confirmed_candidate_count=len(state['views']), confirmed_candidates=state['views'],
                       wait_in_progress=state['wait_started'] is not None)
                (DIRECTORY / 'active.json').unlink()
                observed = f"관찰자가 확인해 기록한 후보 {len(state['views'])}개" if state['views'] else '확인 후보 수 미확인 (관찰 기록 없음)'
                print(f"기록 종료: {state['participant']} / {observed}\n파일: {DIRECTORY / state['file']}")
                return
            if args.action in ('view', 'note') and not value:
                raise ValueError('기록할 내용을 입력하세요.')
            if args.action == 'view':
                if value not in state['views']:
                    state['views'].append(value)
                append(state, 'candidate_confirmed', menu=value, distinct_count=len(state['views']))
            elif args.action == 'note':
                append(state, 'observer_note', text=value)
            elif args.action == 'wait_start':
                if state['wait_started'] is not None:
                    raise ValueError('이미 대기 시간을 측정 중입니다.')
                state['wait_started'] = time.time()
                append(state, 'observer_wait_start')
            else:
                if state['wait_started'] is None:
                    raise ValueError('먼저 testwaitstart를 실행하세요.')
                append(state, 'observer_wait_end', seconds=round(time.time() - state['wait_started'], 3))
                state['wait_started'] = None
            (DIRECTORY / 'active.json').write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
            print('기록했습니다.')
    except (OSError, ValueError) as exc:
        print(f'기록 실패: {exc}', file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
