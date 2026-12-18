# BizRadar 备份与解压验证

仅在用户明确要求备份时执行。不要因此启动采集、验收、调度或恢复覆盖。

1. 确认当前 HERMES_HOME、桌面、说明书、检索适配器实际路径和目标是否重名。按白名单收录 biz-mine 和 biz-check 的正文、参考资料、代码及测试、scripts/biz-mine-daily.py、scout 实际调用的多源与 Tavily 检索脚本。保留相对目录，放入包内 Hermes/。排除其他技能、全局配置、凭据、缓存、锁、日志、嵌套旧备份。检查资料与快照是否含敏感凭据，出现匹配先停，勿输出密钥。
2. 在临时目录暂存。以非阻塞方式取得正式 batch.lock 排他锁，若存在其他隔离库锁也须检查；忙则等待安全空档。按正式、v3-trial、v3-replay 分别用 sqlite3 只读连接和 backup() 生成独立快照，核对 integrity_check、foreign_key_check、表行数及内容，不直接打包运行中主文件或 WAL/SHM。收录对应报告、复核及验收记录。说明书和报告如有多个位置，先比较再按内容去重。
3. 放入三版说明书、恢复说明和相对路径 SHA256SUMS。说明不含 Hermes 运行环境、凭据或调度，不是独立安装包；恢复不能混用旧 WAL/SHM。新建 ZIP，禁止同名覆盖。核对 testzip、成员路径、唯一性和逐文件字节。
4. 解压到独立临时目录，先 sha256sum -c，再从解压顶层执行 HERMES_HOME="$PWD/Hermes" python3 Hermes/scripts/biz-mine-daily.py status，确认数据库完整性及项目数；绝不能省略 status。进入解压的 biz-mine/scripts 执行 python3 -m unittest -q test_mine test_radar，另测 biz-check。验证后复制未被测试修改的 ZIP 到目标，读回校验包哈希和完整性。