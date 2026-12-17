"""Read public hotel announcements for winter 2027/28. No credentials or bookings."""
from datetime import date, datetime, time
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import shutil
import signal
from time import sleep
import subprocess
import sys
import tempfile
import unicodedata
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

FILE = Path(__file__).resolve().parents[1] / 'data' / 'opening.json'
HOTEL = 'https://jkokusai.co.jp/'
BOOK = 'https://book.jkokusai.co.jp/booking/result?code=019f83ee-4c90-7c5f-adef-c5b9401ae037'
SEASON = '2027/28'
STAYS = ('2027-12-22', '2028-01-19', '2028-02-16', '2028-03-08')
SOURCES = ('news', 'home', 'booking')
START, END = date(2026, 12, 17), date(2028, 4, 30)
TARGET = re.compile(r'2027(?:年)?(?:度?冬|[-/〜~–—](?:20)?28(?!\d)|年?(?:ウィンター|ウインター)|[年./-]12(?:月|[./-]))|2028(?:年冬|[年./-]0?[1-4](?:月|[./-]))')
ROOM = re.compile(r'宿泊|客室|泊まり|宿の予約|ご予約受付|お部屋|宿泊予約')
SALE = re.compile(r'販売|予約|発売|受付|先行|早割|早期|申込|申し込み')
LIVE = re.compile(r'(?:販売|予約|発売|受付|受け付け)(?:受付)?(?:を)?(?:中|開始(?:いた|致)?し(?:まし|てい)|スタートし(?:まし|てい)|承り中)|ご?予約(?:いただけます|可能です)|受け付けております')
CHANGE = re.compile(r'延期|変更|見合わせ|中止|休止|訂正|停止|終了|完売')
EARLY = re.compile(r'先行|早割|早期|会員限定|会員様限定')
WHEN = re.compile(r'(?<!\d)(?:(2027|2028)年)?(1[0-2]|0?[1-9])月(?:([0-3]?\d)日)?(?:\([月火水木金土日祝・]+\))?(?:(\d{1,2})(?:時|:)(?:(\d{1,2})分?)?)?')
PASS = re.compile(r'(?:リフト|シーズン|入場|前売)(?:券|パス)[^。]{0,12}(?:販売|発売|受付)')


def require(ok):
    if not ok:
        raise ValueError('Invalid public season record')


class Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in ('script','style','noscript','template','svg','nav','footer'):
            self.hidden.append(tag)
        if not self.hidden:
            if tag in ('article','h1','h2','h3','li'):
                self.parts.append('\n')
            if tag == 'img':
                self.parts.append(dict(attrs).get('alt') or '')

    def handle_endtag(self, tag):
        if self.hidden and self.hidden[-1] == tag:
            self.hidden.pop()
        if not self.hidden and tag in ('div','p','li','h2','h3','section','article','tr','br'):
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def visible(raw):
    parser = Visible()
    parser.feed(raw)
    parser.close()
    text = unicodedata.normalize('NFKC', ''.join(parser.parts))
    return re.sub(r'[ \t\r\u200b]+', '', text)


def timing(s):
    # Parse only dates adjacent to a booking or launch, never ordinary stay periods.
    for m in WHEN.finditer(s):
        before, after = s[max(0,m.start()-20):m.start()], s[m.end():m.end()+30]
        if not (re.search(r'(?:販売開始日|予約開始日|受付開始日時|発売日|販売開始日時|予約開始日時)[は:]*$',before)
                or re.match(r'(?:以降|上旬|下旬|中旬|から|より|に|〜|~|の|を|頃|予定|[:、])+[^。]{0,14}(?:販売|発売|予約|受付|開始)',after)
                or re.match(r'(?:販売|発売|予約|受付|開始)',after)):
            continue
        year, month, day, hour, minute = m.groups()
        year = int(year) if year else 2027
        stamp = date(year, int(month), int(day or 1)).isoformat()
        clock = time(int(hour), int(minute or 0)).strftime('%H:%M') if day and hour else None
        qualifier = next((v for word,v in [('以降','from'),('上旬','early'),('中旬','mid'),('下旬','late'),('頃','around')] if after.startswith(word)),None)
        return (stamp if day else stamp[:7], clock, qualifier)
    return None, None, None


def event(source, kind, early=False, when=(None,None,None), stay=None, price=None):
    return dict(source=source, kind=kind, early=early, release=when[0], jst=when[1],
                qualifier=when[2], stay=stay, yen=price)


def announcements(text, source, today):
    events = []
    # Japanese date headings separate the full notices on /news/.
    for block in re.split(r'(?=20\d\d[.]\d{2}[.]\d{2})', text):
        block = block.strip()
        for at in TARGET.finditer(block):
            start, end = at.span()
            context = block[max(0,start-75):end+220]
            if re.search(r'2026(?:年)?[-/〜~–—]$',block[max(0,start-8):start]):
                continue
            if not ROOM.search(context) or not SALE.search(context):
                continue
            phrases = [p for p in re.split(r'[。!！\n]',context) if SALE.search(p) and not PASS.search(p)]
            if not phrases:
                continue
            sales = '。'.join(phrases)
            if not ROOM.search(sales) and not any(ROOM.search(p) and TARGET.search(p) for p in context.splitlines()):
                continue
            if re.search(r'夏季|夏の|サマー|夏休み', sales) and not re.search(r'冬|ウ[ィイ]ンター',sales):
                continue
            if not re.search(r'販売|予約(?:受付|開始|可能|を開始|いただけ)|受付開始|発売|先行|早割|早期|申込|延期', sales):
                continue
            when = timing(context)
            if CHANGE.search(sales):
                kind = 'change'
            elif LIVE.search(sales) and not re.search(r'未定|未開始|まだ|開始前|準備中|販売していません|販売開始まで|開始を予定',sales):
                kind = 'open'
            elif when[0]:
                kind = 'scheduled'
            else:
                kind = 'notice'
            if kind == 'open' and when[0] and when[0] > today.isoformat():
                kind = 'scheduled'
            item = event(source,kind,bool(EARLY.search(sales)),when)
            if item not in events:
                events.append(item)
    return events


class FixedURL(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('Unapproved redirect')


def official(source):
    req = Request(HOTEL+('news/' if source=='news' else ''),
                  headers={'User-Agent':'ski-guide/1.0 (+https://ch-li.github.io/ski-guide/)',
                           'Cache-Control':'no-cache','Accept-Language':'ja'})
    with build_opener(FixedURL()).open(req,timeout=25) as res:
        require(res.status==200 and res.headers.get_content_type()=='text/html')
        require(int(res.headers.get('Age','0')) < 86400)
        raw = res.read(3000001)
        require(len(raw)<=3000000)
    text = visible(raw.decode('utf-8'))
    require('グリーンプラザ上越' in text and len(text)>160)
    if source == 'news':
        require(re.search(r'20\d\d\.\d\d\.\d\d',text))
    return text


def booking_text(stay=None):
    # Use a fresh anonymous profile. Wait for the booking widget using real time.
    # Neither checkout credentials nor runner environment variables enter Chrome.
    chrome = shutil.which('google-chrome')
    driver = shutil.which('chromedriver')
    require(chrome and driver)
    url = BOOK + '&type=room&adults=2&room_count=1&nights=1&currency=JPY&lang=ja'
    if stay:
        end = date.fromordinal(date.fromisoformat(stay).toordinal()+1)
        url += '&checkin='+stay.replace('-','%2F')+'&checkout='+end.isoformat().replace('-','%2F')
    else:
        url += '&search_type=undated'

    def call(path, body=None):
        request = Request('http://127.0.0.1:9515'+path,
                          data=None if body is None else json.dumps(body).encode(),
                          headers={'Content-Type':'application/json'})
        with build_opener(FixedURL()).open(request,timeout=25) as response:
            return json.loads(response.read(3000000))['value']

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        with subprocess.Popen([driver,'--port=9515'],cwd=tmp,
                              env={'HOME':tmp,'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'},
                              stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL,start_new_session=True) as proc:
            stage = 'startup'
            try:
                for _ in range(20):
                    sleep(0.25)
                    require(proc.poll() is None)
                    try:
                        if call('/status')['ready']:
                            break
                    except OSError:
                        continue
                stage = 'session'
                options = {'binary':chrome,'args':['--headless','--disable-gpu','--disable-extensions',
                           '--disable-background-networking','--no-first-run','--lang=ja',
                           '--user-data-dir='+tmp+'/profile'],
                           'prefs':{'intl.accept_languages':'ja,en'}}
                caps = {'browserName':'chrome','goog:chromeOptions':options,'pageLoadStrategy':'eager',
                        'timeouts':{'pageLoad':20000}}
                sid = call('/session',{'capabilities':{'alwaysMatch':caps}})['sessionId']
                path = '/session/'+sid
                stage = 'load'
                call(path+'/url',{'url':url})
                stage = 'render'
                script = """return [location.hostname, document.body?.innerText || '',
                            document.querySelectorAll('iframe').length]"""
                text = ''
                for _ in range(12):
                    sleep(1.5)
                    host, body, frames = call(path+'/execute/sync',{'script':script,'args':[]})
                    require(host=='book.jkokusai.co.jp')
                    text = re.sub(r'[ \t\r\u200b]+','',unicodedata.normalize('NFKC',body))
                    if re.search(r'プラン詳細|該当する|空室が|予約できません|予約する|件のプラン|プランを選択|販売期間外|プランが見つかりません',text):
                        break
                # Log only booleans; never emit page text, cookies or full URLs.
                print('Booking markers: hotel=%s plan=%s frames=%s content=%s blocked=%s' % (
                    bool(re.search(r'グリーンプラザ上越|GreenPlazaJoetsu',text,re.I)),
                    bool(re.search(r'プラン|チェックイン|空室|宿泊|予約可能|検索条件',text)),
                    bool(frames),len(text)>100,bool(re.search(r'captcha|accessdenied|forbidden|ロボット',text,re.I))))
                return text
            except Exception:
                print('Booking stage:',stage)
                raise
            finally:
                if proc.poll() is None:
                    os.killpg(proc.pid,signal.SIGTERM)


def booking_result(text, stay, today):
    require(re.search(r'グリーンプラザ上越|GreenPlazaJoetsu',text,re.I))
    require(re.search(r'プラン|チェックイン|空室|宿泊|予約可能|検索条件',text))
    if not stay:
        return announcements(text,'booking',today)
    d = date.fromisoformat(stay)
    stamp = rf'{d.year}[年/.-]0?{d.month}[月/.-]0?{d.day}(?!\d)'
    # Reject date-picker-only results and pages which silently reset search dates.
    require(re.search(stamp,text))
    if re.search(r'見つかりません|該当する.*ありません|空室がございません|選択できません|販売期間外|予約できません',text):
        return []
    if not re.search(r'大人2名|大人:2|2名様|2名1室|2名合計',text):
        return []
    for block in re.split(r'(?=プラン詳細|部屋の詳細)',text):
        if not re.search(r'予約する|このプランを選択|予約へ進む|予約に進む|プランを選択',block):
            continue
        rates = re.findall(r'(?:¥([1-9]\d{1,2},\d{3})|([1-9]\d{1,2},\d{3})円)',block)
        values = [int((a or b).replace(',','')) for a,b in rates]
        prices = [n for n in values if 10000<=n<=200000]
        if prices:
            return [event('booking','offer',stay=stay,price=min(prices))]
    return []


def collect(today):
    health = dict.fromkeys(SOURCES,'failed')
    found = []
    for source in ('news','home'):
        try:
            text = official(source)
            items = announcements(text,source,today)
            found.extend(items)
            health[source] = 'ok'
        except Exception:
            print(source,'unavailable')
    # Before the seasonal sales window the public plan list suffices.
    probes = [None]+[s for s in STAYS if s>today.isoformat() and today>=date(2027,5,1)]
    count = 0
    for stay in probes:
        try:
            found.extend(booking_result(booking_text(stay),stay,today))
            count += 1
        except Exception:
            print('anonymous booking search unavailable')
    if count:
        health['booking'] = 'ok' if count==len(probes) else 'partial'
    print('Source status:',health,'signals:',len(found))
    require('ok' in (health['home'],health['news']) or count)
    return dict(checked=today.isoformat(), health=health, events=found)


def valid_day(value):
    require(type(value) is str)
    day = date.fromisoformat(value)
    require(day.isoformat()==value and START<=day<=END)
    return day


def validate_event(e):
    require(type(e) is dict and e.keys()==event('news','notice').keys())
    require(e['source'] in SOURCES and e['kind'] in ('notice','scheduled','open','change','offer'))
    require(type(e['early']) is bool)
    require(e['qualifier'] in (None,'from','around','early','mid','late'))
    if e['release'] is not None:
        release = e['release']
        require(type(release) is str and len(release) in (7,10))
        valid_day(release+'-01' if len(release)==7 else release)
    if e['jst'] is not None:
        require(len(e['release'])==10 and time.fromisoformat(e['jst']).strftime('%H:%M')==e['jst'])
    if e['kind']=='offer':
        require(e['source']=='booking' and e['stay'] in STAYS and type(e['yen']) is int and 10000<=e['yen']<=200000)
    else:
        require(e['stay'] is None and e['yen'] is None)


def validate_snapshot(s,today):
    require(type(s) is dict and set(s)=={'checked','health','events'})
    require(valid_day(s['checked'])==today)
    require(type(s['health']) is dict and set(s['health'])==set(SOURCES))
    require(all(x in ('ok','partial','failed') for x in s['health'].values()))
    require(type(s['events']) is list and len(s['events'])<=24)
    for e in s['events']:
        validate_event(e)
        require(s['health'][e['source']]!='failed')


def merge(data,snapshot,today):
    validate_snapshot(snapshot,today)
    require(type(data) is dict and set(data)=={'season','checks','history'} and data['season']==SEASON)
    checks, history = data['checks'], data['history']
    require(type(checks) is dict and type(history) is list)
    for day,health in checks.items():
        require(valid_day(day)<=today)
        validate_snapshot(dict(checked=day,health=health,events=[]),valid_day(day))
    for record in history:
        require(type(record) is dict and set(record)=={'seen','signal'} and record['seen'] in checks)
        validate_event(record['signal'])
    key = snapshot['checked']
    checks[key] = snapshot['health']
    for e in snapshot['events']:
        if not any(r['signal']==e for r in history):
            history.append(dict(seen=key,signal=e))
    return data


def main():
    today = datetime.now(ZoneInfo('Asia/Taipei')).date()
    if not START<=today<=END:
        return
    if sys.argv[1]=='collect':
        result = collect(today)
        validate_snapshot(result,today)
        with open(os.environ['GITHUB_OUTPUT'],'a',encoding='utf-8') as f:
            print('snapshot='+json.dumps(result,separators=(',',':')),file=f)
    elif sys.argv[1]=='publish':
        value = os.environ['SNAPSHOT']
        require(len(value)<9000)
        data = merge(json.loads(FILE.read_bytes()),json.loads(value),today)
        FILE.write_text(json.dumps(data,indent=2,ensure_ascii=True)+'\n',encoding='utf-8')
    else:
        raise ValueError('Unknown stage')


if __name__=='__main__':
    main()
