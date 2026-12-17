"""One LINE group, one public winter season. No bot secrets in the collector."""
from datetime import datetime, timedelta
import hashlib
import http.client
import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import time
import uuid
from zoneinfo import ZoneInfo

spec = importlib.util.spec_from_file_location('opening', Path(__file__).with_name('opening.py'))
opening = importlib.util.module_from_spec(spec)
spec.loader.exec_module(opening)

TITLES = {
    'notice': '冬季住宿有新公告，開放時間待確認',
    'scheduled': '冬季住宿開賣預告',
    'open': '官網出現開放訂房公告',
    'change': '訂房資訊有異動，請查看最新公告',
    'offer': '官網出現可訂報價，請核對房型與日期',
}
SUFFIXES = {None:'', 'early':'上旬', 'mid':'中旬', 'late':'下旬',
            'around':'左右', 'from':'起或之後'}
GROUP = re.compile('C[0-9a-f]{32}')


def key(e):
    # The same event may appear on both the homepage and news page.
    # Ignore price changes and later examples for the same winter opening.
    if e['kind'] == 'offer':
        return ('offer',)
    return (e['kind'], e['early'], e['release'], e['jst'], e['qualifier'])


def describe(e):
    opening.validate_event(e)
    result = TITLES[e['kind']]
    if e['early']:
        result += '（會員或早鳥）'
    if e['jst']:
        jp = datetime.fromisoformat(e['release']+'T'+e['jst'])
        tw = jp - timedelta(hours=1)
        result += f'\n日本 {jp:%Y/%m/%d %H:%M}，台灣 {tw:%Y/%m/%d %H:%M}'
    elif e['release']:
        result += '\n日本 '+e['release'].replace('-','/')
    if e['release']:
        result += SUFFIXES[e['qualifier']]
    if e['stay']:
        result += '\n入住範例 '+e['stay'].replace('-','/')+f" · ¥{e['yen']:,}"
    return result


def prepare(history, snapshot, today):
    # Use the exact pre-publication checkout for this workflow run.
    prior = {key(row['signal']) for row in history['history']}
    opening.merge(history, snapshot, today)
    lines = []
    for event in snapshot['events']:
        if key(event) not in prior:
            prior.add(key(event))
            lines.append(describe(event))
    if not lines:
        return ''
    text = ('⛷ 上越綠色廣場飯店｜2027/28 雪季\n\n'+'\n\n'.join(lines)+
            '\n\n實際開賣範圍與房況以飯店為準。\n公告 https://jkokusai.co.jp/news/\n訂房 https://jkokusai.co.jp/')
    if len(text.encode('utf-16-le')) > 9800:
        raise ValueError('Message too long')
    return text


def send(token, group, text, run_id, connect=http.client.HTTPSConnection, sleep=time.sleep):
    if not GROUP.fullmatch(group) or not re.fullmatch(r'[!-~]{20,2048}',token):
        raise ValueError('Invalid configuration')
    if not text or not re.fullmatch(r'[0-9]+',run_id):
        raise ValueError('Invalid message')
    # Retries of the same request use a stable key within LINE's retry window.
    retry = str(uuid.uuid5(uuid.NAMESPACE_URL, 'ski-guide/line/'+run_id+'/'+
                          hashlib.sha256(text.encode()).hexdigest()))
    payload = json.dumps({'to':group,'messages':[{'type':'text','text':text}]}).encode()
    headers = {'Authorization':'Bearer '+token, 'Content-Type':'application/json',
               'X-Line-Retry-Key':retry}
    for pause in (0, 2, 8):
        if pause:
            sleep(pause)
        conn = connect('api.line.me', timeout=15)
        try:
            conn.request('POST','/v2/bot/message/push',payload,headers)
            response = conn.getresponse()
            if response.status == 200 or (response.status == 409 and
                                          response.getheader('x-line-accepted-request-id')):
                return
            if response.status < 500:
                break
        except (OSError, http.client.HTTPException):
            pass
        finally:
            conn.close()
    raise RuntimeError('Delivery not confirmed')


def main():
    today = datetime.now(ZoneInfo('Asia/Taipei')).date()
    if sys.argv[1] == 'prepare':
        snapshot = json.loads(os.environ['SNAPSHOT'])
        checked = opening.valid_day(snapshot['checked'])
        if checked != today:
            print('No replay of past notifications.')
            return
        message = prepare(json.loads(opening.FILE.read_bytes()), snapshot, today)
        if message:
            with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as f:
                print('day='+checked.isoformat(),file=f)
                print('text='+json.dumps(message, ensure_ascii=True),file=f)
        return
    if (sys.argv[1] != 'send' or os.environ.get('GITHUB_EVENT_NAME') != 'schedule'
            or os.environ.get('GITHUB_REF') != 'refs/heads/main'
            or os.environ.get('GITHUB_REPOSITORY') != 'CH-Li/ski-guide'
            or os.environ.get('LINE_NOTIFY_ENABLED') != 'true'
            or os.environ.get('CHECK_DATE') != today.isoformat()):
        raise ValueError('Delivery disabled')
    send(os.environ['LINE_CHANNEL_ACCESS_TOKEN'],os.environ['LINE_GROUP_ID'],
         json.loads(os.environ['NOTICE_JSON']),os.environ['GITHUB_RUN_ID'])


if __name__=='__main__':
    try:
        main()
    except Exception:
        # Never include exception text, HTTP response bodies, IDs or credentials.
        sys.exit('LINE notification step failed. Check configuration or delivery status privately.')
