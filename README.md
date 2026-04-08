# YouTube AI 选题自动化系统 (本地版)

把你原来写给 n8n 的工作流，落地成可在本地定时运行的脚本：

- 读取频道列表（本地 `data/channels.csv`）
- 拉取每个频道最近 30 条视频（YouTube Data API v3）
- 计算 ER / VI / RB / OHS
- 补充选题判断字段：视频链接、描述、封面、时长、频道订阅量、起量速度
- Gemini 标题打标（带指数退避 + SQLite 缓存，避免每天重复花 token）
- 生成单文件 HTML 报告（Tailwind CDN + Chart.js CDN，CSS/JS 内联）
- 可选：SMTP 发邮件

## 1) 安装

```bash
cd /Users/wujiaqi/Documents/Playground/youtube-ai-topics
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
pip install -e .
```

## 2) 配置

复制一份配置：

```bash
cp config.example.toml config.toml
cp data/channels.example.csv data/channels.csv
```

然后编辑 `config.toml`：

- `youtube.api_key`：YouTube Data API Key
- `gemini.api_key`：Gemini API Key
- `email.*`：需要发邮件就填；不需要可把 `email.enabled=false`
- `feishu.*`：如果要推送到飞书群，把 `feishu.enabled=true` 并填入群机器人的 `webhook`

## 3) 运行

```bash
source .venv/bin/activate
python -m ytauto.run --config config.toml
```

输出：

- HTML 报告：`reports/report-YYYY-MM-DD.html`
- 本次原始数据快照：`cache/run-YYYY-MM-DD.json`
- 标签缓存 SQLite：`cache/tag_cache.sqlite3`
- 如果开启飞书：会同步发送一张日报卡片到飞书群

## 4) macOS 定时 (Launchd)

生成的示例 plist 在 `automation/`（你改一下路径后加载即可）。  
也可以用 `cron`，但 launchd 更适合 macOS。

## 5) OpenClaw 集成

如果你在用 OpenClaw 加载本地插件，这个仓库里已经加了插件：

- 插件目录：`/Users/wujiaqi/Documents/Playground/openclaw-plugins/youtube-ai-topics`
- 工具名：`youtube_ai_topics`
- 动作：`{"action":"run"}`（会执行 `python -m ytauto.run --config config.toml`）

## 6) 飞书推送

推荐用“飞书群机器人 webhook”：

1. 在目标飞书群里添加自定义机器人
2. 复制 webhook 地址
3. 如果机器人开启了签名校验，再复制 secret
4. 在 `config.toml` 里设置：

```toml
[feishu]
enabled = true
webhook = "https://open.feishu.cn/open-apis/bot/v2/hook/..."
secret = ""
title_prefix = "每日 AI 视频选题策略报告"
```

当前飞书版本会发送：

- 当日摘要卡片
- TOP 5 爆款视频
- 本地 HTML 报告路径提示
- 失败时自动发送错误消息

## 7) GitHub Pages 可点击日报

如果你希望在飞书里直接点击打开日报，可以把 `docs/` 目录发布到 GitHub Pages。

当前项目已经支持：

- 每次生成日报时同步更新 `docs/latest.html`
- `docs/index.html` 自动跳转到最新日报
- 飞书卡片支持放一个“点击查看完整日报”按钮

配置示例：

```toml
[publish]
public_base_url = "https://muziailab.github.io/youtube-ai-topics"
latest_filename = "latest.html"
pages_output_dir = "docs"
```

然后在 GitHub 仓库设置里启用 Pages：

- `Settings`
- `Pages`
- `Build and deployment`
- Source 选择 `Deploy from a branch`
- Branch 选择 `main`
- Folder 选择 `/docs`

启用后，飞书里的日报按钮就会指向：

`https://muziailab.github.io/youtube-ai-topics/latest.html`
