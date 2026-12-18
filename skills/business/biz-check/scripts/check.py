"""渠道复利法：同批次分账及证据评分。仅使用标准库。"""
import json
import sys
from decimal import Decimal, ROUND_HALF_UP

WEIGHTS = (15, 15, 15, 10, 10, 10, 10, 5, 5, 5)
FIELDS = {'cash','net_cash','refund','supply','commission','other','hours','partner_cost','partner_hours'}

COST_FIELDS = {'baseline_cost','baseline_pass','ai_cost','ai_pass'}

def gold_gate(g, veto, contribution):
    required = {'demand':'真实终端需求','paid':'我方实收','accepted':'可靠验收','positive':'我方正贡献','retained':'我方可持续受益','resilient':'替代后持续付费证据'}
    if not isinstance(g,dict) or set(g)-set(required)-{'partner_right','own_right','platform_free'} or any(type(v) is not bool for v in g.values()):
        raise ValueError('金矿证据只接受指定布尔字段，未知请省略')
    facts = g.copy()
    if contribution is not None and contribution <= 0:
        facts['positive'] = False
    missing = [label for key,label in required.items() if not facts.get(key)]
    label = '否决' if veto else '长期候选' if not missing else '短期现金流' if facts.get('paid') and facts.get('positive') else '待验证假设'
    rights = '我方获权，须限于授权范围' if g.get('own_right') else '我方无权' if g.get('own_right') is False else '我方权利待核'
    if g.get('partner_right'):
        rights = '伙伴获权不代表我方；'+rights
    return dict(label=label, gaps=missing, rights=rights, note='免费内置构成替代压力，利润流向待证' if g.get('platform_free') else '不能以意向代替实付；候选不等于扩张许可')

def check(d):
    if not isinstance(d, dict) or set(d) - FIELDS - COST_FIELDS - {'scores','veto','comparable','gold'}:
        raise ValueError('请传入包含约定字段的 JSON 对象')
    if type(d.get('veto', False)) is not bool:
        raise ValueError('veto 必须是布尔值')
    if type(d.get('comparable', False)) is not bool:
        raise ValueError('comparable 必须是布尔值')
    n = {}
    for key in FIELDS | COST_FIELDS:
        v = d.get(key)
        if v is None:
            continue
        if type(v) not in (int, float, Decimal):
            raise ValueError(key+' 必须是数字')
        v = Decimal(str(v))
        if not v.is_finite() or v < 0:
            raise ValueError(key+' 必须是非负有限数字')
        if key.endswith('_pass') and v != v.to_integral_value():
            raise ValueError('合格结果数必须是整数')
        n[key] = v
    if 'net_cash' in n and ('cash' in n or 'refund' in n):
        raise ValueError('净回款与退款前口径不可混用')
    net = n.get('net_cash')
    if {'cash','refund'} <= n.keys():
        if n['refund'] > n['cash']:
            raise ValueError('退款超过同批次收款，请核对批次')
        net = n['cash'] - n['refund']
    c = p = None
    if net is not None and {'supply','commission','other'} <= n.keys():
        c = net - n['supply'] - n['commission'] - n['other']
    if {'commission','partner_cost'} <= n.keys():
        p = n['commission'] - n['partner_cost']
    def money(x):
        return None if x is None else float(x.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
    def rate(x, key):
        return money(x / n[key]) if x is not None and n.get(key) else None
    s = d.get('scores',[None]*len(WEIGHTS))
    if not isinstance(s,list) or len(s)!=len(WEIGHTS) or any(v is not None and (type(v) is not int or not 0<=v<=5) for v in s):
        raise ValueError('按顺序传入10个0至5的整数或null')
    missing = [i for i,v in enumerate(s,1) if v is None]
    score = None
    if d.get('veto'):
        band = '否决，不评分'
    elif missing:
        band = '证据不足，不评分'
    else:
        score = sum(v*w for v,w in zip(s,WEIGHTS)) // 5
        band = '优先小测' if score >= 85 else '重点补证' if score >= 75 else '观察' if score >= 65 else '暂缓'
    result = dict(contribution=money(c), hourly=rate(c,'hours'), partner_income=money(p),
                  partner_hourly=rate(p,'partner_hours'),score=score,band=band,missing_scores=missing)
    if COST_FIELDS.intersection(d) or 'comparable' in d:
        # 只有同口径、质量达标的两组真实结果才算相对节省率。
        saving = None
        if not COST_FIELDS <= n.keys():
            note = '缺成本或验收数量'
        elif not n['baseline_pass'] or not n['ai_pass']:
            note = '存在零合格结果的组，不得推算节省率'
        elif not d.get('comparable'):
            note = '可比性未确认，不比较'
        elif not n['baseline_cost']:
            note = '基线成本为零，不计算相对比例'
        else:
            ratio = n['ai_cost'] * n['baseline_pass'] / (n['baseline_cost'] * n['ai_pass'])
            saving = money((1-ratio)*100)
            note = '同口径单位成本比较，不等于我方利润变化'
        result.update(baseline_unit=rate(n.get('baseline_cost'),'baseline_pass'),
                      ai_unit=rate(n.get('ai_cost'),'ai_pass'),saving_pct=saving,comparison=note)
    if 'gold' in d:
        result['gold'] = gold_gate(d['gold'], d.get('veto',False), c)
    return result

if __name__ == '__main__':
    if len(sys.argv) != 2:
        sys.exit('请传入一个 JSON 对象，字段见 references/card.md')
    try:
        print(json.dumps(check(json.loads(sys.argv[1],parse_float=Decimal)),ensure_ascii=False))
    except (ValueError, ArithmeticError) as exc:
        sys.exit('输入无效：'+str(exc))
