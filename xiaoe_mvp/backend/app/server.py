import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from app.analytics import build_dashboard_summary, classify_activity, user_summary_rows
from app.database import backup_database_file, clear_data_tables, connect_db, create_schema, row_to_dict
from app.importers import import_live_behaviors, import_users_csv
from app.seed import seed_demo_data
from app.shills import list_shill_users, list_top_live_count_users, set_user_shill_status
from app.sync import (
    build_credential_status,
    build_sync_status,
    get_sync_job,
    save_credentials,
    start_sync_update,
    test_xiaoe_connection,
)


def json_default(value):
    return str(value)


def make_json(data):
    return json.dumps(data, ensure_ascii=False, default=json_default).encode("utf-8")


def analysis_filters(query):
    return {
        "user_start": query.get("user_start") or "",
        "user_end": query.get("user_end") or "",
        "live_start": query.get("live_start") or "",
        "live_end": query.get("live_end") or "",
    }


class ApiHandler(BaseHTTPRequestHandler):
    server_version = "LiveDataManager/1.0"

    def end_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        super().end_headers()

    def do_OPTIONS(self):
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def handle_request(self, method):
        parsed = urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        query = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
        try:
            if not path.startswith("/api"):
                return self.respond(404, {"error": "not_found", "message": "仅提供 /api 接口"})
            if method == "GET":
                data = self.handle_get(path, query)
            elif method == "POST":
                data = self.handle_post(path, query)
            else:
                return self.respond(405, {"error": "method_not_allowed"})
            return self.respond(200, data)
        except ValueError as exc:
            return self.respond(400, {"error": "bad_request", "message": str(exc)})
        except Exception as exc:
            return self.respond(500, {"error": "internal_error", "message": str(exc)})

    def read_json_body(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length).decode("utf-8")
        return json.loads(raw) if raw else {}

    def respond(self, status, data):
        payload = make_json(data)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def handle_get(self, path, query):
        if path == "/api/health":
            with connect_db() as conn:
                create_schema(conn)
                user_count = conn.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]
            return {"ok": True, "user_count": user_count}
        if path == "/api/dashboard":
            with connect_db() as conn:
                create_schema(conn)
                return build_dashboard_summary(conn, analysis_filters(query))
        if path == "/api/users":
            return self.list_users(query)
        if path.startswith("/api/users/"):
            parts = path.split("/")
            user_id = unquote(parts[3])
            if len(parts) == 4:
                return self.get_user(user_id)
            if len(parts) == 5 and parts[4] == "lives":
                return self.get_user_lives(user_id)
            if len(parts) == 5 and parts[4] == "events":
                return self.get_user_events(user_id, query)
        if path == "/api/lives":
            return self.list_lives(query)
        if path.startswith("/api/lives/"):
            parts = path.split("/")
            live_id = unquote(parts[3])
            if len(parts) == 4:
                return self.get_live(live_id)
            if len(parts) == 5 and parts[4] == "users":
                return self.get_live_users(live_id, query)
        if path == "/api/events":
            return self.list_events(query)
        if path == "/api/shills":
            with connect_db() as conn:
                create_schema(conn)
                return {"items": list_shill_users(conn, query.get("limit", 500))}
        if path == "/api/user-categories/top-live-count":
            with connect_db() as conn:
                create_schema(conn)
                return {"items": list_top_live_count_users(conn, query.get("limit", 30))}
        if path == "/api/import-batches":
            with connect_db() as conn:
                create_schema(conn)
                rows = [dict(row) for row in conn.execute("SELECT * FROM import_batches ORDER BY id DESC LIMIT 50")]
            return {"items": rows}
        if path == "/api/sync/status":
            with connect_db() as conn:
                create_schema(conn)
                return build_sync_status(conn)
        if path == "/api/sync/credentials":
            return build_credential_status()
        if path.startswith("/api/sync/jobs/"):
            job_id = int(path.split("/")[4])
            with connect_db() as conn:
                create_schema(conn)
                job = get_sync_job(conn, job_id)
            if not job:
                raise ValueError("同步任务不存在")
            return {"job": job}
        raise ValueError(f"未知接口: {path}")

    def handle_post(self, path, query):
        body = self.read_json_body()
        with connect_db() as conn:
            create_schema(conn)
            if path == "/api/init":
                return {"ok": True, "message": "database initialized"}
            if path == "/api/seed":
                return seed_demo_data(conn, reset=bool(body.get("reset", False)))
            if path == "/api/import/users":
                source_path = body.get("path") or query.get("path")
                if not source_path:
                    raise ValueError("缺少 path")
                return import_users_csv(conn, source_path)
            if path == "/api/import/live-behaviors":
                source_path = body.get("path") or query.get("path")
                if not source_path:
                    raise ValueError("缺少 path")
                return import_live_behaviors(conn, source_path)
            if path == "/api/database/clear":
                if body.get("confirm") != "CLEAR_DATABASE":
                    raise ValueError("清空数据库需要确认")
                backup_path = backup_database_file()
                result = clear_data_tables(conn)
                result["backup_path"] = backup_path
                return result
            if path == "/api/sync/update":
                return start_sync_update(
                    initial_start_date=body.get("initial_start_date") or "2026-05-01",
                    overlap_days=int(body.get("overlap_days") or 3),
                    pages=int(body.get("pages") or 1000),
                    app_id=body.get("app_id") or "",
                    cookie_file=body.get("cookie_file") or "",
                )
            if path == "/api/sync/credentials":
                return save_credentials(
                    app_id=body.get("app_id") or "",
                    cookie=body.get("cookie") or "",
                )
            if path == "/api/sync/test-connection":
                return test_xiaoe_connection()
            if path.startswith("/api/users/") and path.endswith("/shill"):
                user_id = unquote(path.split("/")[3])
                is_shill = bool(body.get("is_shill", False))
                changed = set_user_shill_status(conn, user_id, is_shill, body.get("reason") or "manual")
                if not changed:
                    raise ValueError("用户不存在")
                return {"ok": True, "user_id": user_id, "is_shill": is_shill}
        raise ValueError(f"未知接口: {path}")

    def list_users(self, query):
        keyword = (query.get("keyword") or "").strip().lower()
        segment = query.get("segment") or "all"
        limit = max(1, min(int(query.get("limit", 50)), 200))
        with connect_db() as conn:
            create_schema(conn)
            rows = user_summary_rows(conn, only_new=False, filters=analysis_filters(query))
        filtered = []
        for row in rows:
            row_segment = classify_activity(row["entered_live_count"])
            haystack = " ".join(
                str(row.get(key) or "")
                for key in ("user_id", "nickname", "real_name", "mobile", "city")
            ).lower()
            if keyword and keyword not in haystack:
                continue
            if segment != "all" and row_segment != segment:
                continue
            row["segment"] = row_segment
            row["total_watch_minutes"] = round(int(row["total_watch_seconds"] or 0) / 60)
            filtered.append(row)
        return {"items": filtered[:limit], "total": len(filtered)}

    def get_user(self, user_id):
        with connect_db() as conn:
            create_schema(conn)
            user = row_to_dict(conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone())
            if not user:
                raise ValueError("用户不存在")
            summary = next((row for row in user_summary_rows(conn, only_new=False) if row["user_id"] == user_id), None)
        return {"user": user, "summary": summary}

    def get_user_lives(self, user_id):
        with connect_db() as conn:
            create_schema(conn)
            rows = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT
                      l.live_id, l.title, l.live_start_at,
                      b.first_entered_at, b.last_left_at, b.enter_count,
                      b.stay_seconds, b.total_watch_seconds, b.live_watch_seconds,
                      b.replay_watch_seconds, b.comment_count
                    FROM live_user_behaviors b
                    JOIN lives l ON l.live_id = b.live_id
                    WHERE b.user_id = ?
                    ORDER BY l.live_start_at
                    """,
                    (user_id,),
                )
            ]
        return {"items": rows, "total": len(rows)}

    def get_user_events(self, user_id, query):
        limit = max(1, min(int(query.get("limit", 100)), 500))
        with connect_db() as conn:
            create_schema(conn)
            rows = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT e.*, l.title AS live_title
                    FROM user_events e
                    LEFT JOIN lives l ON l.live_id = e.live_id
                    WHERE e.user_id = ?
                    ORDER BY COALESCE(e.event_time, e.created_at) DESC
                    LIMIT ?
                    """,
                    (user_id, limit),
                )
            ]
        return {"items": rows, "total": len(rows)}

    def list_lives(self, query):
        limit = max(1, min(int(query.get("limit", 100)), 300))
        filters = analysis_filters(query)
        where_parts = []
        params = []
        if filters.get("live_start"):
            where_parts.append("l.live_start_at >= ?")
            params.append(f"{filters['live_start']} 00:00:00" if len(filters["live_start"]) == 10 else filters["live_start"])
        if filters.get("live_end"):
            where_parts.append("l.live_start_at <= ?")
            params.append(f"{filters['live_end']} 23:59:59" if len(filters["live_end"]) == 10 else filters["live_end"])
        where = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
        with connect_db() as conn:
            rows = [
                dict(row)
                for row in conn.execute(
                    f"""
                    SELECT
                      l.live_id, l.title, l.live_start_at, l.live_end_at, l.source_file,
                      COUNT(DISTINCT b.user_id) AS user_count,
                      COALESCE(SUM(b.total_watch_seconds), 0) AS total_watch_seconds,
                      COALESCE(SUM(b.comment_count), 0) AS comment_count,
                      ROUND(COALESCE(AVG(NULLIF(b.total_watch_seconds, 0)), 0) / 60, 1) AS avg_watch_minutes
                    FROM lives l
                    LEFT JOIN live_user_behaviors b
                      ON b.live_id = l.live_id
                     AND b.user_id IN (
                       SELECT user_id FROM users WHERE COALESCE(is_shill, 0) = 0
                     )
                    {where}
                    GROUP BY l.live_id
                    ORDER BY l.live_start_at DESC, l.created_at DESC
                    LIMIT ?
                    """,
                    (*params, limit),
                )
            ]
        return {"items": rows, "total": len(rows)}

    def get_live(self, live_id):
        with connect_db() as conn:
            create_schema(conn)
            live = row_to_dict(conn.execute("SELECT * FROM lives WHERE live_id = ?", (live_id,)).fetchone())
            if not live:
                raise ValueError("直播不存在")
        return {"live": live}

    def get_live_users(self, live_id, query):
        limit = max(1, min(int(query.get("limit", 100)), 500))
        with connect_db() as conn:
            create_schema(conn)
            rows = [
                dict(row)
                for row in conn.execute(
                    """
                    SELECT
                      u.user_id, u.nickname, u.real_name, u.mobile,
                      b.total_watch_seconds, b.stay_seconds, b.comment_count, b.enter_count
                    FROM live_user_behaviors b
                    JOIN users u ON u.user_id = b.user_id
                    WHERE b.live_id = ?
                      AND COALESCE(u.is_shill, 0) = 0
                    ORDER BY b.total_watch_seconds DESC
                    LIMIT ?
                    """,
                    (live_id, limit),
                )
            ]
        return {"items": rows, "total": len(rows)}

    def list_events(self, query):
        event_type = query.get("type")
        limit = max(1, min(int(query.get("limit", 100)), 500))
        sql = """
            SELECT e.*, u.nickname, l.title AS live_title
            FROM user_events e
            LEFT JOIN users u ON u.user_id = e.user_id
            LEFT JOIN lives l ON l.live_id = e.live_id
        """
        params = []
        if event_type:
            sql += " WHERE e.event_type = ? AND COALESCE(u.is_shill, 0) = 0"
            params.append(event_type)
        else:
            sql += " WHERE COALESCE(u.is_shill, 0) = 0"
        sql += " ORDER BY COALESCE(e.event_time, e.created_at) DESC LIMIT ?"
        params.append(limit)
        with connect_db() as conn:
            create_schema(conn)
            rows = [dict(row) for row in conn.execute(sql, params)]
        return {"items": rows, "total": len(rows)}


def run_server(host="127.0.0.1", port=8000):
    with connect_db() as conn:
        create_schema(conn)
    server = ThreadingHTTPServer((host, port), ApiHandler)
    print(f"Live data API running at http://{host}:{port}")
    server.serve_forever()
