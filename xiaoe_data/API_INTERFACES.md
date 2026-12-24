# 小鹅通数据接口说明

## 认证方式

接口使用浏览器后台 Cookie 鉴权。代码不保存 Cookie，运行时通过以下二选一方式提供：

- 环境变量：`XIAOE_COOKIE`
- 文本文件：`--cookie-file cookie.txt`
- 配置文件：`config.json`，仅供本地使用，不要提交

`app_id` 可通过 `--app-id` 指定；不指定时，程序会尝试从 Cookie 的 `with_app_id` 或 `appsc` 字段解析。

## 直播接口 1：直播列表

- 方法：`POST`
- 地址：`https://admin.xiaoe-tech.com/xe.live.bff_b/manage/list/1.0.0`
- Content-Type：`application/octet-stream`
- Referer：`https://admin.xiaoe-tech.com/t/live`
- 额外 Header：`xe-admin-version: 2`

请求包核心字段：

```json
{
  "search_content": "示例课程",
  "alive_play_state": -1,
  "alive_type": -1,
  "alive_mode": -1,
  "page": 1,
  "state": -1,
  "create_mode": -1,
  "zb_start_at_min": "2026-05-04 00:00:00",
  "zb_start_at_max": "2026-06-25 23:59:59",
  "tag_ids": [],
  "order_by": 0,
  "page_size": 10,
  "is_get_belong": 1,
  "is_get_belong_list": true,
  "belong_user_ids": [],
  "business_type": 0,
  "is_team_mode": 0
}
```

响应读取：

- 直播数组：`data.live_list`
- 常用字段：`id`、`title`、`room_id`、`app_id`、`zb_start_at`

## 直播接口 2：导出任务列表

- 方法：`POST`
- 地址：`https://admin.xiaoe-tech.com/xe.basic-platform.dlc.task.list/1.0.0`
- Content-Type：`application/json;charset=UTF-8`
- Referer：`https://admin.xiaoe-tech.com/t/basic-platform/downloadCenter`
- 额外 Header：`X-Requested-With: XMLHttpRequest`

请求包：

```json
{
  "page_index": 1,
  "page_size": 10,
  "file_name": "",
  "myself": 1
}
```

响应读取：

- 任务数组：`data.result`
- 常用字段：`task_id`、`state`、`is_show_down`、`records_num`、`file_url`、`file_name`

## 直播接口 3：创建直播用户数据导出任务

- 方法：`POST`
- 地址：`https://admin.xiaoe-tech.com/xe.basic-platform.dlc.oa.task.producer/1.0.0`
- Content-Type：`application/json;charset=UTF-8`
- Referer：`https://admin.xiaoe-tech.com/t/live/userlist/{resource_id}`
- 额外 Header：`X-Requested-With: XMLHttpRequest`

请求包结构：

```json
{
  "module_id": 52,
  "genrate_type": 0,
  "params": "{\"resource_id\":\"直播ID\",\"resource_name\":\"直播标题\",\"custom_items\":[\"user_id\",\"wx_nickname\"],\"excel_type\":\"csv\",\"version\":1.09}"
}
```

说明：

- `params` 是 JSON 字符串。
- `module_id=52` 对应直播用户列表导出。
- `custom_items` 控制导出字段，代码里使用完整字段列表。

## 直播接口 4：获取任务下载地址或文件流

- 方法：`POST`
- 地址：`https://admin.xiaoe-tech.com/xe.basic-platform.dlc.oa.task.download/1.0.0`
- Content-Type：`application/json;charset=UTF-8`
- Referer：`https://admin.xiaoe-tech.com/t/basic-platform/downloadCenter`
- 额外 Header：`X-Requested-With: XMLHttpRequest`

请求包：

```json
{
  "app_id": "appxxxxxxxxxxxx",
  "task_id": 1001
}
```

响应可能有三种：

- 直接返回 CSV/ZIP 文件流
- 302 跳转到下载地址
- JSON 中返回临时下载 URL

代码会自动识别三种情况。

## 直播接口 5：文件下载

- 方法：`GET`
- 地址：接口 4 返回的临时 URL
- 常见域名：`*.cos.xiaoe-materials.com`

说明：

- 如果下载地址是小鹅通后台域名，会带 Cookie。
- 如果下载地址是 CDN 域名，不带 Cookie，避免把后台凭证发到第三方下载域。

## 直播数据执行流程

1. 调用接口 1 拉取直播列表。
2. 按名称、日期范围做二次过滤。
3. 对每场直播调用接口 2 获取导出任务基线。
4. 调用接口 3 创建导出任务。
5. 轮询接口 2，等待任务 `is_show_down=1` 或出现 `file_url`。
6. 调用接口 4 获取下载文件或下载地址。
7. 调用接口 5 保存 CSV。
8. 写入 `manifest.csv`、`manifest.json`、`summary.json`。

## 用户列表接口 1：创建用户列表导出任务

- 方法：`POST`
- 地址：`https://admin.xiaoe-tech.com/xe.basic-platform.dlc.oa.task.producer/1.0.0`
- Content-Type：`application/json;charset=UTF-8`
- Referer：`https://admin.xiaoe-tech.com/t/user_manage/index`

请求包结构：

```json
{
  "module_id": 13421,
  "genrate_type": 0,
  "params": "{\"user_created_start\":\"2026-06-24\",\"user_created_end\":\"2026-06-25\",\"custom_items\":[\"real_name\",\"phone_number\"]}"
}
```

说明：

- `params` 是 JSON 字符串。
- `module_id=13421` 对应后台用户列表导出。
- `user_created_start` / `user_created_end` 控制用户创建时间范围。
- `custom_items` 控制导出字段，脚本默认导出姓名、手机号、城市、采集手机号、微信号、注册时间、所属推广员等常用字段。

响应读取：

- `data.task_id`：导出任务 ID。
- `data.estimate_time`：服务端预计生成秒数。

## 用户列表接口 2：查询用户列表下载地址

- 方法：`POST`
- 地址：`https://admin.xiaoe-tech.com/xe.basic-platform.dlc.oa.task.download/1.0.0`
- Content-Type：`application/json;charset=UTF-8`
- Referer：`https://admin.xiaoe-tech.com/t/basic-platform/downloadCenter`
- 额外 Header：`X-Requested-With: XMLHttpRequest`

请求包：

```json
{
  "app_id": "appxxxxxxxxxxxx",
  "task_id": 1002
}
```

响应读取：

- `data.url`：CSV 临时下载地址。

如果导出文件还没生成，接口会返回处理中状态。脚本会按 `--interval` 轮询，直到拿到下载地址或超过 `--timeout`。

## 用户列表执行流程

1. 从 `config.json`、环境变量或 Cookie 文件读取认证信息。
2. 校验并解析用户创建日期范围。
3. 调用创建导出任务接口，取得 `task_id` 和 `estimate_time`。
4. 等待预计生成时间后，轮询下载接口。
5. 拿到 `data.url` 后下载 CSV。
6. 根据响应头或 URL 解析文件名，避免覆盖同名文件。

## 失败判断

程序会在以下情况标记失败：

- Cookie 为空或失效。
- 接口返回非 JSON 登录页。
- 接口返回 `code` 非 0。
- 直播缺少 `id` 或 `title`。
- 导出任务等待超时。
- 下载结果为空文件。
