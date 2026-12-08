# Agent Quota Monitor

> **Local-first, privacy-safe multi-agent & multi-account AI quota monitor desktop app & CLI** for **macOS, Windows, and Linux**.

[![Release Build](https://github.com/mathMing/agent-quota-monitor/actions/workflows/release.yml/badge.svg)](https://github.com/mathMing/agent-quota-monitor/actions/workflows/release.yml)
[![Latest Release](https://img.shields.io/github/v/release/mathMing/agent-quota-monitor?include_prereleases&label=Release)](https://github.com/mathMing/agent-quota-monitor/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg)](https://www.python.org/)
[![Platforms](https://img.shields.io/badge/Platform-macOS%20%7C%20Windows%20%7C%20Linux-10b981.svg)](#quick-install)

**Agent Quota Monitor** 帮助你在一个统一看板里实时监控多家 AI Coding Agent、订阅配额窗口与 API 钱包余额——**原生支持同一个平台接入多个账号**（例如多个 Codex `auth.json`、多个 Gemini CLI `oauth_creds.json`、多个 DeepSeek API Key），自动计算每组余量并标记 **★ 推荐优先使用** 账号。

---

## 核心亮点

- **同平台多账号分组 & 智能切换推荐**：同一平台添加多个账号时，按平台自动聚合分组，直观对比每个账号的 5h / 7d 窗口余量、余额和重置倒计时，自动标出当前最充裕的推荐账号。
- **19 种主流 Agent 与平台开箱即用**：覆盖 Codex、Gemini CLI、DeepSeek、DeepSeek Harness (DSH)、Hermes Agent (Nous Portal)、Claude Code、OpenRouter、Moonshot、Kimi Coding、Z.ai GLM、GitHub Copilot、SiliconFlow、MiniMax、OpenCode、New API 中转站及自定义 HTTP 接口。
- **跨平台桌面客户端 + 托盘 + CLI**：提供 `pywebview` 原生桌面窗口与 `pystray` 菜单栏/系统托盘常驻，支持一键开启系统开机自启，也支持 `--browser`、`--tray`、`--headless` 与 `agent-quota-monitor` / `aqm` 命令行工具。
- **零配置本机扫描 & 批量导入**：支持只读扫描本机 `~/.codex*`、`~/.gemini*`、`~/.hermes*`、`~/.claude*`、`~/.local/share/opencode` 与常见环境变量；也支持批量导入多行 Key 或多份凭证路径。
- **本地优先与隐私保护**：所有凭证仅保存在本地 SQLite（POSIX `0600` 权限），后端接口与错误日志自动脱敏，前端支持一键「隐私模糊模式」与深浅双主题。

---

## 支持平台矩阵（19 种）

| 平台 | 分类 | 认证方式 | 监控指标与特性 |
| :--- | :--- | :--- | :--- |
| **OpenAI Codex** | 核心 Agent | `auth.json` 文件 / JSON / OAuth Token | 5h 窗口、7d 周额度、附加模型窗口、Credits、Reset Credits、`limit_reached` 检测 |
| **Gemini CLI** | 核心 Agent | `oauth_creds.json` 文件 / JSON / Token | 自动 `loadCodeAssist` 发现项目、`retrieveUserQuota` 各模型剩余百分比与重置时间 |
| **DeepSeek API** | 核心 Agent | API Key / 环境变量 | 官方 `/user/balance` 实时总余额、充值余额、赠金余额（CNY/USD） |
| **DeepSeek Harness (DSH)** | 核心 Agent | API Key / 网关令牌 / 本地自计 | 三模式：官方余额+窗口、DSH 网关余额接口、本地 5h/7d 滚动窗口计量 |
| **Hermes Agent (Nous Portal)** | 核心 Agent | `~/.hermes/auth.json` / Token | 查询 Nous Portal 订阅窗口与积分余额，并只读解析 `~/.hermes/state.db` 本地统计 |
| **Claude Code** | 核心 Agent | `.credentials.json` / OAuth Token | 5h 会话窗口、7d 周总额度、Sonnet / Opus / Cowork 分项、Extra Usage |
| **Google Gemini API** | API 余额 | API Key / 环境变量 | AI Studio 连通性与可用模型数量探测 + 自设月度预算追踪 |
| **OpenRouter** | API 余额 | API Key / Management Key | `/api/v1/key` 单 Key 限额与免费日次数 + `/api/v1/credits` 账户总余额 |
| **Moonshot / Kimi API** | API 余额 | API Key（CN / Global） | `/v1/users/me/balance` 现金与代金券余额 |
| **SiliconFlow (硅基流动)** | API 余额 | API Key（CN / Global） | `/v1/user/info` 总余额、充值余额与赠送余额 |
| **OpenAI Platform API** | API 余额 | Admin Key / API Key | Admin Key 自动汇总本月 `/v1/organization/costs` 花费与预算对比 |
| **智谱 GLM / Z.ai Coding Plan** | Coding 套餐 | API Key（Z.ai / BigModel） | 5h Token 窗口、7d 周额度、月度 MCP/工具额度与重置时间 |
| **Kimi for Coding** | Coding 套餐 | API Key / 环境变量 | `api.kimi.com/coding/v1/usages` 5h/7d 窗口与会员等级 |
| **GitHub Copilot** | Coding 套餐 | GitHub Token / `GITHUB_TOKEN` | Premium 高级请求、Chat 与代码补全配额及月度重置日期 |
| **MiniMax Coding Plan** | Coding 套餐 | API Key（CN / Global） | 各模型当前窗口剩余/已用调用次数与重置时间 |
| **OpenCode (Zen / Go)** | Coding 套餐 | `auth.json` / API Key | 5h / 7d / 30d 滚动窗口与余额 |
| **New API / One API / 中转站** | 中转/自定义 | API Key / System Token | 支持 `/v1/dashboard/billing/*` 与 `/api/user/self`（自定义除数换算） |
| **自定义 HTTP 接口** | 中转/自定义 | Bearer / Raw / x-api-key / 无 | 任意 HTTP 接口 + JSON 点号路径提取（如 `data.balance_infos.0.total_balance`） |
| **手动/自计配额** | 中转/自定义 | 本地自计账本 | 适用于 Cursor / Windsurf / Trae 等，支持详情页一键 `+1` / `+10` / 清零 |

---

## Quick Install

### 1. 下载桌面安装包（推荐，无需配置 Python 环境）

前往 [GitHub Releases](https://github.com/mathMing/agent-quota-monitor/releases/latest) 下载对应系统的安装包：

- **macOS (Apple Silicon)**：下载 `AgentQuotaMonitor-macOS-arm64.dmg`，打开后将 `AgentQuotaMonitor.app` 拖入 `Applications` 即可运行。
- **Windows (x64)**：运行 `AgentQuotaMonitor-Setup-x64.exe` 安装（支持桌面快捷方式与开机自启），或解压便携版 `AgentQuotaMonitor-Windows-x64.zip` 双击 `AgentQuotaMonitor.exe`。
- **Linux (x64)**：
  - Debian / Ubuntu：`sudo apt install ./agent-quota-monitor_*_amd64.deb`
  - 通用发行版：解压 `AgentQuotaMonitor-Linux-x64.tar.gz` 并运行 `./install-desktop.sh`。

### 2. 源码一键安装到本机命令（macOS / Linux / Windows）

- **macOS / Linux**：
  ```bash
  git clone https://github.com/mathMing/agent-quota-monitor.git
  cd agent-quota-monitor
  bash packaging/install.sh
  ```
- **Windows (PowerShell)**：
  ```powershell
  git clone https://github.com/mathMing/agent-quota-monitor.git
  cd agent-quota-monitor
  powershell -ExecutionPolicy Bypass -File packaging\install.ps1
  ```

### 3. 零依赖极速试用（仅运行 Web 面板）

```bash
git clone https://github.com/mathMing/agent-quota-monitor.git
cd agent-quota-monitor
python3 server.py --demo
# 打开 http://127.0.0.1:8787
```

---

## 多账号使用指南

1. **多个 Codex / Gemini / Claude / Hermes CLI 账号**：
   - 终端里可用隔离目录登录多套账号（例如 `CODEX_HOME=~/.codex-work codex login`）。
   - 在本软件点击 **「扫描本机 CLI」**（自动识别 `~/.codex*`、`~/.gemini*`、`~/.hermes*`、`~/.claude*`，也支持输入自定义目录），勾选即可全部导入；CLI 自动刷新 Token 后，本软件每次轮询都会重新读取文件同步最新登录态。
2. **多个 API Key（如 DeepSeek / OpenRouter / Moonshot）**：
   - 点击顶部 **「批量导入」**，选择平台并每行输入 `账号别名,sk-xxxx`，一键导入全部账号并并发探测余额。

---

## CLI 与开机自启管理

安装后可直接使用全局命令 `agent-quota-monitor` 或简写 `aqm`：

```bash
aqm                          # 启动原生桌面窗口 + 系统托盘
aqm start --browser          # 后台运行并在默认浏览器打开
aqm start --tray             # 仅以托盘图标常驻后台
aqm start --headless         # 无界面纯 HTTP 服务模式（适合服务器）
aqm start --demo             # 若数据库为空则载入演示数据

aqm service install          # 开启开机自启（macOS LaunchAgent / Linux XDG+systemd / Windows Run）
aqm service status           # 查看当前开机自启状态
aqm service uninstall        # 关闭开机自启
aqm info                     # 查看版本、数据目录与日志路径
```

### 各系统本地数据与日志路径

| 系统 | SQLite 数据库位置 | 日志目录 |
| :--- | :--- | :--- |
| **macOS** | `~/Library/Application Support/AgentQuotaMonitor/monitor.db` | `~/Library/Logs/AgentQuotaMonitor/` |
| **Windows** | `%APPDATA%\AgentQuotaMonitor\monitor.db` | `%APPDATA%\AgentQuotaMonitor\logs\` |
| **Linux** | `~/.local/share/agent-quota-monitor/monitor.db` | `~/.local/share/agent-quota-monitor/logs/` |

---

## 安全与隐私设计

- 服务默认仅监听本机回环地址 `127.0.0.1`，不向任何第三方遥测服务器上传数据。
- 本地 SQLite 数据库在 POSIX 系统上强制设置 `0600` 权限，仅当前用户可读。
- 接口返回列表、历史快照、导出配置和错误日志均自动过滤 `token`、`secret`、`api_key`、`sk-...`、JWT 等敏感字符串。
- 前端支持一键开启 **「👁 隐私模式」**，对余额数字与邮箱标识自动进行模糊遮罩。

---

## 本地构建与测试

```bash
# 安装桌面与打包依赖
pip install ".[desktop,build]"

# 运行全部单元测试与集成测试
python3 -m unittest discover -s tests -v

# 为当前操作系统编译原生桌面安装包（.dmg / .exe+.zip / .deb+.tar.gz）
python3 packaging/build.py
```

本项目通过 [release.yml](.github/workflows/release.yml) 在 GitHub Actions 上自动针对 `macos-14`、`windows-latest`、`ubuntu-latest` 进行三端编译与发布。

## License

[MIT License](LICENSE)
