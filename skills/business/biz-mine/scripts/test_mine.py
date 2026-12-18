"""隔离测试，不写真实项目库、不接网络。"""
import unittest,tempfile,datetime as dt,os
from pathlib import Path
from unittest.mock import patch
import mine,reports,scout
D=dt.date(2026,3,1)
class Batch(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(dir=os.environ['TMPDIR']);self.home=Path(self.t.name);self.db=mine.connect(self.home)
        self.c={k:'待核' for k in mine.FIELDS};self.c.update(name='测试字幕',country='中国大陆',buyer='高校',task='字幕',fee='按分钟',physical=False,grade='A',fact='成交结果')
        self.rows=[];self.c['evidence']=[]
        for i,(kind,quote) in enumerate([('成交','本校本年度字幕制作已发布成交公告'),('渠道','本年度欢迎字幕项目服务商加入合作计划')]):
            url=f'https://test{i}.example.org/one';self.rows.append(dict(url=url,ref=scout.hid(url),raw=quote,desc=quote,role='需求',fp='abc'));self.c['evidence'].append(dict(i=i,type=kind,quote=quote))
    def tearDown(self):self.db.close();self.t.cleanup()
    def put(self):return mine.upsert(self.db,'境内',D,self.c,self.rows)
    def one(self,q):return self.db.execute(q).fetchone()[0]
    def test_duplicate(self):
        self.put();self.c['name']='改名';self.put();self.assertEqual(self.one('select count(*) from events'),1);self.assertEqual(self.one('select count(*) from evidence'),2)
        self.assertEqual(scout.hid('https://www.example.org/x?utm_source=z'),scout.hid('http://example.org/x/'))
    def test_multiple_orders(self):
        self.put();self.rows[0]['ref']='next';self.rows[0]['url']+='2';self.put();self.assertEqual(self.one('select count(*) from projects'),1);self.assertEqual(self.one('select count(*) from evidence'),3)
    def test_market(self):
        with self.assertRaises(ValueError):mine.verify(self.c,self.rows,'跨境')
        self.c['country']='日本'
        with self.assertRaises(ValueError):mine.verify(self.c,self.rows,'跨境')
        self.c['payerQuote']='日本东京大学校方提出字幕委托需求';self.rows[0]['raw']+=self.c['payerQuote'];mine.verify(self.c,self.rows,'跨境')
        with self.assertRaises(ValueError):self.put()
    def test_unknown_market(self):
        for s in ('待核（未见付款国）','待核（欧洲/意大利线索）','地区不明','中国大陆企业'):
            self.c['country']=s
            with self.assertRaises(ValueError):mine.verify(self.c,self.rows,'跨境')
    def test_no_platform(self):
        self.c.update(country='英国',risk='仅平台推广与邀请，无具体买方')
        with self.assertRaises(ValueError):mine.verify(self.c,self.rows,'跨境')
    def test_old(self):
        self.c['fact']='开标时间2026年2月20日';self.c['risk']='接近截止';self.put();s=self.one('select card from projects');self.assertIn('历史',s);self.assertNotIn('接近截止',s)
    def test_banned(self):
        for k in ['企业金融','工业','IPO','上市辅导']:
            self.c['task']=k
            with self.assertRaises(ValueError):self.put()
    def test_bad_quote(self):
        self.c['evidence'][0]['quote']='这是网页上没有出现过的虚构引文'
        with self.assertRaises(ValueError):self.put()
    def test_gates(self):
        pid=self.put();q='select grade from projects';self.assertEqual(self.one(q),'B');mine.feedback(self.db,pid,'准入已核','测试',D)
        self.rows[0]['raw']='';self.put();self.assertEqual(self.one(q),'B');self.rows[0]['raw']=self.rows[0]['desc'];self.put();self.assertEqual(self.one(q),'A')
        mine.feedback(self.db,pid,'撤销准入','测试',D);self.assertEqual(self.one(q),'B')
    def test_no_logistics(self):
        pid=self.put();mine.feedback(self.db,pid,'准入已核','测试',D);self.c['physical']=True;self.put();self.assertEqual(self.one('select grade from projects'),'B')
    def test_feedback(self):
        pid=self.put();mine.feedback(self.db,pid,'暂缓','测试',D,'2026-03-10');self.assertIsNone(self.put());mine.feedback(self.db,pid,'关注','私有备注',D);due,_=mine.pending(self.db,'境内',D);self.assertNotIn('私有备注',str(due));self.assertEqual(due[0]['id'],pid);mine.feedback(self.db,pid,'排除','测试',D);self.assertIsNone(self.put())
    def test_failure(self):
        with patch('mine.gather',return_value=('测试',[],[])) as g:
            self.assertIn('失败',mine.run(self.db,'境内',D));mine.run(self.db,'境内',D);self.assertEqual(g.call_count,1);mine.run(self.db,'境内',D,True)
            with self.assertRaises(RuntimeError):mine.run(self.db,'境内',D,True)
    def test_no_change(self):
        meta=[dict(valid=2,errors=[],engine='web',role='需求')]
        with patch('mine.gather',return_value=('测试',meta,self.rows)),patch('mine.analyze',return_value=([],'测试',2)) as a:
            for mode in scout.MODES:mine.run(self.db,mode,D)
            mine.run(self.db,'境内',D+dt.timedelta(days=1));self.assertEqual(a.call_count,2);self.assertEqual(reports.export(self.db,D,'日报',self.home,False,True),'')
    def test_partial_alarm(self):
        with patch('mine.gather',return_value=('测试',[dict(valid=2,errors=['超时'],engine='web',role='需求')],self.rows)),patch('mine.analyze',return_value=([],'测试',2)):
            for mode in scout.MODES:mine.run(self.db,mode,D)
            self.assertIn('超时',reports.export(self.db,D,'日报',self.home,False,True))
    def test_missing(self):
        with self.assertRaises(RuntimeError):reports.export(self.db,D,'日报',self.home)
    def test_period(self):
        self.assertEqual(reports.window(D,'月报'),(dt.date(2026,2,1),dt.date(2026,2,28)));self.assertEqual(reports.window(D,'周报')[0],D-dt.timedelta(days=6))
    def test_source_rotation(self):
        for m in scout.MODES:self.assertEqual(len(scout.CFG[m]),7)
    def test_retain_edits(self):
        p=self.home/'日报.md';reports.save(p,'原稿');q=reports.save(p,'另一版');self.assertNotEqual(p,q);self.assertEqual(p.read_text(),'原稿')
if __name__=='__main__':unittest.main()
