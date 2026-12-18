"""BizRadar 3：纯程序控制，阶段结果按日和市场持久化。"""
import datetime as dt,json,time,subprocess,sys,hashlib,os,fcntl,argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import mine,scout,reports,contracts as c,qualification as g
from mine import HOME,ROOT,MODES,TZ,js
from qualification import CFG,Stop
STAGES='方向 检索计划 采集快照 清洗去重 事实提取 引文核对 渠道推演 交付对比 独立反证 分级入库 渠道复利复核 归档'.split()

def now():return dt.datetime.now(TZ)
def sha(x):return hashlib.sha256(js(x).encode()).hexdigest()
def setup(db):
    db.executescript('''CREATE TABLE IF NOT EXISTS radar_steps(day TEXT,mode TEXT,n INTEGER,body TEXT,hash TEXT,stamp TEXT,PRIMARY KEY(day,mode,n));
    CREATE TABLE IF NOT EXISTS radar_retry(mode TEXT,ref TEXT,fp TEXT,due TEXT,reason TEXT,PRIMARY KEY(mode,ref));
    CREATE TABLE IF NOT EXISTS radar_ledger(day TEXT,mode TEXT,profile TEXT,calls TEXT,searches INTEGER,seconds REAL,resumes INTEGER,PRIMARY KEY(day,mode));''')

def choose(profile,stage):
    expert=profile=='深度' or (profile=='标准' and stage==11)
    config=CFG['expert' if expert else 'economic']
    if not config or not g.qualified(config):raise Stop('所选模型未配置或验收未通过/已过期')
    return config

class Flow:
    def __init__(self,db,day,market,profile='经济'):
        self.db=db;self.day=day;self.mode=market;self.profile=profile;self.key=(str(day),market)
        self.start=time.monotonic();self.stage=0;self.out={};self.calls=[];self.seconds=0;self.searches=0;self.resumes=0
        self.region='';self.meta=[];self.count=0;self.summary='';self.weak=False;self.state='运行中'
    def get(self,sql):return self.db.execute(sql,self.key).fetchone()
    def save(self):
        elapsed=round(self.seconds+time.monotonic()-self.start,3)
        self.db.execute('INSERT OR REPLACE INTO radar_ledger VALUES(?,?,?,?,?,?,?)',(*self.key,self.profile,js(self.calls),self.searches,elapsed,self.resumes))
        self.db.execute('INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?,?,?,?,?)',(*self.key,self.state,self.region,js(self.meta),self.summary,self.count,elapsed,js(self.calls)))
        self.db.commit()
    def step(self,n,fn):
        self.stage=n
        rec=self.db.execute('SELECT * FROM radar_steps WHERE day=? AND mode=? AND n=?',(*self.key,n)).fetchone()
        if rec:
            x=json.loads(rec['body'])
            if sha(x)!=rec['hash']:raise Stop('快照校验失败')
        else:
            x=fn()
            self.db.execute('INSERT INTO radar_steps VALUES(?,?,?,?,?,?)',(*self.key,n,js(x),sha(x),now().isoformat()))
            self.save()
        self.out[n]=x;return x
    def ask(self,prompt,limit):
        config=choose(self.profile,self.stage)
        if len(self.other)+len(self.calls)>=CFG['max_calls']:raise Stop('当日调用上限')
        if len(prompt)>43000:raise Stop('输入过长')
        spent=sum(x['usd'] if x['usd'] is not None else x['reserve'] for x in self.other)
        return g.ask(config,prompt,limit,self.calls,CFG['daily_usd']-spent,self.save,self.stage)
    def collect(self):
        plan=self.out[2];specs=plan['queries']
        other=self.db.execute('SELECT coalesce(sum(searches),0) FROM radar_ledger WHERE day=? AND mode!=?',self.key).fetchone()[0]
        if other+self.searches+len(specs)>CFG['max_search_groups']:raise Stop('当日检索组上限')
        self.searches+=len(specs);self.save()
        with ThreadPoolExecutor(5) as pool:res=list(pool.map(scout.fetch,specs))
        if not any(r for m,r in res if m['role']=='需求') and self.searches+other<CFG['max_search_groups']:
            self.searches+=1;self.save();res.append(scout.fetch(('扩搜','web',plan['key']+(' 外包采购' if self.mode=='境内' else ' remote contract'))))
        self.meta=[m for m,r in res]
        if not any(x['raw'] or x['desc'] for m,r in res for x in r):raise Stop('无有效搜索材料')
        return res
    def screen(self):
        _,meta,rows=scout.merge(self.region,self.out[3]);d,mode=self.key
        seen=dict(self.db.execute('SELECT ref,fp FROM seen WHERE mode=?',(mode,)))
        retry={x['ref'] for x in self.db.execute('SELECT ref FROM radar_retry WHERE mode=? AND due<=?',(mode,d))}
        blank=sum(not x['raw'] and not x['desc'] for x in rows)
        fresh=[x for x in rows if (x['raw'] or x['desc']) and (seen.get(x['ref'])!=x['fp'] or x['ref'] in retry)]
        selected=[];size=0
        if fresh or self.out[1]['due']:
            for x in sorted(rows,key=lambda x:(not x['role'].startswith('复查'),x not in fresh,not x['raw'])):
                if not (x['raw'] or x['desc']):continue
                if size+len(js(x))>30000:continue
                selected.append(x);size+=len(js(x))
        return dict(rows=selected,meta=meta,total=len(rows),titles=blank,fresh=len(fresh),omitted=sum(x not in selected for x in fresh))
    def infer(self,n):
        facts=[] if n==5 else self.out[6]['facts']
        if not self.rows or (not facts and n!=5):return []
        ids=set(range(len(self.rows))) if n==5 else {x['i'] for x in facts}
        prompt=c.payload(n,self.mode,self.day,self.rows,facts)
        for attempt in range(2):
            try:return c.parse(n,self.ask(prompt,2400 if n==5 else 1550),ids)
            except ValueError as exc:
                if attempt:raise
                prompt=prompt+'\n重新生成，错误：'+str(exc)[:28]+'。严格按键名、整数编号、枚举逐项输出，不写具体金额，禁止额外字段。'
    def validate(self):
        facts=[];reject=[]
        for item in self.out[5]:
            try:facts.append(c.check(item,self.rows,self.mode,self.day))
            except ValueError as ex:reject.append([item['i'],str(ex)[:40]])
        verified=[]
        if self.mode=='境内':
            for i,x in enumerate(self.rows):
                if len(facts)>=5:break
                if any(f['i']==i for f in facts):continue
                try:
                    extra=c.procurement(x,i,self.day)
                    if extra:
                        facts.append(c.check(extra,self.rows,self.mode,self.day));verified.append(i)
                except ValueError:continue
        return dict(facts=facts,reject=[item for item in reject if item[0] not in verified],table=verified)
    def grade(self):
        db=self.db;d,mode=self.key;accepted=set();rejected=list(self.out[6]['reject']);cards=[]
        pros,cmp,con=({x['i']:x for x in self.out[n]} for n in (7,8,9))
        for f in self.out[6]['facts']:
            i=f['i']
            try:
                card=c.card(f,pros[i],cmp[i],con[i],self.rows,self.day)
                pid=mine.upsert(db,mode,self.day,card,self.rows)
                if pid:accepted.add(pid);cards.append([pid,db.execute('SELECT grade FROM projects WHERE id=?',(pid,)).fetchone()[0]])
            except ValueError as ex:rejected.append([i,str(ex)[:40]])
        for item in self.out[1]['due']:
            if item['id'] not in accepted:db.execute('UPDATE projects SET due=? WHERE id=?',(str(self.day+dt.timedelta(days=1)),item['id']))
        failed=dict(rejected)
        for i,x in enumerate(self.rows):
            k=(mode,x['ref']);db.execute('INSERT OR REPLACE INTO seen VALUES(?,?,?,?)',(*k,x['fp'],d))
            if i in failed:db.execute('INSERT OR REPLACE INTO radar_retry VALUES(?,?,?,?,?)',(*k,x['fp'],str(self.day+dt.timedelta(days=2)),failed[i]))
            else:db.execute('DELETE FROM radar_retry WHERE mode=? AND ref=?',k)
        return dict(accepted=sorted(accepted),cards=cards,rejected=rejected)
    def review(self):
        p=self.db.execute("SELECT * FROM projects WHERE mode=? AND grade='A' AND deep='' AND preference!='排除' AND until_day<=? ORDER BY preference='关注' DESC,updated DESC LIMIT 1",(self.mode,self.key[0])).fetchone()
        if not p:return {'skip':'无待复核A级'}
        text=evaluate(self.db,p,self.ask);self.db.execute('UPDATE projects SET deep=? WHERE id=?',(text,p['id']))
        return dict(pid=p['id'],review=text)
    def run(self,resume=False):
        prev=self.get('SELECT * FROM runs WHERE day=? AND mode=?');ledger=self.get('SELECT * FROM radar_ledger WHERE day=? AND mode=?')
        if prev:
            if prev['state'] in ('正常','部分异常'):
                self.summary='复用已有批次，不重复搜索或计费';return prev['state']
            if not ledger:raise Stop('旧版异常批次，需人工复核')
            if not resume:return prev['state']
            if self.profile!=ledger['profile'] or ledger['resumes']>=2:raise Stop('恢复次数或配置不符')
            self.calls=json.loads(ledger['calls']);self.seconds=ledger['seconds'];self.searches=ledger['searches'];self.resumes=ledger['resumes']+1
        elif resume:return '缺批'
        self.other=[x for row in self.db.execute('SELECT calls FROM radar_ledger WHERE day=? AND mode!=?',self.key) for x in json.loads(row[0])]
        self.save()
        try:
            version=sha([CFG,c.PROMPTS,scout.CFG,[(ROOT/'scripts'/n).read_text() for n in ('contracts.py','bizradar.py','qualification.py')]])
            one=self.step(1,lambda:dict(region=scout.CFG[self.mode][self.day.weekday()][0],due=mine.pending(self.db,self.mode,self.day)[0],version=version))
            if one['version']!=version:raise Stop('恢复配置或规则已改变')
            self.region=one['region'];choose(self.profile,5);choose(self.profile,11)
            self.step(2,lambda:dict(zip(('region','key','queries'),scout.plan(self.mode,self.day,one['due']))))
            self.step(3,self.collect);four=self.step(4,self.screen);self.rows=four['rows'];self.count=len(self.rows);self.meta=four['meta']
            self.weak=bool(four['omitted'] or any(m['errors'] or not m.get('valid') for m in self.meta) or not any(m['role'] in ('需求','扩搜') and m.get('valid') for m in self.meta))
            self.step(5,lambda:self.infer(5));self.step(6,self.validate)
            for n in (7,8,9):self.step(n,lambda:self.infer(n))
            ten=self.step(10,self.grade);eleven=self.step(11,self.review)
            self.summary=('离线索引回放，非新采集。' if isinstance(self,Replay) else '')+'BizRadar V3：抓取去重后%d页，新增或变化及复查%d页，分析%d页，提取%d项，入库或复核%d项。'%(four['total'],four['fresh'],self.count,len(self.out[5]),len(ten['accepted']))
            if self.out[6]['table']:self.summary+=f"另按原表取证{len(self.out[6]['table'])}项。"
            if four['titles']:self.summary+=f"仅标题{four['titles']}页，不作证据。"
            if not self.count:self.summary+='来源无变化，跳过提取。'
            if four['omitted']:self.summary+='输入限额未覆盖%d页。'%four['omitted']
            if ten['rejected']:
                self.summary+='未入榜：'+'、'.join(f'{k}{v}项' for k,v in Counter(x[1] for x in ten['rejected']).items())+'。';self.weak=True
            if self.resumes:self.summary+=f'断点恢复{self.resumes}次。'
            self.summary+=eleven.get('skip','已复核A级编号'+str(eleven.get('pid','')))+'。'
            self.state='部分异常' if self.weak else '正常'
            self.step(12,lambda:dict(summary=self.summary,archive='项目库已提交，双市场齐备后由日报出口写文件'))
        except (Exception,KeyboardInterrupt) as ex:
            self.db.rollback();self.state='中断' if isinstance(ex,(KeyboardInterrupt,TimeoutError)) else '失败'
            self.summary=f'第{self.stage}步未完成：'+(str(ex)[:80] if isinstance(ex,Stop) or type(ex)==ValueError else type(ex).__name__)
        self.save();return self.state

class Replay(Flow):
    # 不再请求搜索；模型分析仍计费，只读当日试跑证据。
    def collect(self):
        import sqlite3
        src=sqlite3.connect('file:'+str(HOME/'v3-trial/projects.sqlite3')+'?mode=ro',uri=True)
        try:row=src.execute('SELECT body,hash FROM radar_steps WHERE day=? AND mode=? AND n=3',self.key).fetchone()
        finally:src.close()
        if not row or sha(json.loads(row[0]))!=row[1]:raise Stop('试跑快照缺失或损坏')
        data=json.loads(row[0])
        for meta,_ in data:
            meta['engine']='回放/'+meta['engine'];meta['credits']=None
        return data

def evaluate(db,p,ask):
    check=ROOT.parent/'biz-check'
    ev=[dict(x) for x in db.execute('SELECT kind,quote,full FROM evidence WHERE pid=? ORDER BY last DESC LIMIT 8',(p['id'],))]
    facts={'demand':True} if any(x['full'] and x['kind']=='成交' for x in ev) else {}
    gate=subprocess.run([sys.executable,str(check/'scripts/check.py'),js({'gold':facts})],capture_output=True,text=True,timeout=10,check=True)
    rules='\n'.join((check/f).read_text() for f in ['SKILL.md','references/card.md','references/gold.md'])
    if p['mode']=='跨境':rules+=(ROOT/'references/cross-border.md').read_text()
    asktext='只依据所附公开证据补证复核，不执行任何操作。仅输出JSON对象：{"结论":"观察或放弃选一","反证":"要验证的风险","止损":"停止条件","动作":"零开支查证"}。每项少于90字，不给金额、评分、网址。'
    obj=ask(rules+'\n'+asktext+'\n'+gate.stdout+js(ev),1200)
    if not isinstance(obj,dict) or set(obj)!={'结论','反证','止损','动作'} or obj['结论'] not in ('观察','放弃') or not all(isinstance(t,str) and t.strip() and len(t)<=150 for t in obj.values()):raise ValueError('复核结构错误')
    gold=json.loads(gate.stdout)['gold'];return gold['label']+'，'+gold['rights']+'。我方贡献、伙伴净佣金、客户净价值待核，不评分。'+'；'.join(k+'：'+scout.clean(v) for k,v in obj.items())

def export(db,day,kind,home,vault,quiet):
    text=reports.export(db,day,kind,home,vault,quiet)
    if text:print(text)

def main():
    os.umask(0o077);day=now().date();parser=argparse.ArgumentParser(description='BizRadar 3.0 商业情报统一入口')
    sub=parser.add_subparsers(dest='op',required=True)
    for op in ['daily','run','resume','trial','replay']:
        a=sub.add_parser(op)
        if op=='run':a.add_argument('mode',choices=MODES)
        if op=='resume':a.add_argument('mode',choices=MODES,nargs='?')
        if op in ('trial','replay'):a.add_argument('--resume',action='store_true')
        a.add_argument('--profile',choices=['经济','标准','深度'],default='经济')
    a=sub.add_parser('certify');a.add_argument('--expert',action='store_true');a.add_argument('--renew',action='store_true')
    a=sub.add_parser('evaluate');a.add_argument('id',type=int);a.add_argument('--profile',choices=['经济','标准','深度'],default='经济')
    a=sub.add_parser('search');a.add_argument('text');sub.add_parser('trace');sub.add_parser('status')
    a=sub.add_parser('report');a.add_argument('kind',choices=['日报','周报','月报']);a.add_argument('--vault',action='store_true');a.add_argument('--quiet',action='store_true')
    for op in ('feedback','show'):
        if sys.argv[1:2]==[op]:return mine.main()
        sub.add_parser(op)
    a=parser.parse_args();op=a.op;trial=op in ('trial','replay');home=HOME/('v3-'+op) if trial else HOME
    home.mkdir(exist_ok=True,parents=True,mode=0o700)
    with (HOME/'batch.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise Stop('已有批次运行')
        if op=='certify':
            cfg=CFG['expert' if a.expert else 'economic']
            if not cfg:raise Stop('未指定该模型')
            return 0 if g.certify(cfg,a.renew) else 1
        db=mine.connect(home);setup(db)
        if op=='status':
            print(js({'版本':'3.0.0','模型':CFG['economic']['default'],'受限流程准入':bool(g.qualified(CFG['economic'])),'模型可独立决策':False,'完整性':db.execute('PRAGMA integrity_check').fetchone()[0],'批次':[dict(r) for r in db.execute('SELECT day,mode,state,summary FROM runs ORDER BY day DESC LIMIT 8')],'项目数':db.execute('SELECT count(*) FROM projects').fetchone()[0]}));return
        if op=='trace':
            for r in db.execute('SELECT day,mode,n,stamp,hash FROM radar_steps ORDER BY day DESC,mode,n LIMIT 48'):print(*r,STAGES[r['n']-1]);
            return
        if op=='search':
            print(js([dict(r) for r in db.execute('SELECT id,mode,grade,updated,card FROM projects WHERE instr(card,?)>0 ORDER BY updated DESC LIMIT 30',(a.text,))]));return
        if op=='evaluate':
            p=db.execute("SELECT * FROM projects WHERE id=? AND preference!='排除' AND grade!='C' AND until_day<=?",(a.id,str(day))).fetchone()
            if not p:raise Stop('项目不在当前可评范围')
            dest=home/'reviews'/f'{day}-{a.id}-{a.profile}.json';dest.parent.mkdir(exist_ok=True)
            if dest.exists():print(dest.read_text());return
            meter=home/'reviews'/f'{day}-费用.json';calls=json.loads(meter.read_text()) if meter.exists() else []
            if len(calls)>=4:raise Stop('手动复核已达当日上限')
            def save():
                tmp=meter.with_suffix('.part');tmp.write_text(js(calls));tmp.replace(meter)
            review=evaluate(db,p,lambda prompt,limit:g.ask(choose(a.profile,11),prompt,limit,calls,CFG['exam_usd'],save,11))
            dest.write_text(js(dict(编号=a.id,复核=review)));print(review);return
        if op=='report':return export(db,day,a.kind,home,a.vault,a.quiet)
        modes=[a.mode] if getattr(a,'mode',None) else MODES;states=[]
        for m in modes:
            if day!=now().date():raise Stop('日期已变，拒绝混批')
            flow=Replay(db,day,m,a.profile) if op=='replay' else Flow(db,day,m,a.profile)
            state=flow.run(op=='resume' or getattr(a,'resume',False));states.append(state)
            if op!='daily' or state not in ('正常','部分异常'):print(m,state,flow.summary)
        if len(modes)==2 and '缺批' not in states:
            if day!=now().date():raise Stop('日期已变，暂停出报')
            export(db,day,'日报',home,not trial,op=='daily')
            if op=='daily' and day.weekday()==6:export(db,day,'周报',home,True,False)
            if op=='daily' and day.day==1:export(db,day,'月报',home,True,False)
        return int(any(s not in ('正常','部分异常') for s in states))

if __name__=='__main__':
    try:sys.exit(main())
    except (Stop,ValueError,RuntimeError) as ex:sys.exit(str(ex))

