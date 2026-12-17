"""Offline tests, using synthetic public calendar cells only."""
import importlib.util
from datetime import date
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("rates", Path(__file__).with_name("rates.py"))
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
TODAY = date(2027, 4, 1)
PAGE = """
ホテルグリーンプラザ上越 【スタンダードブッフェ】1泊2食付プラン 洋室／ツイン
合計料金 消費税・サービス料込み
<table><caption>2027年4月</caption><tr><th>月</th><th>火</th><th>水</th>
<th>木</th><th>金</th><th>土</th><th>日</th></tr>
<tr><td>1<span>◯</span><b>52,600</b></td><td>2×他プランを探す</td>
<td>3 ー</td><td>4 ー</td></tr></table>
入湯税大人120円別途
"""


class Rates(unittest.TestCase):
    def test_calendar(self):
        for symbol, count in [('○','10+'), ('▲','4-9'), ('2部屋','2')]:
            q = r.parse(PAGE.replace('◯', symbol), TODAY)
            self.assertEqual(q, {'2027-04-01':[52600,count,240],
                                 '2027-04-02':'full', '2027-04-03':'off'})

    def test_bad_sources(self):
        for old, new in [('120円','200円'), ('2×',''), ('3 ー','3'), ('スタンダード','別プラン'),
                         ('2027年','2026年'), ('洋室／ツイン','別室')]:
            with self.assertRaises(ValueError):
                r.parse(PAGE.replace(old,new), TODAY)

    def test_enforced_schema(self):
        for bad in [[912345678,'1',240], [0,'1',240], [32000,'x',240], [32000,'1',241],
                    [20000,'1',240,'extra'], [12345.5,'1',240], 'a@example.invalid', {}, True]:
            with self.assertRaises(ValueError):
                r.validate('2027-03-20', {'2027-04-01':bad})
        with self.assertRaises(ValueError):
            r.unique([('x',1),('x',2)])

    def test_history(self):
        data = r.load_history()
        self.assertEqual(len(data['2026-12-17']),44)
        self.assertEqual(data['2026-12-17']['2026-12-19'],[52600,'10+',240])
        old = r.encode(data)
        self.assertFalse(r.record(data, r.as_date(max(data)), data[max(data)]))
        self.assertEqual(old,r.encode(data))


if __name__ == '__main__':
    unittest.main()
