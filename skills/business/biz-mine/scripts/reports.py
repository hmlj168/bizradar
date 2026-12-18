"""只从本机数据库渲染。缺批不能静默，周月报标明缺测天数。"""
import datetime as dt,json,os,hashlib
from collections import Counter
from pathlib import Path
from scout import MODES
VAULT=Path(os.getenv('BIZRADAR_VAULT') or (Path.home()/'Obsidian'))

def window(day,kind):
    if kind=='月报':
        end=day.replace(day=1)-dt.timedelta(days=1);return end.replace(day=1),end
    return day-dt.timedelta(days=6 if kind=='周报' else 0),day

def render(db,day,kind):
    start,end=window(day,kind);span=(end-start).days+1
    title=f'兄弟商业情报{kind} {end}'
    lines=[f'# {title}',f'北京时间 {start} 至 {end}。仅为研究线索，B 需补证；公告、询价与中标均不代表我方收款。']
    quiet=kind=='日报';logs=[];usage=[];queries=[];seconds=0
    for mode in MODES:
        args=(mode,str(start),str(end));lines.append('## '+mode)
        runs=list(db.execute('SELECT * FROM runs WHERE mode=? AND day BETWEEN ? AND ? ORDER BY day',args))
        if len(runs)!=span or any(x['state']!='正常' for x in runs):quiet=False
        if not runs:lines.append('未采集，不作空榜判断。');continue
        if kind=='日报' and runs[0]['state']=='运行中':raise RuntimeError('采集尚未结束或意外中断，拒绝提前出报')
        states=Counter(x['state'] for x in runs);screened=sum(x['screened'] for x in runs)
        lines.append('、'.join(f'{k} {v} 批' for k,v in states.items())+f'；缺测 {span-len(runs)} 天，初筛 {screened} 条。')
        for row in runs:
            meta=json.loads(row['meta']);usage.extend(json.loads(row['usage']));queries+=meta;seconds+=row['seconds']
            if kind=='日报':lines.append(f"本轮检索方向：{row['region']}。"+row['summary'].split('；初筛')[0].replace('。；','。').rstrip('。')+'。')
            issues=[m['engine']+'/'+m['role']+'：'+('、'.join(m['errors']) or '未返回有效页面') for m in meta if not m.get('重试') and (m['errors'] or not m.get('valid'))]
            for m in meta:
                if m.get('重试'):logs.append(f"- {row['day']} {mode}：首轮{m.get('原状态','异常')} {m.get('原因','')}，已重试。")
            if issues or row['state'] not in ('正常','部分异常'):logs.append(f"- {row['day']} {mode}："+('；'.join(issues) or row['summary']))
        events=list(db.execute('SELECT e.*,p.preference,p.until_day FROM events e JOIN projects p ON e.pid=p.id WHERE p.mode=? AND e.day BETWEEN ? AND ? ORDER BY e.rowid',args))
        recent={e['pid']:e for e in events if e['preference']!='排除' and e['until_day']<=str(day)}
        if recent:quiet=False
        grades=Counter(e['grade'] for e in recent.values());names={'A':'优先复核','B':'观察','C':'淘汰'}
        lines.append('本期变动项目：'+'，'.join(f'{names[g]} {grades[g]}' for g in 'ABC')+'。')
        if kind!='日报':
            last_start=start-dt.timedelta(days=span) if kind=='周报' else (start-dt.timedelta(days=1)).replace(day=1)
            last=db.execute("SELECT count(*) FROM runs WHERE mode=? AND day>=? AND day<? AND state IN ('正常','部分异常')",(mode,str(last_start),str(start))).fetchone()[0]
            if last==(start-last_start).days and states['正常']+states['部分异常']==span:
                prev=db.execute('SELECT count(*) FROM projects WHERE mode=? AND first>=? AND first<?',(mode,str(last_start),str(start))).fetchone()[0]
                current=db.execute('SELECT count(*) FROM projects WHERE mode=? AND first BETWEEN ? AND ?',args).fetchone()[0]
                lines.append(f'新增入库：上期 {prev} 项，本期 {current} 项。只反映发现量，不推断市场增长。')
            else:lines.append('相邻两期覆盖不全，不判断增长。')
            shifts=[f"{x['day']} 编号{x['pid']} {x['old']}→{x['grade']}" for x in events if x['old'] and x['old']!=x['grade'] and x['pid'] in recent]
            if shifts:lines.append('评级变化：'+'；'.join(shifts))
            counts=Counter(json.loads(e['snapshot'])['country'] for e in recent.values());lines.append('变动项目的预算方分布：'+('、'.join(f'{k} {v}' for k,v in counts.most_common(5)) or '无记录'))
        shown=0
        for pid,e in sorted(recent.items(),key=lambda pair:(pair[1]['grade'],pair[1]['preference']!='关注',-pair[0])):
            c=json.loads(e['snapshot']);grade=e['grade']
            if e['reason'].startswith('归档：'):
                lines.append(f"- 未列入观察：编号 {pid}，{e['reason']}。")
                continue
            if grade=='C' or c['physical']:
                lines.append(f"- 编号 {pid} {c['name']}："+('已淘汰' if grade=='C' else '资产或物流条件待人工核查，不推荐'));continue
            if shown>=3:continue
            shown+=1;lines.append(f"### {grade} · {c['name']}（编号 {pid}）")
            lines.append(f"{e['day']} {e['reason']}｜{c['country']} · {c['buyer']}｜{c['fee']}")
            for label,key in [('需求线索','fact'),('拟议分工','channel'),('替代与比较','compare'),('收支','money'),('缺口','risk'),('建议核查','next')]:lines.append(f'- {label}：'+c[key].replace('假设：假设：','假设：').replace('待核：待核：','待核：'))
            for a in db.execute("SELECT * FROM evidence WHERE pid=? AND first<=? ORDER BY kind IN ('需求','成交') DESC,full DESC,last DESC LIMIT 4",(pid,str(end))):
                level='网页片段' if a['full'] else '搜索摘要，原文待核';lines.append(f"- [{a['kind']} · {level}](<{a['url']}>)：{a['quote']}")
            p=db.execute('SELECT updated,deep FROM projects WHERE id=?',(pid,)).fetchone()
            if grade=='A':lines.append('渠道复利法复核：'+(p['deep'] if p['updated']<=str(end) and p['deep'] else '未完成，不作经营判断'))
        if kind!='日报':
            todo=db.execute("SELECT id,card FROM projects WHERE mode=? AND grade!='C' AND preference!='排除' AND until_day<=? AND due<=? ORDER BY due LIMIT 3",(mode,str(day),str(day))).fetchall()
            if todo:lines.append('当前到期复查：'+'；'.join(str(p['id'])+' '+json.loads(p['card'])['risk'] for p in todo))
    lines.append('## 运行与费用')
    valid=[m for m in queries if not m.get('重试')];domains=set(d for m in valid for d in m.get('domains',[]))
    lines.append(f'检索组 {len(valid)}，返回有效页面的组 {sum(bool(m.get("valid")) for m in valid)}，结果涉及 {len(domains)} 个域名。批次累计耗时 {seconds:.2f} 秒。')
    lines.extend(logs)
    if usage:
        tokens=sum((u['in'] or 0)+(u['out'] or 0) for u in usage);cost=sum(u['usd'] or 0 for u in usage)
        lines.append(f'模型 {len(usage)} 次；'+(f'{tokens} tokens' if all(u['in'] is not None for u in usage) else '用量不全')+('，模型估算 USD %.6f'%cost if all(u['usd'] is not None for u in usage) else '，模型费用待核')+'。')
    direct=[m for m in valid if m['engine']=='tavily'];used=sum(m.get('credits') or 0 for m in direct)
    lines.append(f'Tavily 直连已回报 {used} credits。未回传的搜索费用不计入估算，实际费用以账单为准。')
    return title,'\n\n'.join(lines)+'\n',quiet

def save(path,body):
    path.parent.mkdir(exist_ok=True,parents=True)
    if path.exists():
        if path.read_text()==body:return path
        path=path.with_name(path.stem+'-'+hashlib.sha256(body.encode()).hexdigest()[:10]+'.md')
        if path.exists():
            if path.read_text()!=body:raise FileExistsError('已有人工修改，不覆盖')
            return path
    tmp=path.with_suffix('.'+str(os.getpid())+'.part')
    with tmp.open('x') as f:f.write(body);f.flush();os.fsync(f.fileno())
    tmp.replace(path)
    if path.read_text()!=body:raise IOError('归档核对失败')
    return path

def export(db,day,kind,home,vault=False,quiet=False):
    title,text,silent=render(db,day,kind)
    if kind=='日报' and '未采集，不作空榜判断' in text:raise RuntimeError('两模块未齐，拒绝提前出日报')
    path=save(home/'reports'/(title+'.md'),text)
    if vault:
        if not VAULT.is_dir():raise RuntimeError('Obsidian 不可用，本机副本：'+str(path))
        path=save(VAULT/'商业情报'/kind/(title+'.md'),text)
    if silent and quiet:return ''
    return str(path)+'\n'+text
