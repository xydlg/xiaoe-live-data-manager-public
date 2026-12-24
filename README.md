# 小鹅通直播数据管理工具

在本机导入小鹅通导出的 CSV，用浏览器查看直播场次、观看时长、评论和新用户留存情况。后端使用 Python 和 SQLite，前端使用 React 和 Vite。

## 先用示例数据运行

使用 Python 3.12 和 Node.js 22.12 或更新的 LTS 版本。在仓库根目录创建并激活 Python 虚拟环境，确认 `python` 指向该环境。

在第一个终端运行以下命令。

```sh
cd xiaoe_mvp
npm ci --prefix frontend
npm run seed
npm run backend
```

在第二个终端从仓库根目录启动前端。

```sh
cd xiaoe_mvp
npm run frontend
```

打开 [直播看板](http://127.0.0.1:5187/)。首次载入示例会生成 120 个虚构用户和 9 场模拟直播。如果数据库已有用户，`npm run seed` 会跳过导入。通过 [健康检查](http://127.0.0.1:8000/api/health) 可以查看服务状态和用户数。

## 使用自己的数据

- 在“数据导入”页指定本机用户 CSV 或直播记录目录。正式导入前，先备份数据，将示例数据与业务数据分开。
- 可选的后台同步需要在仓库根目录运行 `python -m pip install -r xiaoe_data/requirements.txt`。只使用自己有权访问和导出的数据。
- 启动后端前，将环境变量 `XIAOE_LIVE_KEYWORD` 设为自己的直播标题关键词。默认值为“示例课程”。认证配置见[数据导出说明](xiaoe_data/README.md)。
- 本工具仅供本机使用。请勿将后端暴露到公网。登录信息、数据库、备份和导出文件保留在本机。不要上传包含用户信息的文件或提交真实凭据。

## 测试与构建

在已激活虚拟环境并安装前端依赖后，从仓库根目录运行以下命令。

```sh
cd xiaoe_mvp
npm run test:backend
npm run test:frontend
npm run build:frontend
```

更多说明见[看板与导入口径](xiaoe_mvp/README.md)、[运行与备份](xiaoe_mvp/docs/运行说明.md)及[接口说明](xiaoe_mvp/docs/接口说明.md)。
