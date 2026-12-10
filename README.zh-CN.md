# Agent Resource Manager

用一个 Codex Skill 查看后台开发进程、归属项目、TCP 端口和本机资源。扫描默认只读，清理必须由人确认且只针对本 Skill 启动并登记的任务进程。

## 安装

解压取得的项目包，在目录中执行 `sh scripts/install.sh`。安装位置为 `~/.agents/skills/agent-resource-manager/`。安装程序会在目标已存在时停止。启动新 Codex 会话后调用 `$agent-resource-manager`。

```sh
ARM=~/.agents/skills/agent-resource-manager/scripts/arm.py
python3 "$ARM" scan
python3 "$ARM" projects --json
python3 "$ARM" ports --check 3000
python3 "$ARM" report --json
```

可从需要管理的任务目录运行 `start --task LABEL --cwd DIRECTORY -- EXECUTABLE ARG...`。任务完成后，依次运行 `finish JOB`、`dry-run JOB`。确认影响后才执行 `cleanup JOB --confirm TOKEN`。详细参数见 `references/operations.md`。日志存放在本地私有状态目录，日志可能包含被启动程序的输出。真实账号或凭证不要作为命令行参数。

## 安全边界与卸载

现有或未知进程只报告。清理前重新核验进程启动身份、父进程、执行文件、子进程及已预览的监听端口。退出超时后保留进程并报告。扫描报告可区分 RSS、系统空闲、压缩内存、Swap 和负载，RSS 差值不能直接解释为物理内存回收。

已验证 Apple Silicon macOS 和本机 Codex Skill 发现流程。CLI 可独立运行。Claude Code、Linux、Windows 和自动生命周期触发未实机验证。无需额外 Python 包。

先让自己登记的任务安全退出，再把安装目录移出用户级 Skills 路径。默认状态目录在 `~/.local/state/agent-resource-manager/`，需要保留的日志可以另行归档。移除 Skill 不会终止正在运行的进程。

## 实测示例

下图使用隔离测试的实际扫描数值重新排版。只显示本次测试创建的进程。

![已脱敏的隔离扫描摘录](docs/terminal-example.png)
