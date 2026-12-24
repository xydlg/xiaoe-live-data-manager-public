#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urljoin, urlparse

import requests
from requests import Response


BASE_URL = "https://admin.xiaoe-tech.com"
LIVE_LIST_URL = f"{BASE_URL}/xe.live.bff_b/manage/list/1.0.0"
TASK_LIST_URL = f"{BASE_URL}/xe.basic-platform.dlc.task.list/1.0.0"
CREATE_TASK_URL = f"{BASE_URL}/xe.basic-platform.dlc.oa.task.producer/1.0.0"
TASK_DOWNLOAD_URL = f"{BASE_URL}/xe.basic-platform.dlc.oa.task.download/1.0.0"

DEFAULT_PAGE_SIZE = 10
DEFAULT_TASK_PAGE_SIZE = 10
DEFAULT_REQUEST_TIMEOUT = (10, 60)
DEFAULT_POLL_INTERVAL = 3
DEFAULT_TASK_TIMEOUT = 15 * 60
MAX_PAGES = 1000

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/125.0.0.0 Safari/537.36"
)

EXPORT_COLUMNS = [
    "user_id",
    "wx_nickname",
    "comment_name",
    "user_created_at",
    "user_tags",
    "belong_promoter",
    "belong_promoter_id",
    "belong_promoter_team",
    "belong_promoter_team_id",
    "phone",
    "phone_collect",
    "account_source",
    "real_name",
    "birth",
    "wx_gender",
    "industry",
    "company",
    "job",
    "wx_email",
    "age",
    "address",
    "wx_account",
    "province_city",
    "latest_visited_at",
    "transaction_number",
    "pay_amount",
    "share_user",
    "share_user_id",
    "alive_join_type",
    "alive_join_time",
    "equity_status",
    "his_online_time",
    "his_learn_time",
    "his_learning_time",
    "his_learned_time",
    "first_in_time",
    "last_in_time",
    "enter_num",
    "is_subscribe",
    "is_arrive",
    "comment_num",
    "sign_num",
    "exceptional_price",
    "participate_prize_num",
    "prize_winner_num",
    "total_integral",
    "user_total_price",
    "user_receive_coupon_num",
]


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


def parse_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        timestamp = float(value)
        if timestamp > 10_000_000_000:
            timestamp = timestamp / 1000
        return datetime.fromtimestamp(timestamp)

    text = str(value).strip()
    if not text:
        return None
    if text.isdigit():
        return parse_datetime(int(text))

    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19], fmt)
        except ValueError:
            continue
    return None


def end_of_date(date_text: str) -> datetime:
    return datetime.strptime(date_text, "%Y-%m-%d") + timedelta(days=1) - timedelta(seconds=1)


def first_value(data: dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        value = data.get(key)
        if value not in (None, ""):
            return value
    return ""


def live_title(live: dict[str, Any]) -> str:
    return str(first_value(live, ("title", "resource_name", "name")) or "").strip()


def live_id(live: dict[str, Any]) -> str:
    return str(first_value(live, ("id", "resource_id", "alive_id")) or "").strip()


def live_key(live: dict[str, Any]) -> str:
    return str(first_value(live, ("id", "resource_id", "alive_id", "room_id")) or "").strip()


def live_start_time(live: dict[str, Any]) -> datetime | None:
    return parse_datetime(
        first_value(
            live,
            (
                "zb_start_at",
                "start_at",
                "start_time",
                "alive_start_at",
                "live_start_at",
                "begin_time",
            ),
        )
    )


def safe_filename(value: str, fallback: str = "download") -> str:
    text = (value or "").strip() or fallback
    text = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", text)
    text = re.sub(r"\s+", " ", text)
    text = text.strip(" .")
    return text[:150] or fallback


def unique_path(path: Path) -> Path:
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    parent = path.parent
    for index in range(1, 10_000):
        candidate = parent / f"{stem}_{index}{suffix}"
        if not candidate.exists():
            return candidate
    raise RuntimeError(f"无法生成唯一文件名：{path}")


def deep_find_url(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        if text.startswith(("http://", "https://", "//", "/")):
            return text
        return None
    if isinstance(value, dict):
        for key in (
            "download_url",
            "downloadUrl",
            "file_url",
            "fileUrl",
            "url",
            "href",
            "link",
        ):
            found = deep_find_url(value.get(key))
            if found:
                return found
        for item in value.values():
            found = deep_find_url(item)
            if found:
                return found
    if isinstance(value, list):
        for item in value:
            found = deep_find_url(item)
            if found:
                return found
    return None


def deep_find_task_id(value: Any) -> int | None:
    if isinstance(value, dict):
        for key in ("task_id", "taskId", "id"):
            raw = value.get(key)
            if str(raw or "").isdigit():
                return int(raw)
        for item in value.values():
            found = deep_find_task_id(item)
            if found is not None:
                return found
    if isinstance(value, list):
        for item in value:
            found = deep_find_task_id(item)
            if found is not None:
                return found
    return None


def write_json(data: Any, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as file_obj:
        json.dump(data, file_obj, ensure_ascii=False, indent=2)


@dataclass
class CrawlerOptions:
    app_id: str = ""
    page_size: int = DEFAULT_PAGE_SIZE
    task_page_size: int = DEFAULT_TASK_PAGE_SIZE
    request_timeout: tuple[int, int] = DEFAULT_REQUEST_TIMEOUT
    poll_interval: int = DEFAULT_POLL_INTERVAL
    task_timeout: int = DEFAULT_TASK_TIMEOUT


class XiaoeDataCrawler:
    def __init__(self, cookie: str, options: CrawlerOptions | None = None) -> None:
        self.cookie = normalize_cookie(cookie)
        if not self.cookie:
            raise ValueError("Cookie 不能为空")
        self.options = options or CrawlerOptions()
        if not self.options.app_id:
            self.options.app_id = app_id_from_cookie(self.cookie)

        self.session = requests.Session()
        self.session.headers.update(
            {
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Origin": BASE_URL,
                "User-Agent": USER_AGENT,
            }
        )

    def close(self) -> None:
        self.session.close()

    def headers(
        self,
        *,
        content_type: str,
        referer: str,
        requested_with: bool = False,
        admin_version: bool = False,
    ) -> dict[str, str]:
        headers = {
            "Cookie": self.cookie,
            "Content-Type": content_type,
            "Referer": referer,
        }
        if requested_with:
            headers["X-Requested-With"] = "XMLHttpRequest"
        if admin_version:
            headers["xe-admin-version"] = "2"
        return headers

    @staticmethod
    def json_or_error(response: Response, operation: str) -> dict[str, Any]:
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            snippet = response.text[:800].strip()
            raise RuntimeError(f"{operation}失败：HTTP {response.status_code}\n{snippet}") from exc

        try:
            payload = response.json()
        except ValueError as exc:
            snippet = response.text[:1000].strip()
            raise RuntimeError(f"{operation}未返回 JSON，可能是登录状态失效。\n{snippet}") from exc

        if not isinstance(payload, dict):
            raise RuntimeError(f"{operation}响应格式异常：{payload!r}")

        code = payload.get("code")
        if code not in (None, 0, "0"):
            msg = payload.get("msg") or payload.get("message") or "未知错误"
            raise RuntimeError(f"{operation}失败：code={code}，{msg}")
        return payload

    def fetch_lives(
        self,
        *,
        keyword: str = "",
        start_at: datetime | None = None,
        end_at: datetime | None = None,
        max_pages: int = 1,
    ) -> list[dict[str, Any]]:
        if max_pages < 1:
            raise ValueError("max_pages 必须大于 0")
        if max_pages > MAX_PAGES:
            raise ValueError(f"max_pages 不能超过 {MAX_PAGES}")

        matched: list[dict[str, Any]] = []
        seen: set[str] = set()
        for page in range(1, max_pages + 1):
            body = {
                "search_content": keyword,
                "alive_play_state": -1,
                "alive_type": -1,
                "alive_mode": -1,
                "page": page,
                "state": -1,
                "create_mode": -1,
                "zb_start_at_min": start_at.strftime("%Y-%m-%d %H:%M:%S") if start_at else "",
                "zb_start_at_max": end_at.strftime("%Y-%m-%d %H:%M:%S") if end_at else "",
                "tag_ids": [],
                "order_by": 0,
                "page_size": self.options.page_size,
                "is_get_belong": 1,
                "is_get_belong_list": True,
                "belong_user_ids": [],
                "business_type": 0,
                "is_team_mode": 0,
            }
            print(f"[list] page={page}, keyword={keyword!r}")
            response = self.session.post(
                LIVE_LIST_URL,
                headers=self.headers(
                    content_type="application/octet-stream",
                    referer=f"{BASE_URL}/t/live",
                    admin_version=True,
                ),
                data=json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                timeout=self.options.request_timeout,
            )
            payload = self.json_or_error(response, f"获取第 {page} 页直播列表")
            data = payload.get("data") or {}
            page_items = data.get("live_list") or []
            if not isinstance(page_items, list):
                raise RuntimeError("直播列表响应中的 data.live_list 不是数组")

            added = 0
            for item in page_items:
                if not isinstance(item, dict):
                    continue
                key = live_key(item)
                if not key or key in seen:
                    continue
                title = live_title(item)
                started = live_start_time(item)
                if keyword and keyword not in title:
                    continue
                if start_at and started and started < start_at:
                    continue
                if end_at and started and started > end_at:
                    continue
                seen.add(key)
                matched.append(item)
                added += 1

            print(f"[list] page={page}, returned={len(page_items)}, added={added}, total={len(matched)}")
            if not page_items or len(page_items) < self.options.page_size:
                break
        return matched

    def list_tasks(self) -> list[dict[str, Any]]:
        response = self.session.post(
            TASK_LIST_URL,
            headers=self.headers(
                content_type="application/json;charset=UTF-8",
                referer=f"{BASE_URL}/t/basic-platform/downloadCenter",
                requested_with=True,
            ),
            json={"page_index": 1, "page_size": self.options.task_page_size, "file_name": "", "myself": 1},
            timeout=self.options.request_timeout,
        )
        payload = self.json_or_error(response, "查询导出任务")
        data = payload.get("data") or {}
        result = data.get("result") or []
        if not isinstance(result, list):
            raise RuntimeError("导出任务响应中的 data.result 不是数组")
        return [item for item in result if isinstance(item, dict)]

    def create_export_task(self, live: dict[str, Any]) -> dict[str, Any]:
        resource_id = live_id(live)
        resource_name = live_title(live)
        if not resource_id or not resource_name:
            raise ValueError("直播缺少 id 或 title")

        params = {
            "resource_id": resource_id,
            "sub_alive_id": "",
            "resource_name": resource_name,
            "custom_items": EXPORT_COLUMNS,
            "with_information_collect": False,
            "is_free_resource": False,
            "excel_type": "csv",
            "version": 1.09,
            "his_learn_time_max": -1,
            "his_learn_time_min": -1,
            "his_online_time_max": -1,
            "his_online_time_min": -1,
        }
        body = {
            "module_id": 52,
            "genrate_type": 0,
            "params": json.dumps(params, ensure_ascii=False, separators=(",", ":")),
        }
        response = self.session.post(
            CREATE_TASK_URL,
            headers=self.headers(
                content_type="application/json;charset=UTF-8",
                referer=f"{BASE_URL}/t/live/userlist/{resource_id}",
                requested_with=True,
            ),
            json=body,
            timeout=self.options.request_timeout,
        )
        return self.json_or_error(response, "创建导出任务")

    @staticmethod
    def choose_task(
        tasks: list[dict[str, Any]],
        *,
        task_id: int | None,
        baseline_ids: set[int],
        title: str,
        created_after: datetime,
    ) -> dict[str, Any] | None:
        if task_id is not None:
            for task in tasks:
                try:
                    if int(task.get("task_id")) == task_id:
                        return task
                except (TypeError, ValueError):
                    continue

        candidates: list[tuple[int, dict[str, Any]]] = []
        for task in tasks:
            try:
                current_id = int(task.get("task_id"))
            except (TypeError, ValueError):
                continue

            file_name = str(task.get("file_name") or "")
            created_at = parse_datetime(task.get("created_at"))
            score = 0
            if current_id not in baseline_ids:
                score += 100
            if title and title in file_name:
                score += 50
            if "直播用户列表" in file_name:
                score += 20
            if created_at and created_at >= created_after:
                score += 30
            if str(task.get("module1_text") or "") == "直播管理":
                score += 5
            if score >= 50:
                candidates.append((score, task))

        candidates.sort(
            key=lambda item: (
                item[0],
                parse_datetime(item[1].get("created_at")) or datetime.min,
                int(item[1].get("task_id") or 0),
            ),
            reverse=True,
        )
        return candidates[0][1] if candidates else None

    def wait_until_downloadable(
        self,
        *,
        title: str,
        task_id: int | None,
        baseline_ids: set[int],
        created_after: datetime,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + self.options.task_timeout
        last_status: tuple[Any, ...] | None = None
        while time.monotonic() < deadline:
            tasks = self.list_tasks()
            task = self.choose_task(
                tasks,
                task_id=task_id,
                baseline_ids=baseline_ids,
                title=title,
                created_after=created_after,
            )
            if task:
                task_id = int(task.get("task_id"))
                status = (
                    task_id,
                    task.get("state"),
                    task.get("is_show_down"),
                    task.get("records_num"),
                    task.get("handle_num"),
                    task.get("file_url"),
                )
                if status != last_status:
                    print(
                        "[task] "
                        f"task_id={status[0]}, state={status[1]}, "
                        f"is_show_down={status[2]}, records={status[3]}"
                    )
                    last_status = status
                if task.get("is_cancel") in (1, "1", True):
                    raise RuntimeError("服务端导出任务已取消")
                if task.get("delete_state") in (1, "1", True):
                    raise RuntimeError("服务端导出任务已删除")
                if task.get("is_show_down") in (1, "1", True) or str(task.get("file_url") or "").strip():
                    return task
            time.sleep(self.options.poll_interval)
        raise TimeoutError("等待导出任务完成超时")

    def download_task_file(self, *, app_id: str, task: dict[str, Any], save_dir: Path) -> Path:
        try:
            task_id = int(task.get("task_id"))
        except (TypeError, ValueError) as exc:
            raise RuntimeError("任务记录缺少有效 task_id") from exc

        file_name = safe_filename(str(task.get("file_name") or f"直播用户列表-{task_id}.csv"))
        if not Path(file_name).suffix:
            file_name += ".csv"
        target_path = unique_path(save_dir / file_name)

        existing_url = str(task.get("file_url") or "").strip()
        if existing_url:
            return self.download_from_url(existing_url, target_path)

        response = self.session.post(
            TASK_DOWNLOAD_URL,
            headers=self.headers(
                content_type="application/json;charset=UTF-8",
                referer=f"{BASE_URL}/t/basic-platform/downloadCenter",
                requested_with=True,
            ),
            json={"app_id": app_id, "task_id": task_id},
            stream=True,
            allow_redirects=False,
            timeout=self.options.request_timeout,
        )

        try:
            if 300 <= response.status_code < 400:
                location = response.headers.get("Location")
                if not location:
                    raise RuntimeError("下载接口发生跳转，但未返回 Location")
                return self.download_from_url(urljoin(BASE_URL, location), target_path)

            response.raise_for_status()
            content_type = (response.headers.get("Content-Type") or "").lower()
            content_disposition = (response.headers.get("Content-Disposition") or "").lower()

            is_direct_file = (
                "attachment" in content_disposition
                or "text/csv" in content_type
                or "application/csv" in content_type
                or "application/zip" in content_type
            )
            if is_direct_file:
                return self.save_stream(response, target_path)

            raw = response.content
            stripped = raw.lstrip()
            if "application/octet-stream" in content_type and not stripped.startswith((b"{", b"[")):
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_bytes(raw)
                if not raw:
                    target_path.unlink(missing_ok=True)
                    raise RuntimeError("下载结果为空文件")
                return target_path

            text = raw.decode(response.encoding or "utf-8", errors="replace").strip()
            try:
                payload: Any = json.loads(text)
            except json.JSONDecodeError:
                if text.startswith(("https://", "http://", "//", "/")):
                    payload = text
                else:
                    raise RuntimeError("下载接口未返回文件或可识别下载地址：\n" + text[:1000])

            if isinstance(payload, dict):
                code = payload.get("code")
                if code not in (None, 0, "0"):
                    msg = payload.get("msg") or payload.get("message") or "未知错误"
                    raise RuntimeError(f"获取下载地址失败：code={code}，{msg}")

            download_url = deep_find_url(payload)
            if not download_url:
                raise RuntimeError("下载接口返回成功，但未找到下载 URL")
            return self.download_from_url(download_url, target_path)
        finally:
            response.close()

    def download_from_url(self, url: str, target_path: Path) -> Path:
        url = url.strip()
        if url.startswith("//"):
            url = "https:" + url
        elif url.startswith("/"):
            url = urljoin(BASE_URL, url)

        parsed = urlparse(url)
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "*/*",
            "Referer": f"{BASE_URL}/t/basic-platform/downloadCenter",
        }
        if parsed.hostname == "admin.xiaoe-tech.com":
            headers["Cookie"] = self.cookie
        response = requests.get(
            url,
            headers=headers,
            stream=True,
            allow_redirects=True,
            timeout=self.options.request_timeout,
        )
        try:
            content_type = (response.headers.get("Content-Type") or "").lower()
            if any(bad_type in content_type for bad_type in ("application/json", "text/html", "application/xml")):
                response.raise_for_status()
                raise RuntimeError("文件下载地址返回的不是 CSV 文件：\n" + response.text[:1200])
            return self.save_stream(response, target_path)
        finally:
            response.close()

    @staticmethod
    def save_stream(response: Response, target_path: Path) -> Path:
        response.raise_for_status()
        target_path.parent.mkdir(parents=True, exist_ok=True)
        with target_path.open("wb") as file_obj:
            for chunk in response.iter_content(chunk_size=1024 * 256):
                if chunk:
                    file_obj.write(chunk)
        if target_path.stat().st_size == 0:
            target_path.unlink(missing_ok=True)
            raise RuntimeError("下载结果为空文件")
        return target_path

    def export_live(self, live: dict[str, Any], save_dir: Path, app_id: str = "") -> Path:
        title = live_title(live)
        app_id = app_id or str(live.get("app_id") or "").strip() or self.options.app_id
        if not app_id:
            raise RuntimeError(f"{title} 缺少 app_id，请用 --app-id 指定")

        existing_tasks = self.list_tasks()
        baseline_ids = {
            int(item["task_id"])
            for item in existing_tasks
            if str(item.get("task_id") or "").isdigit()
        }
        created_after = datetime.now() - timedelta(seconds=20)
        create_response = self.create_export_task(live)
        task_id = deep_find_task_id(create_response.get("data"))
        if task_id:
            print(f"[export] task_id={task_id}, title={title}")
        else:
            print(f"[export] task created, title={title}")
        task = self.wait_until_downloadable(
            title=title,
            task_id=task_id,
            baseline_ids=baseline_ids,
            created_after=created_after,
        )
        return self.download_task_file(app_id=app_id, task=task, save_dir=save_dir)


def read_cookie(args: argparse.Namespace) -> str:
    if args.cookie_file:
        return Path(args.cookie_file).read_text(encoding="utf-8").strip()
    return os.getenv("XIAOE_COOKIE", "").strip()


def write_lives_csv(lives: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = ["title", "id", "room_id", "app_id", "zb_start_at", "manual_stop_at", "state"]
    with path.open("w", encoding="utf-8-sig", newline="") as file_obj:
        writer = csv.writer(file_obj)
        writer.writerow(["直播标题", "直播ID", "房间ID", "AppID", "开播时间", "结束时间", "状态"])
        for live in lives:
            writer.writerow([live.get(field, "") for field in fields])


def write_manifest(rows: list[dict[str, Any]], path: Path) -> None:
    fields = [
        "index",
        "status",
        "title",
        "live_id",
        "start_time",
        "app_id",
        "file_path",
        "file_size",
        "error",
        "started_at",
        "finished_at",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as file_obj:
        writer = csv.DictWriter(file_obj, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({field: row.get(field, "") for field in fields})


def build_common_parser(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--cookie-file", default="", help="Cookie 文本文件路径；不传则读取环境变量 XIAOE_COOKIE")
    parser.add_argument("--app-id", default="", help="小鹅通 app_id；不传则尝试从 Cookie 的 with_app_id/appsc 解析")
    parser.add_argument("--keyword", default="", help="直播名称关键词，例如：示例课程")
    parser.add_argument("--start-date", default="", help="开播开始日期，格式 YYYY-MM-DD")
    parser.add_argument("--end-date", default="", help="开播结束日期，格式 YYYY-MM-DD")
    parser.add_argument("--pages", type=int, default=1, help="最多读取直播列表页数，默认 1")
    parser.add_argument("--output-dir", default="downloads", help="输出目录")


def resolve_time_range(args: argparse.Namespace) -> tuple[datetime | None, datetime | None]:
    start_at = datetime.strptime(args.start_date, "%Y-%m-%d") if args.start_date else None
    end_at = end_of_date(args.end_date) if args.end_date else None
    if start_at and end_at and end_at < start_at:
        raise ValueError("end-date 不能早于 start-date")
    return start_at, end_at


def cmd_list(args: argparse.Namespace) -> int:
    cookie = read_cookie(args)
    start_at, end_at = resolve_time_range(args)
    output_dir = Path(args.output_dir)
    crawler = XiaoeDataCrawler(cookie, CrawlerOptions(app_id=args.app_id))
    try:
        lives = crawler.fetch_lives(
            keyword=args.keyword,
            start_at=start_at,
            end_at=end_at,
            max_pages=args.pages,
        )
    finally:
        crawler.close()
    write_json(lives, output_dir / "matched_lives.json")
    write_lives_csv(lives, output_dir / "matched_lives.csv")
    print(f"命中直播：{len(lives)}")
    print(f"输出目录：{output_dir.resolve()}")
    return 0


def cmd_download(args: argparse.Namespace) -> int:
    cookie = read_cookie(args)
    start_at, end_at = resolve_time_range(args)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    crawler = XiaoeDataCrawler(cookie, CrawlerOptions(app_id=args.app_id))
    rows: list[dict[str, Any]] = []
    try:
        lives = crawler.fetch_lives(
            keyword=args.keyword,
            start_at=start_at,
            end_at=end_at,
            max_pages=args.pages,
        )
        write_json(lives, output_dir / "matched_lives.json")
        write_lives_csv(lives, output_dir / "matched_lives.csv")
        print(f"准备导出直播：{len(lives)} 场")

        manifest_path = output_dir / "manifest.csv"
        for index, live in enumerate(lives, 1):
            title = live_title(live)
            started = live_start_time(live)
            row = {
                "index": index,
                "status": "pending",
                "title": title,
                "live_id": live_id(live),
                "start_time": started.strftime("%Y-%m-%d %H:%M:%S") if started else "",
                "app_id": str(live.get("app_id") or args.app_id or crawler.options.app_id),
                "file_path": "",
                "file_size": "",
                "error": "",
                "started_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "finished_at": "",
            }
            rows.append(row)
            write_manifest(rows, manifest_path)
            try:
                print(f"[download] {index}/{len(lives)} {title}")
                saved_path = crawler.export_live(live, output_dir, app_id=row["app_id"])
                row["status"] = "success"
                row["file_path"] = str(saved_path)
                row["file_size"] = saved_path.stat().st_size
            except Exception as exc:
                row["status"] = "failed"
                row["error"] = str(exc)
            finally:
                row["finished_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                write_manifest(rows, manifest_path)
                write_json(rows, output_dir / "manifest.json")
                time.sleep(0.5)
    finally:
        crawler.close()

    summary = {
        "keyword": args.keyword,
        "start_date": args.start_date,
        "end_date": args.end_date,
        "total": len(rows),
        "success": sum(1 for row in rows if row.get("status") == "success"),
        "failed": sum(1 for row in rows if row.get("status") == "failed"),
        "output_dir": str(output_dir.resolve()),
    }
    write_json(summary, output_dir / "summary.json")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["failed"] == 0 else 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="小鹅通直播列表与直播用户数据导出爬虫")
    subparsers = parser.add_subparsers(dest="command", required=True)

    list_parser = subparsers.add_parser("list", help="只拉取直播列表，不创建导出任务")
    build_common_parser(list_parser)
    list_parser.set_defaults(func=cmd_list)

    download_parser = subparsers.add_parser("download", help="拉取直播列表并逐场导出下载用户数据 CSV")
    build_common_parser(download_parser)
    download_parser.set_defaults(func=cmd_download)

    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
