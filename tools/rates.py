"""Build the guide's public rate history. Python 3.11+, standard library only."""
import calendar
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import sys
import unicodedata
from urllib.request import build_opener, HTTPRedirectHandler, Request
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / 'data' / 'jalan.json'
URL = 'https://www.jalan.net/uw/uwp3200/uww3201init.do?adultNum=2&ccnt=pc-plan-sort-378210-04511832-25-0122648-7-detail-button&dateUndecided=1&distCd=01&groupBookingFlg=&planCd=04511832&planListNumPlan=36_24_6&roomCount=1&roomCrack=200000&roomTypeCd=0122648&screenId=UWW3101&smlCd=171305&stayCount=1&stayDay=&stayMonth=&stayYear=&yadNo=378210'
FIRST = date(2026, 12, 17)
OPEN = date(2026, 12, 19)
END = date(2027, 4, 4)  # checkout
ROOMS = ('1', '2', '3', '4-9', '10+')
TAX = 240


def require(test, reason):
    if not test:
        raise ValueError(reason)


def as_date(value):
    day = date.fromisoformat(value)
    require(day.isoformat() == value, 'Invalid date format')
    return day


def validate(key, quotes):
    checked = as_date(key)
    require(FIRST <= checked < END and type(quotes) is dict and 1 <= len(quotes) <= 62,
            'Invalid observation')
    for stay, item in quotes.items():
        require(max(OPEN, checked) <= as_date(stay) < END, 'Stay outside season')
        if item in ('full', 'off'):
            continue
        require(type(item) is list and len(item) == 3, 'Unknown quote')
        amount, rooms, tax = item
        require(type(amount) is int and 10000 <= amount <= 200000, 'Price outside range')
        require(rooms in ROOMS and type(tax) is int and tax == TAX, 'Invalid rooms or tax')


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'Duplicate key')
    return obj


def load_history():
    data = json.loads(FILE.read_bytes(), object_pairs_hook=unique)
    require(type(data) is dict and FIRST.isoformat() in data, 'Missing history')
    for key, quotes in data.items():
        validate(key, quotes)
    return data


def encode(data):
    return '{\n' + ',\n'.join(
        json.dumps(k) + ':' + json.dumps(data[k], sort_keys=True, separators=(',', ':'))
        for k in sorted(data)) + '\n}\n'


class CalendarHTML(HTMLParser):
    """Use cell boundaries, including nested day/price spans. Ignore scripts and styles."""
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ('script', 'style', 'noscript'):
            self.skip = True
        if self.skip:
            return
        if tag in ('td', 'th', 'tr', 'table', 'caption', 'h2', 'h3', 'h4'):
            self.parts.append('|')
        if tag == 'img':
            self.parts.append(dict(attrs).get('alt') or '')

    def handle_endtag(self, tag):
        if tag in ('script', 'style', 'noscript'):
            self.skip = False
        if tag in ('td', 'th', 'table'):
            self.parts.append('|')

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def parse(html, today):
    parser = CalendarHTML()
    parser.feed(html)
    parser.close()
    page = re.sub(r'\s+', '', unicodedata.normalize('NFKC', ''.join(parser.parts)))
    for marker in ('ホテルグリーンプラザ上越', 'スタンダードブッフェ', '1泊2食付プラン',
                   '洋室/ツイン', '合計料金', '消費税・サービス料込み', '入湯税大人120円'):
        require(marker in page, 'Unexpected hotel, package or tax')
    page = page.split('合計料金', 1)[1].split('予約受付は宿泊', 1)[0]
    months = list(re.finditer(r'(20\d\d)年(\d{1,2})月', page))
    observed = {}
    for i, match in enumerate(months):
        year, month = map(int, match.groups())
        block = page[match.end():months[i+1].start() if i+1 < len(months) else len(page)]
        if '月火水木金土日' not in block.replace('|', ''):
            continue
        for cell in block.split('|'):
            m = re.fullmatch(r'([0-9]{1,2})日?(?:([○◯〇▲]|[123]部屋)([0-9]{1,3},[0-9]{3}|[0-9]{5,6})円?|(×(?:他プランを探す)?|ー|−|―|－|-))', cell)
            if not m:
                continue
            day, label, amount, status = m.groups()
            stay = date(year, month, int(day))
            if not max(OPEN, today) <= stay < END:
                continue
            if status:
                quote = 'full' if status.startswith('×') else 'off'
            else:
                count = '10+' if label in '○◯〇' else '4-9' if label == '▲' else label[0]
                quote = [int(amount.replace(',', '')), count, TAX]
            require(stay.isoformat() not in observed, 'Duplicate calendar date')
            observed[stay.isoformat()] = quote
    validate(today.isoformat(), observed)
    # A missing/blocked calendar is not equivalent to sold-out nights.
    second_month = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
    limit = min(END, second_month + timedelta(days=calendar.monthrange(second_month.year, second_month.month)[1]))
    first = max(today + timedelta(days=1), OPEN)
    for offset in range((limit-first).days):
        require((first + timedelta(days=offset)).isoformat() in observed, 'Incomplete calendar')
    return observed


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise ValueError('Unexpected redirect')


def download():
    request = Request(URL, headers={'User-Agent': 'ski-guide/1.0 (+https://ch-li.github.io/ski-guide/)',
                                    'Accept-Language': 'ja', 'Cache-Control': 'no-cache'})
    with build_opener(NoRedirect()).open(request, timeout=35) as response:
        require(response.status == 200 and response.headers.get_content_type() == 'text/html', 'Unexpected reply')
        require(int(response.headers.get('Age', '0')) < 86400, 'Stale response')
        raw = response.read(3000001)
    require(len(raw) <= 3000000, 'Page too large')
    for codec in ('utf-8', 'cp932', 'euc_jp'):
        text = raw.decode(codec, errors='replace')
        if 'ホテルグリーンプラザ上越' in text:
            return text
    raise ValueError('Unrecognized page')


def record(data, today, quotes):
    key = today.isoformat()
    validate(key, quotes)
    require(key >= max(data), 'Out of order date')
    if key in data:
        return False
    data[key] = quotes
    return True


def main(operation):
    today = datetime.now(ZoneInfo('Asia/Taipei')).date()
    data = load_history()
    if operation == 'check':
        return
    if not FIRST <= today < END:
        return
    if operation == 'collect':
        quotes = parse(download(), today)
        # Only canonical numbers, date strings and fixed codes can reach the next job.
        payload = json.dumps({today.isoformat(): quotes}, separators=(',', ':'))
        with open(os.environ['GITHUB_OUTPUT'], 'a', encoding='utf-8') as out:
            print('snapshot=' + payload, file=out)
        print('Validated nights:', len(quotes))
    elif operation == 'merge':
        payload = os.environ['SNAPSHOT']
        require(len(payload) <= 5000, 'Oversized snapshot')
        incoming = json.loads(payload, object_pairs_hook=unique)
        require(type(incoming) is dict and list(incoming) == [today.isoformat()], 'Unexpected date')
        if record(data, today, incoming[today.isoformat()]):
            FILE.write_text(encode(data), encoding='utf-8')
            require(load_history() == data, 'Verification failed')
    else:
        raise ValueError('Unsupported operation')


if __name__ == '__main__':
    main(sys.argv[1])
