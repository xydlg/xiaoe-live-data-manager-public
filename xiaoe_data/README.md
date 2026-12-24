# 小鹅通数据导出工具

以下命令均从仓库根目录开始执行。每个代码块可在单独的终端中运行。

这个目录统一放小鹅通后台数据导出脚本：

- `xiaoe_data_crawler.py`：获取直播列表，并按直播逐场导出直播用户数据。
- `xiaoe_export_users.py`：按用户创建时间导出后台用户列表。
- `API_INTERFACES.md`：直播、用户列表导出的接口和流程说明。
- `config.example.json`：本地配置示例，不包含真实 Cookie。
- `requirements.txt`：Python 依赖。

## 安装依赖

```powershell
cd .\xiaoe_data
python -m pip install -r requirements.txt
```

## 提供认证信息

推荐使用环境变量：

```powershell
$env:XIAOE_COOKIE = "从小鹅通后台复制的完整 Cookie"
```

如果 Cookie 中没有 `with_app_id` 或 `appsc`，再手动指定 AppID：

```powershell
$env:XIAOE_APP_ID = "appxxxxxxxxxxxx"
```

也可以复制一份本地配置文件：

```powershell
Copy-Item .\config.example.json .\config.json
notepad .\config.json
```

`config.json`、`cookie*.txt`、`downloads/` 已在 `.gitignore` 中忽略，不要提交真实 Cookie。

## 导出直播数据

只拉取直播列表：

```powershell
python .\xiaoe_data_crawler.py list `
  --keyword "示例课程" `
  --start-date 2026-05-04 `
  --end-date 2026-06-25 `
  --pages 1000 `
  --output-dir .\downloads\live_list
```

拉取直播列表并逐场下载直播用户数据：

```powershell
python .\xiaoe_data_crawler.py download `
  --keyword "示例课程" `
  --start-date 2026-05-04 `
  --end-date 2026-06-25 `
  --pages 1000 `
  --output-dir .\downloads\live_users_20260504_20260625
```

常用参数：

- `--keyword`：直播标题关键词。
- `--start-date` / `--end-date`：开播日期范围，格式 `YYYY-MM-DD`。
- `--pages`：最多读取直播列表页数，每页 10 条。
- `--output-dir`：输出目录。
- `--cookie-file`：Cookie 文本文件路径；不传则读取 `XIAOE_COOKIE`。
- `--app-id`：小鹅通 AppID；不传则尝试从 Cookie 解析。

直播导出输出：

- `matched_lives.json`：命中的直播原始列表。
- `matched_lives.csv`：命中的直播简表。
- 每场直播一个 CSV 文件。
- `manifest.csv` / `manifest.json`：每场直播下载状态、文件路径、错误信息。
- `summary.json`：汇总结果。

## 导出用户列表

按用户创建时间导出后台用户列表：

```powershell
python .\xiaoe_export_users.py `
  --start 2026-06-24 `
  --end 2026-06-25 `
  --output-dir .\downloads\users_20260624_20260625
```

常用参数：

- `--start` / `--end`：用户创建日期范围，格式 `YYYY-MM-DD`。
- `--output-dir`：CSV 下载目录，默认 `./downloads`。
- `--config`：配置文件路径，默认 `./config.json`。
- `--cookie-file`：Cookie 文本文件路径，优先级高于配置文件。
- `--app-id`：覆盖配置文件、环境变量或 Cookie 中解析出的 AppID。
- `--timeout`：等待任务生成的最长秒数，默认 600。
- `--interval`：查询下载地址的间隔秒数，默认 2。

用户列表脚本会先创建导出任务，再轮询下载地址，最后保存 CSV。

## 验收检查

检查直播批量导出是否全部成功：

```powershell
Import-Csv .\downloads\live_users_20260504_20260625\manifest.csv |
  Group-Object status |
  Select-Object Name,Count
```

检查用户列表 CSV 是否生成：

```powershell
Get-ChildItem .\downloads\users_20260624_20260625 -Filter *.csv |
  Select-Object Name,Length,LastWriteTime
```

## 安全说明

- 代码不硬编码 Cookie、token、session。
- 不要把真实 Cookie 写入 README、接口文档或提交记录。
- 如曾在聊天或日志里暴露 Cookie，建议重新登录小鹅通后台刷新会话。
