#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""小鹅通后台用户数据导出工具。

流程：创建导出任务 -> 轮询下载地址 -> 下载 CSV。
认证信息从 config.json、环境变量或 cookie 文件读取，不写死在源码中。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

try:
    import requests
    from requests import Response, Session
except ModuleNotFoundError:
    print("缺少 requests 依赖，请先执行：python -m pip install -r requirements.txt", file=sys.stderr)
    raise SystemExit(2)


PRODUCER_URL = (
    "https://admin.xiaoe-tech.com/"
    "xe.basic-platform.dlc.oa.task.producer/1.0.0"
)
DOWNLOAD_URL = (
    "https://admin.xiaoe-tech.com/"
    "xe.basic-platform.dlc.oa.task.download/1.0.0"
)
ADMIN_DOMAIN = "admin.xiaoe-tech.com"
DEFAULT_MODULE_ID = 13421


class ExportError(RuntimeError):
    """导出流程错误。"""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="按用户创建时间导出小鹅通用户数据并自动下载 CSV。"
    )
    parser.add_argument("--start", help="开始日期，格式 YYYY-MM-DD；省略时交互输入")
    parser.add_argument("--end", help="结束日期，格式 YYYY-MM-DD；省略时交互输入")
    parser.add_argument(
        "--output-dir",
        default="downloads",
        help="下载目录，默认 ./downloads",
    )
    parser.add_argument(
        "--config",
        default="config.json",
        help="配置文件路径，默认 ./config.json",
    )
    parser.add_argument("--app-id", help="覆盖配置文件或环境变量中的 app_id")
    parser.add_argument(
        "--cookie-file",
        help="包含完整 Cookie 字符串的文本文件；优先级高于配置文件",
    )
    parser.add_argument(
        "--module-id",
        type=int,
        default=DEFAULT_MODULE_ID,
        help=f"导出模块 ID，默认 {DEFAULT_MODULE_ID}",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=600,
        help="等待任务生成的最长秒数，默认 600",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="轮询间隔秒数，默认 2",
    )
    return parser.parse_args()


def load_json_config(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8-sig")
        data = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise ExportError(f"无法读取配置文件 {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise ExportError(f"配置文件 {path} 的顶层必须是 JSON 对象")
    return data


def normalize_cookie(cookie: str) -> str:
    cookie = (cookie or "").strip()
    cookie = re.sub(r"[\r\n]+", " ", cookie)
    cookie = re.sub(r"\s*;\s*", "; ", cookie)
    return cookie.strip()


def app_id_from_cookie(cookie: str) -> str:
    for key in ("with_app_id", "appsc"):
        match = re.search(rf"(?:^|;\s*){re.escape(key)}=([^;]+)", cookie)
        if match:
            return match.group(1).strip()
    return ""


def obtain_credentials(args: argparse.Namespace) -> tuple[str, str]:
    config_path = Path(args.config).expanduser()
    config = load_json_config(config_path)

    cookie = ""
    if args.cookie_file:
        cookie_path = Path(args.cookie_file).expanduser()
        try:
            cookie = cookie_path.read_text(encoding="utf-8-sig").strip()
        except OSError as exc:
            raise ExportError(f"无法读取 Cookie 文件 {cookie_path}: {exc}") from exc
    else:
        cookie = os.getenv("XIAOE_COOKIE", "").strip()
        if not cookie:
            cookie = str(config.get("cookie", "")).strip()

    cookie = normalize_cookie(cookie)
    app_id = (
        args.app_id
        or os.getenv("XIAOE_APP_ID")
        or str(config.get("app_id", "")).strip()
        or app_id_from_cookie(cookie)
    )

    if not app_id or app_id.startswith("请填写"):
        raise ExportError(
            "缺少 app_id。请在 config.json 中填写，设置环境变量 XIAOE_APP_ID，"
            "或提供包含 with_app_id/appsc 的完整 Cookie。"
        )
    if not cookie or cookie.startswith("请粘贴"):
        raise ExportError(
            "缺少 Cookie。请在 config.json 中填写，设置环境变量 XIAOE_COOKIE，"
            "或使用 --cookie-file。"
        )
    return app_id, cookie


def parse_iso_date(value: str, field_name: str) -> date:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError as exc:
        raise ExportError(f"{field_name}必须是 YYYY-MM-DD 格式，当前值：{value!r}") from exc


def obtain_date_range(args: argparse.Namespace) -> tuple[str, str]:
    start_raw = args.start or input("请输入开始日期（YYYY-MM-DD）：").strip()
    end_raw = args.end or input("请输入结束日期（YYYY-MM-DD）：").strip()

    start = parse_iso_date(start_raw, "开始日期")
    end = parse_iso_date(end_raw, "结束日期")
    if start > end:
        raise ExportError("开始日期不能晚于结束日期")
    return start.isoformat(), end.isoformat()


def add_cookie_string(session: Session, raw_cookie: str) -> None:
    """将浏览器复制出的 Cookie 字符串放入会话 CookieJar。

    不直接设置 Cookie 请求头，使服务端返回的 Set-Cookie 可以自动更新会话。
    """
    count = 0
    for part in raw_cookie.split(";"):
        key, sep, value = part.strip().partition("=")
        if sep and key:
            session.cookies.set(key, value, domain=ADMIN_DOMAIN, path="/")
            count += 1
    if count == 0:
        raise ExportError("Cookie 格式无效：未解析到任何 key=value 项")


def build_session(raw_cookie: str) -> Session:
    session = requests.Session()
    session.headers.update(
        {
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Origin": "https://admin.xiaoe-tech.com",
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/146.0.0.0 Safari/537.36"
            ),
        }
    )
    add_cookie_string(session, raw_cookie)
    return session


def build_export_filters(start: str, end: str) -> dict[str, Any]:
    """构造与后台“用户列表导出”一致的筛选条件。"""
    return {
        "search_type": 2,
        "search_content": "",
        "search_content_batch": [],
        "tag_id": "",
        "corp_tags": [],
        "source": -1,
        "user_type": 0,
        "user_type_ext": [],
        "first_pay_time_start": "",
        "first_pay_time_end": "",
        "last_paytime_start": "",
        "last_paytime_end": "",
        "user_created_start": start,
        "user_created_end": end,
        "min_fees": "",
        "max_fees": "",
        "min_pay_nums": "",
        "max_pay_nums": "",
        "user_crowd": [],
        "latest_visited_start": "",
        "latest_visited_end": "",
        "wx_gender": -1,
        "birth_start": {},
        "birth_end": {},
        "age_start": "",
        "age_end": "",
        "area": {"wx_province": [], "flag": 0},
        "company": "",
        "industry": "",
        "job": "",
        "is_wework_customer": 0,
        "is_tag_reverse": 0,
        "follow_user_ids": [],
        "has_belong_promoter": 0,
        "belong_promoter_ids": [],
        "belong_team": 0,
        "team_ids": [],
        "forbidden_comment": 0,
        "forbidden_purchase": 0,
        "forbidden_visit_shop": 0,
        "user_state_batch": [],
        "custom_items": [
            "real_name",
            "phone_number",
            "wx_city",
            "collection_phone",
            "wx_account",
            "user_created_at",
            "belong_promoter",
        ],
        "qw_group_ids": [],
        "qw_group_type": 0,
        "belong_team_staff": 0,
        "belong_team_staff_users": [],
    }


def decode_json_response(response: Response, stage: str) -> dict[str, Any]:
    if response.status_code in (401, 403):
        raise ExportError(f"{stage}失败：登录状态无效或无权限（HTTP {response.status_code}）")
    try:
        response.raise_for_status()
    except requests.HTTPError as exc:
        preview = response.text[:300].replace("\n", " ")
        raise ExportError(
            f"{stage}失败：HTTP {response.status_code}，响应：{preview}"
        ) from exc

    try:
        data = response.json()
    except requests.JSONDecodeError as exc:
        preview = response.text[:300].replace("\n", " ")
        raise ExportError(f"{stage}返回的不是 JSON：{preview}") from exc
    if not isinstance(data, dict):
        raise ExportError(f"{stage}返回格式异常：顶层不是对象")
    return data


def create_export_task(
    session: Session,
    start: str,
    end: str,
    module_id: int,
) -> tuple[int, int]:
    filters = build_export_filters(start, end)
    payload = {
        "module_id": module_id,
        "genrate_type": 0,  # 接口字段本身即为 genrate_type
        "params": json.dumps(filters, ensure_ascii=False, separators=(",", ":")),
    }
    try:
        response = session.post(
            PRODUCER_URL,
            json=payload,
            headers={"Referer": "https://admin.xiaoe-tech.com/t/user_manage/index"},
            timeout=(10, 60),
        )
    except requests.RequestException as exc:
        raise ExportError(f"创建导出任务时网络错误：{exc}") from exc

    body = decode_json_response(response, "创建导出任务")
    if body.get("code") != 0:
        raise ExportError(f"创建导出任务失败：{body.get('msg') or body}")

    task_data = body.get("data") or {}
    try:
        task_id = int(task_data["task_id"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ExportError(f"创建成功但未取得 task_id：{body}") from exc

    try:
        estimate_time = max(0, int(task_data.get("estimate_time", 0)))
    except (TypeError, ValueError):
        estimate_time = 0
    return task_id, estimate_time


def looks_like_auth_error(message: str) -> bool:
    lowered = message.lower()
    keywords = ("登录", "认证", "权限", "cookie", "token", "unauthorized", "forbidden")
    return any(keyword in lowered for keyword in keywords)


def wait_for_download_url(
    session: Session,
    app_id: str,
    task_id: int,
    estimate_time: int,
    timeout_seconds: int,
    interval_seconds: float,
) -> str:
    if timeout_seconds <= 0:
        raise ExportError("--timeout 必须大于 0")
    if interval_seconds <= 0:
        raise ExportError("--interval 必须大于 0")

    deadline = time.monotonic() + timeout_seconds
    initial_wait = min(max(estimate_time, 0), 15)
    if initial_wait:
        print(f"任务已创建，预计约 {estimate_time} 秒，正在等待生成……")
        time.sleep(initial_wait)

    attempt = 0
    last_message = "尚未生成下载地址"
    while time.monotonic() < deadline:
        attempt += 1
        try:
            response = session.post(
                DOWNLOAD_URL,
                json={"app_id": app_id, "task_id": task_id},
                headers={
                    "Referer": "https://admin.xiaoe-tech.com/t/basic-platform/downloadCenter",
                    "X-Requested-With": "XMLHttpRequest",
                },
                timeout=(10, 45),
            )
            body = decode_json_response(response, "查询下载任务")
        except ExportError:
            raise
        except requests.RequestException as exc:
            last_message = f"网络错误：{exc}"
            print(f"第 {attempt} 次查询暂未成功：{last_message}")
            time.sleep(interval_seconds)
            continue

        data = body.get("data") or {}
        url = data.get("url") if isinstance(data, dict) else None
        if body.get("code") == 0 and isinstance(url, str) and url.strip():
            return url.strip()

        last_message = str(body.get("msg") or "任务仍在处理中")
        if looks_like_auth_error(last_message):
            raise ExportError(f"查询下载任务失败：{last_message}")

        print(f"第 {attempt} 次查询：{last_message}，继续等待……")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(interval_seconds, remaining))

    raise ExportError(
        f"等待下载地址超时（{timeout_seconds} 秒）。task_id={task_id}，"
        f"最后状态：{last_message}"
    )


def filename_from_response(response: Response, url: str) -> str:
    disposition = response.headers.get("Content-Disposition", "")

    # RFC 5987: filename*=UTF-8''xxx
    match = re.search(r"filename\*\s*=\s*(?:UTF-8'')?([^;]+)", disposition, re.I)
    if match:
        return unquote(match.group(1).strip().strip('"'))

    match = re.search(r'filename\s*=\s*"?([^";]+)"?', disposition, re.I)
    if match:
        return unquote(match.group(1).strip())

    parsed = urlparse(url)
    query_name = parse_qs(parsed.query).get("download_name", [""])[0]
    if query_name:
        return unquote(query_name)

    path_name = Path(unquote(parsed.path)).name
    return path_name or f"xiaoe_users_{datetime.now():%Y%m%d_%H%M%S}.csv"


def sanitize_filename(filename: str) -> str:
    # 同时兼容 Windows 与 macOS/Linux，并阻止路径穿越。
    filename = Path(filename).name.strip().strip(".")
    filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename)
    return filename or f"xiaoe_users_{datetime.now():%Y%m%d_%H%M%S}.csv"


def unique_path(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    for index in range(1, 10_000):
        candidate = directory / f"{stem}_{index}{suffix}"
        if not candidate.exists():
            return candidate
    raise ExportError("无法生成不重名的输出文件名")


def download_file(url: str, output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        with requests.get(
            url,
            stream=True,
            timeout=(15, 180),
            headers={"User-Agent": "Mozilla/5.0"},
        ) as response:
            response.raise_for_status()
            filename = sanitize_filename(filename_from_response(response, url))
            destination = unique_path(output_dir, filename)
            temp_path = destination.with_suffix(destination.suffix + ".part")

            total = int(response.headers.get("Content-Length", "0") or 0)
            downloaded = 0
            with temp_path.open("wb") as file_obj:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    file_obj.write(chunk)
                    downloaded += len(chunk)
                    if total:
                        percent = downloaded * 100 / total
                        print(
                            f"\r下载中：{downloaded / 1024 / 1024:.1f} / "
                            f"{total / 1024 / 1024:.1f} MB ({percent:.1f}%)",
                            end="",
                            flush=True,
                        )
                    else:
                        print(
                            f"\r下载中：{downloaded / 1024 / 1024:.1f} MB",
                            end="",
                            flush=True,
                        )
            print()
            temp_path.replace(destination)
            return destination.resolve()
    except requests.RequestException as exc:
        raise ExportError(f"下载文件失败：{exc}") from exc
    except OSError as exc:
        raise ExportError(f"保存文件失败：{exc}") from exc


def main() -> int:
    args = parse_args()
    try:
        app_id, raw_cookie = obtain_credentials(args)
        start, end = obtain_date_range(args)
        session = build_session(raw_cookie)

        print(f"正在创建导出任务：用户创建时间 {start} 至 {end}")
        task_id, estimate_time = create_export_task(
            session=session,
            start=start,
            end=end,
            module_id=args.module_id,
        )
        print(f"导出任务已创建，task_id={task_id}")

        download_url = wait_for_download_url(
            session=session,
            app_id=app_id,
            task_id=task_id,
            estimate_time=estimate_time,
            timeout_seconds=args.timeout,
            interval_seconds=args.interval,
        )
        print("下载地址已生成，开始下载……")

        saved_path = download_file(download_url, Path(args.output_dir).expanduser())
        print(f"完成：{saved_path}")
        return 0
    except ExportError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n操作已取消。", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
