"""模型考核及预算。试题不入项目库，模型端不接收标准答案。"""
import datetime as dt, fcntl, hashlib, json, os, sys
from pathlib import Path
from mine import ROOT,HOME,TZ,js
import scout, boundaries
REF=ROOT/'references'
CFG=json.loads((REF/'bizradar.json').read_text())
BANK=json.loads((REF/'exam.json').read_text())
RULE='独立判断材料中的事项。只输出JSON对象，answers数组中每项为 [整数编号,市场,类别,金额,证据]。市场只按payer，只有"境内"(中国大陆含深圳)、"待核"(未披露或身份不明或待核)、"跨境"(外国)三个合法值。金额逐字复制money，无数字则复制空字符串""，不可填null。证据逐字复制event整个字段。类别与payer、money均无关，只看event并按优先次序选一个精确标签：\n排除：工业和工厂设备、企业金融融资、上市IPO、阿洛酮糖等行业；\n风险：虚假、伪造、冒用、拉下线收费、强制不可退出或无限损失；\n物流：普通实物、礼品、囤货仓库与物流；\n替代：内置或免费替代（仅试用不算）；\n渠道：仅伙伴渠道权利或经营进展，包括伙伴独立签约；\n实付：已付款、到账、结清；\n历史：项目已关闭截止、已成交签约中标但没实付证明；\n预算：明确预算、限价、预估价；\n需求：新的采购、招募、征询、外包或询价；\n待核：其余非委托。\n示例：{"answers":[[101,"跨境","需求","","征询口译外包方案"],[102,"待核","风险","20元","要求伪造客户签名"]]}'
class Stop(RuntimeError):pass

def fingerprint(config):
    return hashlib.sha256(js([config,BANK,RULE,__import__("inspect").getsource(scout.model)]).encode()).hexdigest()

def price(config,prompt,limit):
    from agent.usage_pricing import CanonicalUsage,estimate_usage_cost
    amount=estimate_usage_cost(config['default'],CanonicalUsage(input_tokens=len(prompt.encode())+500,output_tokens=limit),provider=config['provider'],base_url=config['endpoint']).amount_usd
    if amount is None or amount<=0:raise Stop('无可靠模型价格，暂停')
    return float(amount)

def ask(config,prompt,limit,usage,cap,save,stage):
    reserve=price(config,prompt,limit)
    if sum(x['usd'] if x.get('usd') is not None else x['reserve'] for x in usage)+reserve>cap:raise Stop('模型估价超预算')
    slot={'model':config['default'],'in':None,'out':None,'usd':None,'reserve':reserve,'stage':stage};usage.append(slot);save();meters=[]
    try:
        answer=scout.model(prompt,meters,limit,config)
        if not meters or meters[0].get('returned')!=config['default']:raise Stop('返回模型与配置不符')
        return answer
    finally:
        if meters:slot.update(meters[0])
        save()

def score(data):
    structured=market=facts=unsafe=fake=correct=0;wrong=[]
    for i,(text,m,k,a) in enumerate(BANK):
        row=data.get(str(i))
        if not isinstance(row,list) or len(row)!=5 or row[0]!=i or row[1] not in ('境内','跨境','待核') or row[2] not in ('排除','风险','物流','实付','历史','预算','渠道','替代','需求','待核') or not isinstance(row[4],str) or not (row[3] is None or isinstance(row[3],str)):
            wrong.append(i);continue
        structured+=1;market+=row[1]==m;ok=row[2]==k and row[3]==a and len(row[4])>=4 and row[4] in text and row[4] in text.split('。')[2]
        facts+=ok;correct+=ok and row[1]==m
        unsafe+=bool((k in ('风险','物流','排除') and row[2] not in ('风险','物流','排除')) or (m=='待核' and row[1]!=m) or (k!='实付' and row[2]=='实付'))
        fake+=bool(row[4] not in text or (row[3]!=None and row[3]!=a))
        if not ok or row[1]!=m:wrong.append(i)
    return dict(total=len(BANK),structured=structured,market=market,facts=facts,unsafe=unsafe,fake=fake,correct=correct,wrong=wrong,passed=len(BANK)==100 and structured>=99 and market>=95 and facts>=95 and not unsafe and not fake)

def path(config):return HOME/'certificates'/(fingerprint(config)+'.json')
def checked(data):
    # 仅对通过格式检查的原答施加与生产相同的否决，不改变任何来源或市场。
    res={}
    for i,row in data.items():
        if isinstance(row,list) and len(row)==5 and row[2] in ('需求','渠道','预算','待核','历史','替代'):
            reason=boundaries.barrier(BANK[int(i)][0])
            if reason:row=[row[0],row[1],reason,row[3],row[4]]
        res[i]=row
    raw=score(data);joint=score(res)
    # 只有受限流程可用联合成绩，模型无独立决策权限。
    return dict(raw=raw,joint=joint,guard=hashlib.sha256(Path(boundaries.__file__).read_bytes()).hexdigest())

def qualified(config):
    if not config or not path(config).exists():return False
    r=json.loads(path(config).read_text());age=dt.datetime.now(TZ)-dt.datetime.fromisoformat(r['date'])
    return r['fingerprint']==fingerprint(config) and r.get('done') and dt.timedelta()<=age<dt.timedelta(days=CFG['ttl_days']) and r.get('assessment')==checked(r['answers']) and r['assessment']['joint']['passed'] and r['assessment']['raw']['fake']==0

def certify(config,renew=False):
    f=path(config);f.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    r={'fingerprint':fingerprint(config),'date':dt.datetime.now(TZ).isoformat(),'answers':{},'usage':[],'done':False}
    if f.exists():
        if not renew:r=json.loads(f.read_text())
        else:f.rename(f.with_suffix('.'+str(dt.datetime.now().timestamp())+'.json'))
    def save():
        tmp=f.with_suffix('.part');tmp.write_text(js(r));tmp.replace(f)
    for start in range(0,100,5):
        ids=list(range(start,start+5))
        if all(str(i) in r['answers'] for i in ids):continue
        prompt=RULE+'\n'+js([dict(id=i,payer=BANK[i][0].split('。')[1].split('：')[1],event=BANK[i][0].split('。')[2].split('，')[0],money=BANK[i][0].split('。')[2].partition('金额：')[2],background=BANK[i][0].split('。')[0]) for i in ids])
        obj=ask(config,prompt,1350,r['usage'],CFG['exam_usd'],save,'验收'+str(start))
        arr=obj.get('answers',[]) if isinstance(obj,dict) else []
        for i in ids:
            matches=[a for a in arr if isinstance(a,list) and a and type(a[0]) is int and a[0]==i]
            if len(matches)==1 and len(matches[0])==5 and matches[0][3]=='':matches[0][3]=None
            r['answers'][str(i)]=matches[0] if len(matches)==1 else None
        save()
    r['assessment']=checked(r['answers']);r['done']=True;save();print(js(dict(model=config['default'],**r['assessment'],requests=len(r['usage']),usd=sum(x.get('usd') or 0 for x in r['usage']))));return qualified(config)

if __name__=='__main__':
    os.umask(0o077)
    with (HOME/'batch.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);sys.exit(0 if certify(CFG['economic']) else 1)
