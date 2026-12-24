from datetime import datetime


SHILL_REASON_NICKNAME_COMMA = "nickname_ends_with_chinese_comma"


def nickname_ends_with_chinese_comma(nickname):
    return str(nickname or "").strip().endswith("，")


def shill_marker_for_user(user):
    nickname = user.get("nickname", "")
    if nickname_ends_with_chinese_comma(nickname):
        return 1, SHILL_REASON_NICKNAME_COMMA
    return 0, ""


def list_shill_users(conn, limit=500):
    return [
        dict(row)
        for row in conn.execute(
            """
            SELECT
              u.user_id,
              u.nickname,
              u.real_name,
              u.mobile,
              u.registered_at,
              u.shill_reason,
              u.shill_marked_at,
              COUNT(DISTINCT b.live_id) AS live_count,
              COALESCE(SUM(b.total_watch_seconds), 0) AS total_watch_seconds,
              CASE
                WHEN COUNT(DISTINCT b.live_id) = 0 THEN 0
                ELSE COALESCE(SUM(b.total_watch_seconds), 0) / COUNT(DISTINCT b.live_id)
              END AS avg_watch_seconds,
              COALESCE(SUM(b.comment_count), 0) AS comment_count
            FROM users u
            LEFT JOIN live_user_behaviors b ON b.user_id = u.user_id
            WHERE u.is_shill = 1
            GROUP BY u.user_id
            ORDER BY live_count ASC, avg_watch_seconds DESC, comment_count DESC
            LIMIT ?
            """,
            (max(1, min(int(limit or 500), 2000)),),
        )
    ]


def list_top_live_count_users(conn, limit=30):
    return [
        dict(row)
        for row in conn.execute(
            """
            SELECT
              u.user_id,
              u.nickname,
              u.real_name,
              u.mobile,
              u.registered_at,
              COUNT(DISTINCT b.live_id) AS live_count,
              COALESCE(SUM(b.total_watch_seconds), 0) AS total_watch_seconds,
              CASE
                WHEN COUNT(DISTINCT b.live_id) = 0 THEN 0
                ELSE COALESCE(SUM(b.total_watch_seconds), 0) / COUNT(DISTINCT b.live_id)
              END AS avg_watch_seconds,
              COALESCE(SUM(b.comment_count), 0) AS comment_count
            FROM users u
            JOIN live_user_behaviors b ON b.user_id = u.user_id
            WHERE COALESCE(u.is_shill, 0) = 0
            GROUP BY u.user_id
            ORDER BY live_count DESC, total_watch_seconds DESC, comment_count DESC
            LIMIT ?
            """,
            (max(1, min(int(limit or 30), 200)),),
        )
    ]


def set_user_shill_status(conn, user_id, is_shill, reason="manual"):
    if is_shill:
        conn.execute(
            """
            UPDATE users
            SET is_shill = 1,
                shill_reason = ?,
                shill_marked_at = ?,
                shill_manual_override = 0,
                updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
            """,
            (reason, datetime.now().strftime("%Y-%m-%d %H:%M:%S"), user_id),
        )
    else:
        conn.execute(
            """
            UPDATE users
            SET is_shill = 0,
                shill_reason = '',
                shill_marked_at = NULL,
                shill_manual_override = 1,
                updated_at = CURRENT_TIMESTAMP
            WHERE user_id = ?
            """,
            (user_id,),
        )
    conn.commit()
    return conn.execute("SELECT changes() AS count").fetchone()["count"]
