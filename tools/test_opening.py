"""Public-language examples and fail-closed publication tests."""
import importlib.util
from pathlib import Path
from datetime import date
import unittest
import json

spec = importlib.util.spec_from_file_location('opening',Path(__file__).with_name('opening.py'))
o = importlib.util.module_from_spec(spec)
spec.loader.exec_module(o)
DAY = date(2027,8,16)


def detect(html):
    return o.announcements(o.visible(html),'news',DAY)


class Signals(unittest.TestCase):
    def test_ignore(self):
        for value in ('2026-2027冬期宿泊プラン販売開始','2027年1月の宿泊予約開始',
                      '2027/28スキー場オープン日','2027-28早割リフト券販売中',
                      '2027年度夏季宿泊予約開始','2027-2028シーズンのご案内。冬の宿泊プランが登場！早割リフト券も販売中！',
                      '<script>2027/28冬期宿泊プラン販売開始</script>'):
            self.assertEqual(detect(value),[],value)

    def test_timing(self):
        item = detect('<h2>2027-2028冬期宿泊プラン販売開始時期について</h2>'
                      '<p>2027年9月以降の販売開始を予定しております。</p>')[0]
        self.assertEqual((item['release'],item['qualifier'],item['kind']),('2027-09','from','scheduled'))
        item = detect('２０２７／２８ 冬季宿泊プラン ９月３日（金）１０：３０より会員先行予約開始')[0]
        self.assertEqual((item['release'],item['jst'],item['early']),('2027-09-03','10:30',True))

    def test_changes(self):
        self.assertEqual(detect('2027年度冬期宿泊プランの販売を開始いたしました')[0]['kind'],'open')
        self.assertEqual(detect('2027年12月の宿泊プラン予約開始を延期')[0]['kind'],'change')
        self.assertEqual(detect('2027/28宿泊プラン予約開始日未定')[0]['kind'],'notice')
        self.assertEqual(detect('2027/28スキー場情報\n2026.09.01\n夏の宿泊販売中'),[])

    def test_date_alone_never_sufficient(self):
        text='ホテルグリーンプラザ上越チェックイン2028/01/19大人2名'
        self.assertFalse(o.booking_result(text,'2028-01-19',DAY))
        self.assertEqual(o.booking_result(text+'空室なし','2028-01-19',DAY),[])
        self.assertEqual(o.booking_result(text+'合計47,600円予約する','2028-01-19',DAY)[0]['kind'],'offer')
        with self.assertRaises(ValueError):
            o.booking_result(text,'2027-12-22',DAY)

    def test_only_typed_facts(self):
        signal = detect('2027/28の宿泊予約受付中。自由記述のテスト。')[0]
        s = dict(checked=DAY.isoformat(),health=dict.fromkeys(o.SOURCES,'ok'),events=[signal])
        data = dict(season=o.SEASON,checks={},history=[])
        for _ in range(2):
            o.merge(data,s,DAY)
        self.assertEqual(len(data['history']),1)
        self.assertNotIn('自由記述',json.dumps(data,ensure_ascii=False))
        for update in ({'extra':'test'}, {'source':'unknown'}, {'release':'12345'}, {'jst':'99:99'},
                       {'yen':999999999},{'kind':'offer','stay':o.STAYS[0],'yen':30000}):
            with self.assertRaises((TypeError,ValueError)):
                o.validate_event({**signal,**update})


if __name__=='__main__':
    unittest.main()
