"""No network, credentials, or external fixtures."""
import importlib.util
import json
from pathlib import Path
from unittest import TestCase, main, mock
from datetime import date

spec=importlib.util.spec_from_file_location('line',Path(__file__).with_name('line_notify.py'))
line=importlib.util.module_from_spec(spec)
spec.loader.exec_module(line)
o=line.opening
DAY=date(2027,8,1)


class Notices(TestCase):
    def setUp(self):
        self.data=dict(season=o.SEASON,checks={},history=[])

    def render(self,*events):
        snapshot=dict(checked=DAY.isoformat(),health=dict.fromkeys(o.SOURCES,'ok'),events=list(events))
        return line.prepare(self.data,snapshot,DAY)

    def test_only_new(self):
        self.assertEqual(self.render(),'')
        a=o.event('home','scheduled',True,('2027-09-01','00:30',None))
        text=self.render(a,{**a,'source':'news'})
        self.assertEqual(text.count('開賣預告'),1)
        self.assertIn('2027/08/31 23:30',text)
        self.assertEqual(self.render(a),'')
        self.assertIn('開放訂房',self.render(o.event('news','open')))
        self.assertIn('異動',self.render(o.event('news','change')))

    def test_no_price_alerts(self):
        e=o.event('booking','offer',stay=o.STAYS[0],price=45000)
        self.assertIn('45,000',self.render(e))
        self.assertEqual(self.render({**e,'yen':41200,'stay':o.STAYS[1]}),'')

    def test_reject_unknown_fields(self):
        with self.assertRaises(ValueError):
            self.render({**o.event('home','open'),'extra':'arbitrary'})

    def test_delivery_scope(self):
        with mock.patch.dict(line.os.environ,{'GITHUB_EVENT_NAME':'push'}), \
             mock.patch.object(line.sys,'argv',['line','send']),mock.patch.object(line,'send') as send:
            with self.assertRaises(ValueError):
                line.main()
            send.assert_not_called()

    def test_group_only_and_retry(self):
        client=mock.Mock()
        client.return_value.getresponse.side_effect=[mock.Mock(status=503),mock.Mock(status=409)]
        group='C'+'0'*32
        with self.assertRaises(ValueError):
            line.send('x'*40,'U'+'0'*32,'test','111',client,mock.Mock())
        client.assert_not_called()
        line.send('x'*40,group,'test','111',client,mock.Mock())
        a,b=client.return_value.request.call_args_list
        self.assertEqual(a.args[0:2],('POST','/v2/bot/message/push'))
        self.assertEqual(json.loads(a.args[2])['to'],group)
        self.assertEqual(a.args[3]['X-Line-Retry-Key'],b.args[3]['X-Line-Retry-Key'])

    def test_non_retryable(self):
        client=mock.Mock()
        client.return_value.getresponse.return_value.status=401
        with self.assertRaises(RuntimeError):
            line.send('x'*40,'C'+'0'*32,'test','111',client,mock.Mock())
        self.assertEqual(client.call_count,1)


if __name__=='__main__':
    main()
