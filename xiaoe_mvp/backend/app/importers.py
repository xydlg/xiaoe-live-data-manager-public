import csv
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from app.shills import shill_marker_for_user


def clean(value):
    if value is None:
        return ""
    return str(value).replace("\ufeff", "").replace("\t", "").strip()


def parse_int(value):
    text = clean(value).replace(",", "")
    if text in ("", "-", "--", "暂不支持筛选"):
        return 0
    try:
        return int(float(text))
    except ValueError:
        return 0


def parse_dt(value):
    text = clean(value)
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass
    return text


def get_first(row, *names):
    for name in names:
        if name in row and clean(row[name]):
            return row[name]
    return ""


def read_csv_rows(path):
    encodings = ("utf-8-sig", "utf-8", "gb18030")
    last_error = None
    for encoding in encodings:
        try:
            with open(path, "r", encoding=encoding, newline="") as handle:
                reader = csv.DictReader(handle)
                return [{clean(k): clean(v) for k, v in row.items()} for row in reader]
        except UnicodeDecodeError as exc:
            last_error = exc
    raise ValueError(f"无法识别 CSV 编码: {path}") from last_error


def create_batch(conn, source_type, source_path, row_count, notes=None):
    cur = conn.execute(
        """
        INSERT INTO import_batches (source_type, source_path, row_count, notes)
        VALUES (?, ?, ?, ?)
        """,
        (source_type, str(source_path), row_count, notes),
    )
    return cur.lastrowid


def upsert_user(conn, user):
    is_shill, shill_reason = shill_marker_for_user(user)
    conn.execute(
        """
        INSERT INTO users (
          user_id, nickname, real_name, mobile, city, region,
          registered_at, promoter_name, is_new_registered,
          is_shill, shill_reason, shill_marked_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CASE WHEN ? = 1 THEN CURRENT_TIMESTAMP ELSE NULL END)
        ON CONFLICT(user_id) DO UPDATE SET
          nickname = COALESCE(NULLIF(excluded.nickname, ''), users.nickname),
          real_name = COALESCE(NULLIF(excluded.real_name, ''), users.real_name),
          mobile = COALESCE(NULLIF(excluded.mobile, ''), users.mobile),
          city = COALESCE(NULLIF(excluded.city, ''), users.city),
          region = COALESCE(NULLIF(excluded.region, ''), users.region),
          registered_at = COALESCE(NULLIF(excluded.registered_at, ''), users.registered_at),
          promoter_name = COALESCE(NULLIF(excluded.promoter_name, ''), users.promoter_name),
          is_new_registered = CASE WHEN excluded.is_new_registered = 1 THEN 1 ELSE users.is_new_registered END,
          is_shill = CASE
            WHEN users.shill_manual_override = 1 THEN users.is_shill
            WHEN excluded.is_shill = 1 THEN 1
            ELSE users.is_shill
          END,
          shill_reason = CASE
            WHEN users.shill_manual_override = 1 THEN users.shill_reason
            WHEN excluded.is_shill = 1 THEN excluded.shill_reason
            ELSE users.shill_reason
          END,
          shill_marked_at = CASE
            WHEN users.shill_manual_override = 1 THEN users.shill_marked_at
            WHEN excluded.is_shill = 1 THEN COALESCE(users.shill_marked_at, CURRENT_TIMESTAMP)
            ELSE users.shill_marked_at
          END,
          updated_at = CURRENT_TIMESTAMP
        """,
        (
            user["user_id"],
            user.get("nickname", ""),
            user.get("real_name", ""),
            user.get("mobile", ""),
            user.get("city", ""),
            user.get("region", ""),
            user.get("registered_at"),
            user.get("promoter_name", ""),
            int(user.get("is_new_registered", 0)),
            is_shill,
            shill_reason,
            is_shill,
        ),
    )


def import_users_csv(conn, path):
    path = Path(path)
    rows = read_csv_rows(path)
    imported = 0
    for row in rows:
        user_id = clean(get_first(row, "用户ID", "用户id", "UID", "uid", "user_id"))
        if not user_id:
            continue
        upsert_user(
            conn,
            {
                "user_id": user_id,
                "nickname": get_first(row, "昵称", "用户昵称", "用户昵称/备注"),
                "real_name": get_first(row, "姓名", "真实姓名"),
                "mobile": get_first(row, "账户绑定手机号", "手机号", "最近采集手机号"),
                "city": get_first(row, "城市"),
                "region": get_first(row, "地区", "省份"),
                "registered_at": parse_dt(get_first(row, "注册时间", "注册日期")),
                "promoter_name": get_first(row, "所属推广员", "推广员"),
                "is_new_registered": 1,
            },
        )
        imported += 1
    create_batch(conn, "new_users_csv", path, imported)
    conn.commit()
    return {"source": str(path), "imported": imported}


def file_live_id(path):
    digest = hashlib.md5(str(path).encode("utf-8")).hexdigest()[:12]
    return f"live_{digest}"


def metadata_csv_name(path):
    return Path(path).name.lower() in {"manifest.csv", "matched_lives.csv"}


def path_lookup_keys(path):
    path = Path(path)
    keys = {str(path), path.name}
    try:
        keys.add(str(path.resolve()))
    except OSError:
        pass
    return keys


def load_manifest_metadata(source):
    source = Path(source)
    manifest_path = source / "manifest.csv" if source.is_dir() else source.parent / "manifest.csv"
    if not manifest_path.exists():
        return {}
    metadata = {}
    for row in read_csv_rows(manifest_path):
        file_path = clean(get_first(row, "file_path"))
        if not file_path:
            continue
        item = {
            "live_id": clean(get_first(row, "live_id")),
            "title": clean(get_first(row, "title")),
            "start_time": clean(get_first(row, "start_time")),
        }
        for key in path_lookup_keys(file_path):
            metadata[key] = item
    return metadata


def metadata_for_path(metadata, path):
    for key in path_lookup_keys(path):
        if key in metadata:
            return metadata[key]
    return {}


def infer_datetime_from_name(name):
    match = re.search(r"(20\d{2})[-_](\d{2})[-_](\d{2})[_\s-](\d{2})[-_:](\d{2})(?:[-_:](\d{2}))?", name)
    if not match:
        return None
    year, month, day, hour, minute, second = match.groups()
    second = second or "00"
    return f"{year}-{month}-{day} {hour}:{minute}:{second}"


def import_live_behavior_file(conn, path, metadata=None):
    path = Path(path)
    rows = read_csv_rows(path)
    metadata = metadata or {}
    live_id = clean(metadata.get("live_id")) or file_live_id(path)
    sample = rows[0] if rows else {}
    title = clean(metadata.get("title")) or clean(get_first(sample, "直播标题", "直播间标题", "直播名称")) or path.stem
    live_start_at = parse_dt(metadata.get("start_time")) or parse_dt(get_first(sample, "直播开始时间", "开播时间", "直播时间")) or infer_datetime_from_name(path.name)
    live_end_at = parse_dt(get_first(sample, "直播结束时间", "下播时间"))

    conn.execute(
        """
        INSERT INTO lives (live_id, title, live_start_at, live_end_at, source_file)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(live_id) DO UPDATE SET
          title = excluded.title,
          live_start_at = COALESCE(excluded.live_start_at, lives.live_start_at),
          live_end_at = COALESCE(excluded.live_end_at, lives.live_end_at),
          source_file = excluded.source_file
        """,
        (live_id, title, live_start_at, live_end_at, str(path)),
    )

    imported = 0
    for row in rows:
        user_id = clean(get_first(row, "用户ID", "用户id", "UID", "uid", "user_id"))
        if not user_id:
            continue
        upsert_user(
            conn,
            {
                "user_id": user_id,
                "nickname": get_first(row, "用户昵称", "昵称", "用户昵称/备注"),
                "real_name": get_first(row, "姓名", "真实姓名"),
                "mobile": get_first(row, "手机号", "账户绑定手机号", "最近采集手机号"),
                "city": get_first(row, "城市"),
                "region": get_first(row, "地区"),
                "registered_at": parse_dt(get_first(row, "注册时间", "注册日期")),
                "is_new_registered": 0,
            },
        )
        stay_seconds = parse_int(get_first(row, "直播间停留时长(秒)", "停留时长(秒)", "停留秒数"))
        total_watch_seconds = parse_int(get_first(row, "累计观看时长(秒)", "累计观看秒数", "观看时长(秒)"))
        live_watch_seconds = parse_int(get_first(row, "直播观看时长(秒)", "直播观看秒数"))
        replay_watch_seconds = parse_int(get_first(row, "回放观看时长(秒)", "回放观看秒数"))
        comment_count = parse_int(get_first(row, "评论次数", "评论条数", "评论数"))
        enter_count = parse_int(get_first(row, "进入直播间次数", "进房次数"))
        raw_json = json.dumps(row, ensure_ascii=False)

        conn.execute(
            """
            INSERT INTO live_user_behaviors (
              live_id, user_id, first_entered_at, last_left_at, enter_count,
              stay_seconds, total_watch_seconds, live_watch_seconds,
              replay_watch_seconds, comment_count, share_count, like_count, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(live_id, user_id) DO UPDATE SET
              first_entered_at = excluded.first_entered_at,
              last_left_at = excluded.last_left_at,
              enter_count = excluded.enter_count,
              stay_seconds = excluded.stay_seconds,
              total_watch_seconds = excluded.total_watch_seconds,
              live_watch_seconds = excluded.live_watch_seconds,
              replay_watch_seconds = excluded.replay_watch_seconds,
              comment_count = excluded.comment_count,
              share_count = excluded.share_count,
              like_count = excluded.like_count,
              raw_json = excluded.raw_json,
              updated_at = CURRENT_TIMESTAMP
            """,
            (
                live_id,
                user_id,
                parse_dt(get_first(row, "首次进入直播间时间", "进入时间", "首次观看时间")),
                parse_dt(get_first(row, "最后离开直播间时间", "离开时间", "最后观看时间")),
                enter_count,
                stay_seconds,
                total_watch_seconds,
                live_watch_seconds,
                replay_watch_seconds,
                comment_count,
                parse_int(get_first(row, "分享次数")),
                parse_int(get_first(row, "点赞次数", "点赞数")),
                raw_json,
            ),
        )
        event_time = parse_dt(get_first(row, "首次进入直播间时间", "进入时间", "首次观看时间")) or live_start_at
        events = [
            ("live_enter", "进入直播间", event_time, enter_count, "进入直播间次数"),
            ("live_stay", "直播间停留", event_time, stay_seconds, "直播间停留时长(秒)"),
            ("watch_total", "累计观看", event_time, total_watch_seconds, "累计观看时长(秒)"),
            ("comment", "评论", event_time, comment_count, "评论次数"),
        ]
        for event_type, event_name, event_time_value, value, source_field in events:
            if value <= 0 and event_type != "live_enter":
                continue
            conn.execute(
                """
                INSERT INTO user_events (
                  live_id, user_id, event_type, event_name, event_time,
                  value, source_field, raw_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (live_id, user_id, event_type, event_name, event_time_value, value, source_field, raw_json),
            )
        imported += 1
    create_batch(conn, "live_behavior_csv", path, imported, notes=title)
    return {"source": str(path), "live_id": live_id, "title": title, "imported": imported}


def import_live_behaviors(conn, source_path):
    source = Path(source_path)
    files = sorted(source.glob("*.csv")) if source.is_dir() else [source]
    metadata = load_manifest_metadata(source)
    results = [
        import_live_behavior_file(conn, path, metadata_for_path(metadata, path))
        for path in files
        if path.exists() and not metadata_csv_name(path)
    ]
    conn.commit()
    return {"source": str(source), "files": len(results), "imported": sum(r["imported"] for r in results), "items": results}
