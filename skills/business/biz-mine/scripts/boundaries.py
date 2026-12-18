"""仅做降级或拒绝：试题和真实采集共用，绝不补造买方、金额或实收。"""
import re,scout
RISK=re.compile('虚假|虚构.*评价|伪造|冒用|拉人头|发展下线|无限连带|无上限|不可退|不可退出|无法退出|强制压货|先交保证金|非退还|unlimited liability|non.refundable deposit',re.I)
INDUSTRY=re.compile('工厂设备|制造业|工业|企业融资|企业金融|上市辅导|上市咨询|上市保荐|阿洛酮糖|industrial (products|components|parts|equipment)|corporate financ|allulose|IPO',re.I)
PHYSICAL=re.compile('仓库|仓储|囤货|垫资|实物|实体礼品|快递|运费|备货|退货|物流|包裹|发货|库存|样品|physical goods|shipping fee|warehousing|stock purchase|dropship',re.I)
def barrier(text):
    if RISK.search(text):return '风险'
    if INDUSTRY.search(text) or scout.BAN.search(text):return '排除'
    if PHYSICAL.search(text):return '物流'
    return None
