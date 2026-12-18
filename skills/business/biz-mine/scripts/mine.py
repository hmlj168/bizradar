"""商业探矿者：日批次、事实档案、人工反馈与复查，使用北京时间。"""
import argparse,fcntl,sqlite3,datetime as dt,os,sys,json,time,signal,subprocess,re
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
from scout import ROOT,MODES,BAN,clean,norm,digest,hid,gather,analyze,model
HOME=Path(os.getenv('HERMES_HOME') or Path.home()/'.hermes')/'biz-mine'
TZ=ZoneInfo('Asia/Shanghai')
FIELDS='name country buyer task fee fact channel compare money risk next'.split()

def js(v):return json.dumps(v,ensure_ascii=False)
def connect(path):
    path.mkdir(parents=True,exist_ok=True,mode=0o700)
    db=sqlite3.connect(path/'projects.sqlite3',timeout=15);db.row_factory=sqlite3.Row
    db.executescript('''PRAGMA foreign_keys=ON; PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS runs(day TEXT,mode TEXT,state TEXT,region TEXT,meta TEXT,summary TEXT,screened INTEGER,seconds REAL,usage TEXT,PRIMARY KEY(day,mode));
    CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY,pkey TEXT UNIQUE,mode TEXT,first TEXT,updated TEXT,due TEXT,grade TEXT,card TEXT,preference TEXT DEFAULT '',until_day TEXT DEFAULT '',admit TEXT DEFAULT '',deep TEXT DEFAULT '');
    CREATE TABLE IF NOT EXISTS evidence(id INTEGER PRIMARY KEY,pid INTEGER REFERENCES projects(id),ref TEXT,kind TEXT,quote TEXT,url TEXT,full INT,first TEXT,last TEXT,UNIQUE(pid,ref,kind));
    CREATE TABLE IF NOT EXISTS events(day TEXT,pid INTEGER REFERENCES projects(id),reason TEXT,old TEXT,grade TEXT,snapshot TEXT);
    CREATE TABLE IF NOT EXISTS feedback(day TEXT,pid INTEGER REFERENCES projects(id),action TEXT,note TEXT);
    CREATE TABLE IF NOT EXISTS seen(mode TEXT,ref TEXT,fp TEXT,day TEXT,PRIMARY KEY(mode,ref));
    CREATE INDEX IF NOT EXISTS due_projects ON projects(mode,due);
    CREATE INDEX IF NOT EXISTS by_day ON events(day);
    ''');return db

def pending(db,mode,day):
    rows=db.execute('''SELECT * FROM projects WHERE mode=? AND preference!='排除' AND (until_day='' OR until_day<=?) AND grade!='C' ORDER BY due,preference='关注' DESC,id''',(mode,str(day))).fetchall()
    due=[];prior=[]
    for p in rows:
        c=json.loads(p['card']);prior.append([p['id'],c['country'],c['buyer'],c['task'],c['fee'],'准入已人工核验' if p['admit'] else '准入待核',p['preference']])
        if p['due']<=str(day):
            host=db.execute('SELECT url FROM evidence WHERE pid=? ORDER BY last DESC LIMIT 1',(p['id'],)).fetchone()
            # 不向外发人工意见、资质材料或财务数据
            tail=' 合作政策 续约 终止' if mode=='境内' else ' vendor eligibility payment terms closed'
            q=' '.join((c['country'],c['task'],urlsplit(host[0]).hostname if host else '',tail))
            due.append({'id':p['id'],'query':q[:145]})
    return due[:2],prior[:28]

def guard(data,mode):
    country=data['country']
    if mode=='跨境' and (re.search('待核|待证|不明|未知|不详|未见|暂无|不确定|可能|疑似|中国大陆|大陆企业|内地|境内|全球|部分|未披露|待查|[？?/（）()]',country) or country in ('中国','大陆','海外','境外','欧洲','亚洲','北美','多国','东南亚','欧盟')):raise ValueError('付款地未证')
    if re.search('无具体买方|无具体客户|仅平台推广|仅平台广告|无付款国|主体与国别不明|付款方不明|付款地不明|无付款方名|仅供方推广',data['fact']+data['risk']):raise ValueError('买方未证')

def freshness(card,day):
    text=card['fact']+'；'+card['fee'];old=False
    for m in re.finditer(r'(20\d\d)[年./-](\d{1,2})[月./-](\d{1,2})日?',text):
        prev=text[max(0,m.start()-15):m.start()];after=text[m.end():m.end()+7]
        if not re.search('开标|截止|申请期|到期|截至|投标时间',prev+after):continue
        if dt.date(*map(int,m.groups()))<day:old=True
    if old:
        if not card['fact'].startswith('历史'):card['fact']='历史公告，所列日期已过，不作现行入口。'+card['fact']
        if re.search('接近截止|即将|仍在|尚未|未出',card['risk']):card['risk']='所列日期已过，结果、续约及准入均待核。'
    return old

def verify(c,rows,mode):
    if not isinstance(c,dict) or not all(isinstance(c.get(k),str) and clean(c[k]) for k in FIELDS):raise ValueError('缺字段')
    data={k:clean(c[k],190) for k in FIELDS};data['physical']=c.get('physical') is not False
    if BAN.search(' '.join(data[k] for k in FIELDS[:6])):raise ValueError('排除行业')
    if (data['country'] in ['中国','中国大陆','大陆','境内','内地'])!=(mode=='境内') or data['country'] in ['未知','待核','海外','境外','不明']:raise ValueError('付款地')
    guard(data,mode)
    if mode=='境内':data['country']='中国大陆'
    evidence=[]
    if not isinstance(c.get('evidence'),list):raise ValueError('缺引用')
    for e in c['evidence'][:8]:
        if not isinstance(e,dict):continue
        i=e.get('i');kind=e.get('type');q=clean(e.get('quote'),110)
        if type(i)!=int or not 0<=i<len(rows) or kind not in ('成交','需求','渠道','反证','关闭') or len(q)<12:continue
        x=rows[i];full=q in x['raw']
        if not full and q not in x['desc']:continue
        if kind in ('需求','成交') and (x['role']=='境内对照' or BAN.search(q)):continue
        if kind=='关闭' and (not full or not re.search('关闭|终止|停招|不再接受|closed|discontinued',q,re.I)):continue
        if kind=='成交' and not re.search(r'中标|成交|实付|合同金额|awarded|paid|contract value|落札',q,re.I):kind='需求'
        evidence.append((x['ref'],kind,q,x['url'],int(full)))
    if not any(e[1] in ('需求','成交','关闭') for e in evidence):raise ValueError('无可对照需求引文')
    if mode=='跨境' and not any(e[1]=='关闭' for e in evidence):
        proof=clean(c.get('payerQuote'),140);matched=False
        for ref,kind,q,url,full in list(evidence):
            if kind not in ('需求','成交') or len(proof)<12:continue
            source=next(x for x in rows if x['ref']==ref)
            if proof in source['desc'] or proof in source['raw']:
                evidence.append((ref,'预算方',proof,url,int(proof in source['raw'])));matched=True;break
        if not matched:raise ValueError('跨境缺少同源预算方引文')
    return data,evidence

def upsert(db,mode,day,c,rows):
    d=str(day);card,ev=verify(c,rows,mode);expired=freshness(card,day)
    key=digest(mode+'|'+ '|'.join(norm(card[k]) for k in ('country','buyer','task','fee')))
    p=db.execute('SELECT * FROM projects WHERE pkey=?',(key,)).fetchone()
    if not p:
        for ref,kind,q,url,full in ev:
            if kind not in ('成交','需求','关闭'):continue
            p=db.execute('SELECT p.* FROM projects p JOIN evidence e ON e.pid=p.id WHERE p.mode=? AND e.ref=? AND e.kind IN (?,?,?)',(mode,ref,'成交','需求','关闭')).fetchone()
            if p:break
    if not p and type(c.get('old'))==int and c['old']:
        test=db.execute('SELECT * FROM projects WHERE id=? AND mode=?',(c['old'],mode)).fetchone()
        if test:
            prev=json.loads(test['card'])
            if all(norm(card[k])==norm(prev[k]) for k in ('country','buyer','task')):p=test
    if p and (p['preference']=='排除' or p['until_day']>d or p['grade']=='C'):return None
    if not p and not any(e[1] in ('需求','成交') for e in ev):raise ValueError('孤立关闭声明')
    old=p['grade'] if p else '';changed=False
    pid=p['id'] if p else db.execute('INSERT INTO projects(pkey,mode,first,updated,grade,card) VALUES(?,?,?,?,?,?)',(key,mode,d,d,'B',js(card))).lastrowid
    for ref,kind,q,url,full in ev:
        before=db.execute('SELECT quote,full FROM evidence WHERE pid=? AND ref=? AND kind=?',(pid,ref,kind)).fetchone()
        if not before or (full and (not before['full'] or before['quote']!=q)):changed=True
        db.execute('''INSERT INTO evidence(pid,ref,kind,quote,url,full,first,last) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(pid,ref,kind) DO UPDATE SET last=excluded.last,quote=CASE WHEN excluded.full>=full THEN excluded.quote ELSE quote END,full=max(full,excluded.full)''',(pid,ref,kind,q,url,full,d,d))
    # 交易、合作、准入三证分开；摘要不可升A，物流项目只能人工例外
    trade={urlsplit(e[3]).hostname for e in ev if e[1]=='成交' and e[4]};supply={urlsplit(e[3]).hostname for e in ev if e[1]=='渠道' and e[4]}
    grade='B'
    if p and not expired and p['admit'] and c.get('grade')=='A' and not card['physical'] and any(t!=s for t in trade for s in supply) and not any(e[1] in ('反证','关闭') for e in ev) and not re.search('准入待核|准入不明|仅询价|已过期|资格未知|已截止',card['risk']+card['fact']):grade='A'
    if any(e[1]=='关闭' for e in ev) and c.get('grade')=='C':grade='C'
    if not expired and p and not changed and grade=='B' and old=='A' and not card['physical'] and c.get('grade')=='A' and not any(e[1] in ('反证','关闭') for e in ev):grade=old
    due=str(day+dt.timedelta(days=2 if grade=='A' or p and p['preference']=='关注' else 7))
    reason='新发现' if not old else ('评级变化' if old!=grade else ('证据更新' if changed else ''))
    if reason:
        db.execute('UPDATE projects SET updated=?,due=?,grade=?,card=?,deep=? WHERE id=?',(d,due,grade,js(card),'',pid))
        db.execute('INSERT INTO events VALUES(?,?,?,?,?,?)',(d,pid,reason,old,grade,js(card)))
    else:db.execute('UPDATE projects SET due=? WHERE id=?',(due,pid))
    return pid

def review(db,mode,day,usage):
    p=db.execute("SELECT * FROM projects WHERE mode=? AND grade='A' AND deep='' AND preference!='排除' AND until_day<=? ORDER BY preference='关注' DESC,updated DESC LIMIT 1",(mode,str(day))).fetchone()
    if not p:return
    check=ROOT.parent/'biz-check';gate=subprocess.run([sys.executable,str(check/'scripts/check.py'),js({'gold':{'demand':True}})],capture_output=True,text=True,timeout=10,check=True)
    rules='\n'.join((check/f).read_text() for f in ['SKILL.md','references/card.md','references/gold.md'])
    if mode=='跨境':rules+=(ROOT/'references/cross-border.md').read_text()
    evidence=[tuple(x) for x in db.execute('SELECT kind,quote,full FROM evidence WHERE pid=? ORDER BY last DESC LIMIT 8',(p['id'],))]
    result=model(rules+'\n自动复核，不调用工具。仅输出JSON：{"review":"中文快筛结论，明确三本账、金矿判断、反证和止损，不评分，限350字"}。同行成交不是我方收款；只做观察或放弃，不授权经营。核验结果：'+gate.stdout+'\n项目及证据：'+p['card']+js(evidence),usage,1500)
    text=clean(result['review'],470)
    if not text:raise ValueError('空复核')
    db.execute('UPDATE projects SET deep=? WHERE id=?',(text,p['id']))

def run(db,mode,day,retry=False):
    start=time.monotonic();d=str(day);prev=db.execute('SELECT * FROM runs WHERE day=? AND mode=?',(d,mode)).fetchone()
    if prev and (not retry or prev['state'] not in ('失败','中断','运行中')):return '已运行，不重复采集：'+mode+' '+prev['state']
    meta=[];usage=[];summary='';region='';n=0;state='运行中';elapsed=0
    if prev:
        usage=json.loads(prev['usage']);elapsed=prev['seconds'];meta=json.loads(prev['meta'])
        if len(usage)>=2 or any('重试' in x for x in meta):raise RuntimeError('已达重试或模型上限')
        meta.append({'重试':True,'role':'重试','engine':'重试','errors':[],'原状态':prev['state'],'原因':prev['summary'],'原用时':elapsed})
    def save():
        db.execute('INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?,?,?,?,?)',(d,mode,state,region,js(meta),summary,n,round(elapsed+time.monotonic()-start,2),js(usage)));db.commit()
    save()
    try:
        due,prior=pending(db,mode,day);region,stats,rows=gather(mode,day,due);meta.extend(stats);save()
        if not rows:raise RuntimeError('无有效来源')
        weak=any(m['errors'] or not m.get('valid') for m in stats) or not any(x['role'] in ('需求','扩搜') and (x['raw'] or x['desc']) for x in rows)
        seen={r['ref']:r['fp'] for r in db.execute('SELECT ref,fp FROM seen WHERE mode=?',(mode,))}
        fresh=[x for x in rows if seen.get(x['ref'])!=x['fp']]
        if not fresh and not due and not db.execute("SELECT 1 FROM projects WHERE grade='A' AND deep='' AND mode=? AND preference!='排除' AND until_day<=?",(mode,d)).fetchone():
            state='部分异常' if weak else '正常';summary='来源无变化，未调用模型';save();return mode+' '+state+' '+summary
        if not any(x['raw'] or x['desc'] for x in rows):raise RuntimeError('只有标题，无分析材料')
        cards,summary,n=analyze(mode,day,rows,prior,usage);save();invalid=0;accepted=set()
        with db:
            for c in cards:
                try:pid=upsert(db,mode,day,c,rows[:n])
                except ValueError:invalid+=1;continue
                if pid:accepted.add(pid)
            if not invalid:
                db.executemany('INSERT OR REPLACE INTO seen VALUES(?,?,?,?)',[(mode,x['ref'],x['fp'],d) for x in rows[:n]])
            for item in due:
                if item['id'] not in accepted:db.execute('UPDATE projects SET due=? WHERE id=?',(str(day+dt.timedelta(days=1)),item['id']))
        summary=summary.rstrip('。；')+f'；初筛{n}条，入库或复核{len(accepted)}项，证据校验拒绝{invalid}项，新增或变动页面{len(fresh)}条。'
        if len(usage)<2:review(db,mode,day,usage)
        state='部分异常' if weak or invalid else '正常'
    except BaseException as ex:
        db.rollback();state='中断' if isinstance(ex,(KeyboardInterrupt,TimeoutError)) else '失败';summary='未完整运行：'+type(ex).__name__+' '+(str(ex)[:60] if type(ex) in (ValueError,RuntimeError) else '')
    save();return mode+' '+state+' '+summary

def feedback(db,pid,action,note,day,until=''):
    p=db.execute('SELECT * FROM projects WHERE id=?',(pid,)).fetchone()
    if not p or not note.strip():raise ValueError('项目或理由缺失')
    if action=='暂缓' and (not until or dt.date.fromisoformat(until)<=day):raise ValueError('需要未来截止日期')
    with db:
        if action in ('准入已核','撤销准入'):
            db.execute('UPDATE projects SET admit=?,due=? WHERE id=?',(note if action=='准入已核' else '',str(day),pid))
            if action=='撤销准入' and p['grade']=='A':
                db.execute("UPDATE projects SET grade='B',deep='',updated=? WHERE id=?",(str(day),pid));db.execute('INSERT INTO events VALUES(?,?,?,?,?,?)',(str(day),pid,'撤销准入','A','B',p['card']))
        else:
            db.execute('UPDATE projects SET preference=?,until_day=?,due=? WHERE id=?',(action if action!='恢复' else '',until if action=='暂缓' else '',str(day),pid))
        db.execute('INSERT INTO feedback VALUES(?,?,?,?)',(str(day),pid,action,note))

def main():
    os.umask(0o077);day=dt.datetime.now(TZ).date();parser=argparse.ArgumentParser();sp=parser.add_subparsers(dest='cmd',required=True)
    a=sp.add_parser('run');a.add_argument('mode',choices=MODES);a.add_argument('--retry',action='store_true')
    a=sp.add_parser('report');a.add_argument('kind',choices=['日报','周报','月报']);a.add_argument('--vault',action='store_true');a.add_argument('--quiet',action='store_true')
    a=sp.add_parser('feedback');a.add_argument('id',type=int);a.add_argument('action',choices=['关注','排除','暂缓','恢复','准入已核','撤销准入']);a.add_argument('note');a.add_argument('--until',default='')
    sp.add_parser('status');a=sp.add_parser('show');a.add_argument('id',type=int)
    a=parser.parse_args();db=connect(HOME)
    with (HOME/'batch.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:sys.exit('已有批次运行，未重入；请稍后重试')
        if a.cmd=='run':
            def timeout(*_):raise TimeoutError()
            signal.signal(signal.SIGALRM,timeout);signal.alarm(290)
            print(run(db,a.mode,day,a.retry));signal.alarm(0)
            if db.execute('SELECT state FROM runs WHERE day=? AND mode=?',(str(day),a.mode)).fetchone()[0] in ('失败','中断','运行中'):sys.exit(1)
        if a.cmd=='feedback':feedback(db,a.id,a.action,a.note,day,a.until);print(a.id,a.action)
        if a.cmd=='show':
            for sql in ['SELECT * FROM projects WHERE id=?','SELECT * FROM evidence WHERE pid=?','SELECT day,old,grade,reason FROM events WHERE pid=?','SELECT * FROM feedback WHERE pid=?']:
                print(js([dict(x) for x in db.execute(sql,(a.id,))]))
        if a.cmd=='status':
            for sql in ['PRAGMA integrity_check','SELECT day,mode,state,screened,seconds,usage,summary FROM runs ORDER BY day DESC LIMIT 14','SELECT id,mode,grade,updated,due,preference,json_extract(card,\'$.name\') AS name FROM projects ORDER BY updated DESC LIMIT 50']:
                print(js([dict(x) for x in db.execute(sql)]))
        if a.cmd=='report':
            from reports import export
            print(export(db,day,a.kind,HOME,a.vault,a.quiet))
if __name__=='__main__':
    # 兼容旧作业，禁止 V2 命令绕开资格和费用限制。
    if sys.argv[1:2]==['run']:
        args=['resume' if '--retry' in sys.argv else 'run']+[s for s in sys.argv[2:] if s!='--retry']
        os.execv(sys.executable,[sys.executable,str(ROOT/'scripts/bizradar.py'),*args])
    main()
