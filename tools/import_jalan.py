"""Merge Hotel Green Plaza Joetsu twin-room quotes into the offline guide.

Usage: python3 tools/import_jalan.py path/to/private.csv
Only dates, rates, bath tax and inventory codes are embedded in index.html.
Each snapshot maps a stay date to [price, rooms, tax], "full" or "off".
"""
import csv
from datetime import date
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, urlsplit

START = '<template id="jalanData">'
END = '</template>'
HEADER = '查詢日（台灣）,入住日,晚數,成人,房間數,房型,方案,訂房狀態,剩餘房量,房價合計（日圓，含消費稅及服務費）,另收入湯稅合計（日圓）,來源,方案網址'.split(',')
CONDITIONS = ['1', '2', '1', '洋室雙床房', '標準自助餐，一泊二食，不含雪票']


def inventory(value):
    compact = re.sub(r'\s+', '', value).replace('間', '').replace('室', '')
    if compact in ('10以上', '10+', '≥10', '○', '◯'):
        return '10+'
    if re.fullmatch('4[-–〜～~至]9|▲', compact):
        return '4-9'
    if re.fullmatch('[123]', compact):
        return compact
    raise ValueError('Unknown room count')


def read_quotes(source):
    reader = csv.reader(source)
    if next(reader) != HEADER:
        raise ValueError('Unexpected header')
    records = {}
    for row in reader:
        if not row:
            continue
        if len(row) != len(HEADER):
            raise ValueError(f'Malformed row {reader.line_num}')
        if row[2:7] != CONDITIONS or row[11] != 'Jalan':
            continue
        url = urlsplit(row[12])
        params = parse_qs(url.query)
        if url.hostname != 'www.jalan.net' or any(
            params.get(k) != [v] for k, v in
            [('yadNo', '378210'), ('planCd', '04511832'), ('roomTypeCd', '0122648')]
        ):
            continue
        checked, stay = map(date.fromisoformat, row[:2])
        if not (date(2026, 12, 17) <= checked <= stay < date(2027, 4, 4)):
            raise ValueError(f'Date outside this season on row {reader.line_num}')
        if row[7] == '有房':
            amount, tax = int(row[9]), int(row[10])
            if amount <= 0 or tax < 0:
                raise ValueError('Invalid quote')
            value = [amount, inventory(row[8]), tax]
        elif row[7] in ('此方案滿房', '方案未供房') and not any(row[8:11]):
            value = 'full' if row[7] == '此方案滿房' else 'off'
        else:
            raise ValueError(f'Invalid status or price on row {reader.line_num}')
        day = records.setdefault(checked.isoformat(), {})
        if day.setdefault(stay.isoformat(), value) != value:
            raise ValueError('Conflicting quotes for the same date')
    if not records:
        raise ValueError('No matching quotes')
    return records


def merge(page, records):
    if page.count(START) != 1:
        raise ValueError('Missing or duplicate data block')
    prefix, rest = page.split(START)
    block, suffix = rest.split(END, 1)
    data = json.loads(block)
    for day, quotes in records.items():
        saved = data.setdefault(day, {})
        for stay, quote in quotes.items():
            if saved.setdefault(stay, quote) != quote:
                raise ValueError(f'Previous quote changed for {day} / {stay}')
    lines = [json.dumps(day) + ':' + json.dumps(data[day], sort_keys=True, separators=(',', ':'))
             for day in sorted(data)]
    content = '{\n' + ',\n'.join(lines) + '\n}'
    if '<' in content or '&' in content:
        raise ValueError('Unexpected markup in quote data')
    return prefix + START + content + END + suffix


if __name__ == '__main__':
    with open(sys.argv[1], encoding='utf-8-sig', newline='') as source:
        records = read_quotes(source)
    path = Path(__file__).resolve().parents[1] / 'index.html'
    original = path.read_bytes().decode()
    result = merge(original, records)
    if original != result:
        path.write_bytes(result.encode())
    print('Latest CSV snapshot:', max(records), 'nights:', len(records[max(records)]))
