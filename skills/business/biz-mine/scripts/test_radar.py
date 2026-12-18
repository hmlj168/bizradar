"""全部合成用例仅进入临时库，不触发搜索和付费调用。"""
import os,unittest,tempfile,datetime as dt,json
from unittest.mock import patch
from pathlib import Path
import contracts as c, bizradar as b, mine,scout,qualification as g
D=dt.date(2026,12,18)
Q='中国大陆飞鸟书院采购字幕制作服务，合同金额人民币200元'
P='中国大陆飞鸟书院采购字幕制作服务'
T='字幕制作招募服务商，申请截止2027年1月2日'
F=dict(i=0,buyer='飞鸟书院',country='中国大陆',task='字幕制作',kind='成交',quote=Q,payer=P,amount='200元',date=None,physical=False)

def row(q,i=0):
    return dict(url=f'https://media{i}.example{i}.com/item',title='字幕制作',raw=q,desc=q,role='需求' if i==0 else '渠道',ref=str(i),fp='abc')

def mock_fetch(spec):
    role,engine,query=spec;rows=[row(Q)] if role=='需求' else [row(T,1)]
    return dict(role=role,engine=engine,query=query,valid=1,errors=[]),rows

def mock_ask(self,prompt,limit):
    if self.stage==11:return {'结论':'观察','反证':'无资格','止损':'禁止分包就停止','动作':'查条款'}
    return {'items':{5:[F],7:[dict(i=0,channel='拟通过高校渠道核查',next='查授权，否则停止',supply=dict(i=1,quote=T))],8:[dict(i=0,compare='能否同规格报价？')],9:[dict(i=0,risk='可能自行交付',decision='通过')]}[self.stage]}

class Radar(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']);self.home=Path(self.t.name);self.db=mine.connect(self.home);b.setup(self.db)
        for x in (patch('bizradar.choose',return_value={}),patch('scout.fetch',side_effect=mock_fetch),patch.object(b.Flow,'ask',mock_ask)):
            x.start();self.addCleanup(x.stop)
    def tearDown(self):self.db.close();self.t.cleanup()
    def flow(self,day=D,mode='境内'):return b.Flow(self.db,day,mode)
    def value(self,s):return self.db.execute(s).fetchone()[0]
    def test_same_day(self):
        self.assertEqual(self.flow().run(),'正常');self.assertEqual(self.value('SELECT count(*) FROM radar_steps'),12)
        self.assertEqual(self.value('SELECT grade FROM projects'),'B')
        with patch('scout.fetch',side_effect=AssertionError):self.assertEqual(self.flow().run(),'正常')
    def test_resume(self):
        with patch.object(b.Flow,'validate',side_effect=TimeoutError):self.assertEqual(self.flow().run(),'中断')
        with patch('scout.fetch',side_effect=AssertionError):self.assertEqual(self.flow().run(True),'正常')
        self.assertEqual(self.value('SELECT count(*) FROM projects'),1)
    def test_tamper(self):
        with patch.object(b.Flow,'validate',side_effect=TimeoutError):self.flow().run()
        self.db.execute("UPDATE radar_steps SET body='[]' WHERE n=3");self.db.commit()
        self.assertEqual(self.flow().run(True),'失败');self.assertIn('快照校验失败',self.value('SELECT summary FROM runs'))
    def test_no_change(self):
        self.flow().run()
        with patch.object(b.Flow,'ask',side_effect=AssertionError):self.assertEqual(self.flow(D+dt.timedelta(days=1)).run(),'正常')
    def test_reject_and_dedup(self):
        self.assertEqual(self.flow(mode='跨境').run(),'部分异常')
        self.assertEqual(self.value("SELECT count(*) FROM seen WHERE mode='跨境'"),2);self.assertEqual(self.value('SELECT count(*) FROM radar_retry'),1)
    def test_no_blind_leak(self):
        prompt=c.payload(9,'境内',D,[row(Q)],[dict(F,opinion='探矿员机密')]);self.assertNotIn('探矿员机密',prompt);self.assertNotIn('拟通过高校渠道',prompt)
    def test_auto_review(self):
        self.flow().run();mine.feedback(self.db,1,'准入已核','仅此题适用',D)
        self.assertEqual(self.flow(D+dt.timedelta(days=1)).run(),'正常');self.assertEqual(self.value('SELECT grade FROM projects'),'A');self.assertIn('不评分',self.value('SELECT deep FROM projects'))
    def test_hard_checks(self):
        for bad in [dict(physical=True),dict(amount='200美元'),dict(date='2027年1月2日'),dict(country='日本'),dict(buyer='不存在'),dict(payer='未见付款国'),dict(quote=Q+'假')]:
            with self.assertRaises(ValueError):c.check(dict(F,**bad),[row(Q)],'境内',D)
    def test_blocked(self):
        for w in ['工业品','实物代发','上市咨询','虚构用户评价','需付样品运费']:
            with self.assertRaises(ValueError):c.check(F,[row(Q+w)],'境内',D)
    def test_contract(self):
        for r in [[],[{'i':0,'risk':'风险','decision':'通过','grade':'A'}],[dict(i=1,decision='通过',risk='风险')]]:
            with self.assertRaises(ValueError):c.parse(9,{'items':r},{0})
    def test_refusal(self):
        with patch('bizradar.choose',side_effect=b.Stop('未通过')):self.assertEqual(self.flow().run(),'失败')
        self.assertEqual(self.value('SELECT searches FROM radar_ledger'),0)
    def test_budget(self):
        with patch('qualification.price',return_value=2),patch('scout.model',side_effect=AssertionError):
            with self.assertRaises(b.Stop):g.ask({},'测试',1,[],1,lambda:None,5)
    def test_exam(self):
        self.assertEqual(len(set(x[0] for x in g.BANK)),100);self.assertFalse(g.score({})['passed']);self.assertFalse(g.qualified(dict(provider='never')))
    def test_stop_reaction(self):
        with self.assertRaises(ValueError):c.card(c.check(F,[row(Q)],'境内',D),{'supply':None},{},{'decision':'拒绝'},[row(Q)],D)
    def test_full_cross(self):
        other=Q.replace('中国大陆','日本');d=dict(F,country='日本',quote=other,payer=other);self.assertTrue(c.check(d,[row(other)],'跨境',D)['full'])
        with self.assertRaises(ValueError):c.check(dict(d,country='英国'),[row(other)],'跨境',D)
    def test_recovery_after_grade(self):
        with patch.object(b.Flow,'review',side_effect=TimeoutError):self.flow().run()
        self.assertEqual(self.flow().run(True),'正常');self.assertEqual(self.value('SELECT count(*) FROM events'),1)
    def test_expired_form(self):
        x=row('2026年11月6日 开标时间2026年11月27日 采购项目名称飞鸟书院字幕服务 品目 采购单位飞鸟书院 行政区域');x['url']='https://www.ccgp.gov.cn/a'
        f=c.procurement(x,0,D);self.assertTrue(c.check(f,[x],'境内',D)['expired']);self.assertIsNone(c.procurement(x,0,D+dt.timedelta(days=200)))
    def test_no_fake_answer(self):
        original={str(i):[i,m,k,a,t.split('。')[2].split('，')[0]] for i,(t,m,k,a) in enumerate(g.BANK)}
        self.assertTrue(g.score(original)['passed']);original['0'][3]='999欧元';self.assertFalse(g.checked(original)['joint']['passed'])
    def test_search_limit(self):
        with patch.dict(b.CFG,{'max_search_groups':0}):self.assertEqual(self.flow().run(),'失败')
        self.assertEqual(self.value('SELECT searches FROM radar_ledger'),0)
    def test_archive_no_vault(self):
        for m in b.MODES:self.flow(mode=m).run()
        with patch.object(b.reports,'VAULT',self.home/'未挂载'):
            with self.assertRaises(RuntimeError):b.reports.export(self.db,D,'日报',self.home,True)
        self.assertTrue(list((self.home/'reports').glob('*.md')))
if __name__=='__main__':unittest.main()
