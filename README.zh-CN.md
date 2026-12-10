# Agent Resource Manager

[English](README.md) · [v0.1.0 下载页](https://github.com/ffffflex/agent-resource-manager/releases/tag/v0.1.0) · [MIT 许可证](LICENSE)

用一个 Codex Skill 查看后台开发进程、归属项目、TCP 端口和本机资源。扫描默认只读，清理必须由人确认且只针对本 Skill 启动并登记的任务进程。

## 安装

从 GitHub 下载 ZIP 和校验文件，验证后在解压目录运行安装器。

```sh
(
  set -eu
  temp=$(mktemp -d)
  trap 'rm -rf -- "$temp"' EXIT
  cd "$temp"
  base=https://github.com/ffffflex/agent-resource-manager/releases/download/v0.1.0
  curl -fsSLO "$base/agent-resource-manager-0.1.0.zip"
  curl -fsSLO "$base/SHA256SUMS.txt"
  shasum -a 256 -c SHA256SUMS.txt
  unzip -q agent-resource-manager-0.1.0.zip
  cd agent-resource-manager-0.1.0
  sh scripts/install.sh
)
```

安装位置为 `~/.agents/skills/agent-resource-manager/`。安装程序会在目标已存在时停止。启动新 Codex 会话后调用 `$agent-resource-manager`。

## 只读功能

- 扫描开发进程的父子关系、CPU、RSS、运行时长和可能的启动来源。
- 按 Git 仓库和工作树归属汇总，无法证实来源时标记未知。
- 检查可见 TCP 端口及 IPv4 回环地址的绑定冲突。
- 查看系统 CPU、内存压力、Swap 和压缩内存，权限不足的指标留空。

```sh
ARM=~/.agents/skills/agent-resource-manager/scripts/arm.py
python3 "$ARM" scan
python3 "$ARM" projects --json
python3 "$ARM" ports --check 3000
python3 "$ARM" report --json
```

## 经确认的清理

在可以通过本机回环地址提供文件的测试目录中启动一个示例服务。

```sh
python3 "$ARM" start --task demo --cwd . -- python3 -m http.server 0 --bind 127.0.0.1
python3 "$ARM" finish JOB_ID
python3 "$ARM" dry-run JOB_ID
python3 "$ARM" cleanup JOB_ID --confirm PLAN_TOKEN
```

将占位符替换为实际返回的任务 ID 和一次性令牌。检查 PID、归属和受影响端口，得到明确授权后才执行最后一条命令。正式服务优先走应用已有的退出接口。详细参数见 [操作说明](references/operations.md)。本地私有日志可能含子进程输出，分享前需要复核。

## 安全边界与卸载

现有或未知进程只报告。清理前重新核验进程启动身份、父进程、执行文件、子进程及已预览的监听端口。退出超时后保留进程并报告。扫描报告可区分 RSS、系统空闲、压缩内存、Swap 和负载，RSS 差值不能直接解释为物理内存回收。

已验证 Apple Silicon macOS 和本机 Codex Skill 发现流程。CLI 可独立运行。Claude Code、Linux、Windows 和自动生命周期触发未实机验证。无需额外 Python 包。

先让自己登记的任务安全退出，再把安装目录移出用户级 Skills 路径。默认状态目录在 `~/.local/state/agent-resource-manager/`，需要保留的日志可以另行归档。移除 Skill 不会终止正在运行的进程。

## 实测示例

下图使用隔离测试的实际扫描数值重新排版。只显示本次测试创建的进程。

![已脱敏的隔离扫描摘录](docs/terminal-example.png)

隔离样本从 6 个进程降至 4 个。三次采样的测试进程 RSS 合计中位数从 220.1 MiB 降至 153.3 MiB，**仅在这组测试中下降约 30.4%**。同期系统空闲内存指标保持 36%。
