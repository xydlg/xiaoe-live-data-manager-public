# 直播用户行为数据管理系统

以下命令均从仓库根目录开始执行。每个代码块可在单独的终端中运行。

本项目用于管理和分析直播用户行为数据，包含 SQLite 数据库、Python 后端 API、React 前端看板。

## 功能范围

- 新注册用户数据导入
- 每场直播用户行为数据导入
- 用户进入过哪些直播间查询
- 用户行为明细查询
- 直播场次数据管理
- 新粉留存漏斗、活性分层、观看时长分布、评论分布、留存矩阵热力图

## 技术栈

- 数据库：SQLite
- 后端：Python 标准库 HTTP Server + sqlite3
- 前端：React + Vite + Lucide Icons

## 快速启动

安装前端依赖：

```powershell
cd .\xiaoe_mvp\frontend
npm ci
```

初始化示例数据：

```powershell
cd .\xiaoe_mvp
npm run seed
```

启动后端：

```powershell
cd .\xiaoe_mvp
npm run backend
```

启动前端：

```powershell
cd .\xiaoe_mvp
npm run frontend
```

访问前端：

```text
http://127.0.0.1:5187/
```

后端健康检查：

```text
http://127.0.0.1:8000/api/health
```

## 数据导入

前端进入“数据导入”页面，填写本机 CSV 文件或目录路径。

新注册用户 CSV：

```text
C:\Users\...\用户列表.csv
```

直播行为 CSV 目录：

```text
C:\Users\...\livedata
```

## 关键口径

- 观看时长分析统一使用 `累计观看时长(秒)`。
- `直播间停留时长(秒)` 独立保留，只用于停留分析，不混入观看时长。
- 用户占比 = 当前分桶用户数 / 全部已观看直播的新注册用户数。
- 留存矩阵单元格 = 当前观看时长分桶中，至少进入第 N 场直播的用户数。

## 测试与构建

后端测试：

```powershell
cd .\xiaoe_mvp
npm run test:backend
```

前端构建：

```powershell
cd .\xiaoe_mvp
npm run build:frontend
```
