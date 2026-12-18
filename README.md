# BizRadar V3.0 · 兄弟商业情报系统

> 给 AI 助手装上一套「商业探矿 + 渠道复利评估」工作流：**每天自动从公开信息里挖商机、给证据、做反证、出中文情报日报**，再用一张作战卡决定值不值得下场。

不是又一个"AI 帮你找项目"的对话提示词，而是一套**可审计、可限额、可复现**的商业情报流水线：每条线索都带原始链接与证据等级，模型不能自己编网址、授权、总分和评级。

## 亮点

- **双市场并行**：`境内` 与 `跨境` 各自检索、分榜、评级，互不排名、互不凑数，各自允许空榜。
- **12 道工序**：方向 → 查询清单 → 采集快照 → 清洗去重 → 提取事实 → 核引文与经营边界 → 渠道假设 → 当地与境内替代对比 → 独立反证 → 程序分级入库 → A 级独立复核 → 批次归档。
- **证据可追溯**：线索区分「网页片段 / 搜索摘要，原文待核」，转载与同源页面合并，历史中标只作需求线索、不当在招订单。
- **硬性经营边界**：工业品、企业金融、上市/IPO 相关一律排除；轻资产、无实物流优先，例外需单列审批。
- **程序管钱**：默认每天两市场合计最多 16 次模型请求、18 个检索组、模型预估上限 USD 0.10；换模型要先过 100 道合成情景题的准入考试（默认 30 天有效）。
- **只读优先、不擅自行动**：不自动联系、注册、投标、投钱、发布客户材料；写入只在明确授权的批次、反馈或归档时发生。
- **报告自动归档**：日报 / 周报 / 月报写入本地并同步 Obsidian，文件有差异另存、不覆盖人工编辑。
- **可回滚**：断点续跑按步骤 SHA-256 校验，恢复最多两次，不伪造缺测天数。

## 套件内容

| 模块 | 路径 | 说明 |
|---|---|---|
| 商业探矿者 | `skills/business/biz-mine/` | 8 个参考资料（含 100 题准入题库 `exam.json`、双市场轮换查询源 `sources.json`）+ 9 个脚本 |
| 渠道复利评估 | `skills/business/biz-check/` | 渠道复利法规则、五类金矿/十类机遇判断、百分制作战卡 + `check.py` 算账与核验脚本 |
| 多源检索适配 | `skills/research/web-search/` | 必应/搜狗/360/微信/百度千帆/GitHub 等多源搜索与 Tavily 适配 |
| 统一入口 | `scripts/biz-mine-daily.py` | `daily` / `run` / `resume` / `status` / `report` / `evaluate` / `feedback` / `trial` / `replay` / `certify` |
| 使用说明书 | `docs/使用说明书.md` | 12 章完整中文手册：从第一次使用、读日报到排程与异常恢复 |

## 安装

需要 Python 3.10+ 与 Hermes Agent 运行环境（本机验证版本：Hermes Agent、Python 3.14、OpenAI SDK 2.54）。

```bash
# 1) 克隆到 Hermes 技能目录（配置文件根目录默认 ~/.hermes）
git clone https://github.com/hmlj168/bizradar.git /tmp/bizradar
mkdir -p ~/.hermes/skills/business ~/.hermes/skills/research ~/.hermes/scripts
cp -r /tmp/bizradar/skills/business/biz-mine  ~/.hermes/skills/business/
cp -r /tmp/bizradar/skills/business/biz-check ~/.hermes/skills/business/
cp -r /tmp/bizradar/skills/research/web-search ~/.hermes/skills/research/
cp /tmp/bizradar/scripts/biz-mine-daily.py ~/.hermes/scripts/

# 2) 先看状态，不触发采集
python3 ~/.hermes/scripts/biz-mine-daily.py --help
python3 ~/.hermes/scripts/biz-mine-daily.py status

# 3) 跑离线回归
cd ~/.hermes/skills/business/biz-mine/scripts
python3 -m unittest -v test_mine test_radar
```

> 统一入口不带参数会执行 `daily`（会联网并可能产生模型费用），日常查看请加 `status`。本仓库不注册任何定时任务，调度需自行确认。

### 可选配置

| 环境变量 | 作用 | 默认 |
|---|---|---|
| `HERMES_HOME` | Hermes 配置根目录 | `~/.hermes` |
| `BIZRADAR_VAULT` | Obsidian 报告根目录（`--vault` 写入用） | `~/Obsidian` |
| `TAVILY_API_KEY` | Tavily 直连搜索（可选） | 未设置则跳过该引擎 |
| `BAIDU_API_KEY` | 百度千帆 AI 搜索（可选） | 未设置则跳过该引擎 |

模型配置在 `skills/business/biz-mine/references/bizradar.json`：默认使用 `deepseek-flash`（`https://api.deepseek.com/v1`），凭据只从运行环境读取，不写入技能、日志或报告。

## 仓库结构

```
skills/business/biz-mine/     商业探矿者 V3.0
  SKILL.md                    主流程与边界规则
  references/                 8 份：radar / domestic / cross-border / automation /
                              backup-restore / sources / exam.json / bizradar.json
  scripts/                    9 个：bizradar.py（主程序）及采集、契约、边界、
                              分级、报告、准入、回归测试
skills/business/biz-check/    渠道复利评估 V1.2
  SKILL.md  references/{card,gold}.md  scripts/check.py
skills/research/web-search/   多源检索与 Tavily 适配
scripts/biz-mine-daily.py     统一入口（默认 daily）
docs/使用说明书.md            完整使用说明书
```

## 兼容边界

- 面向 **Hermes Agent + WSL/Linux**；不是独立安装包或 Windows 可执行程序，也没有开箱即用的定时任务。
- 实时检索依赖公开搜索引擎与可选 API，可用性随网络环境变化；失败会记入报告，不会静默当作空榜。
- 模型费用只是**估算**，以服务商账单为准；搜索积分与聊天会话费用不计入。
- 100 道题只检验有限分类与结构化抽取，不证明完整网页研判能力；换模型或过期需重新验收。
- 本项目只做研究与线索排序，**不构成投资建议**，也不承诺盈利。

## 许可

MIT License，见 [LICENSE](LICENSE)。
