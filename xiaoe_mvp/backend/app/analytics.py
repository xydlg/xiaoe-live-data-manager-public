WATCH_BUCKETS = [
    ("<15分钟", 0, 15),
    ("16-30分钟", 15, 30),
    ("31-45分钟", 30, 45),
    ("46-60分钟", 45, 60),
    ("61-90分钟", 60, 90),
    ("91-120分钟", 90, 120),
    ("121-180分钟", 120, 180),
    (">181分钟", 180, None),
]


def pct(count, total):
    return round(count * 100 / total, 1) if total else 0.0


def watch_bucket(minutes):
    for label, low, high in WATCH_BUCKETS:
        if high is None:
            if minutes > low:
                return label
            continue
        if label == "<15分钟" and minutes < high:
            return label
        if label == "<15分钟":
            continue
        if minutes >= low and minutes <= high:
            return label
    return ">181分钟"


def classify_activity(entered_live_count):
    count = int(entered_live_count or 0)
    if count >= 9:
        return "deal"
    if count >= 5:
        return "core"
    if count >= 2:
        return "nurture"
    if count == 1:
        return "lost"
    return "silent"


def day_start(value):
    if not value:
        return None
    text = str(value).strip()
    return f"{text} 00:00:00" if len(text) == 10 else text


def day_end(value):
    if not value:
        return None
    text = str(value).strip()
    return f"{text} 23:59:59" if len(text) == 10 else text


def user_summary_rows(conn, only_new=True, filters=None):
    filters = filters or {}
    where_parts = []
    where_params = []
    live_parts = []
    live_params = []
    where_parts.append("COALESCE(u.is_shill, 0) = 0")
    if only_new:
        where_parts.append("u.is_new_registered = 1")
    if filters.get("user_start"):
        where_parts.append("u.registered_at >= ?")
        where_params.append(day_start(filters["user_start"]))
    if filters.get("user_end"):
        where_parts.append("u.registered_at <= ?")
        where_params.append(day_end(filters["user_end"]))
    if filters.get("live_start"):
        live_parts.append("l.live_start_at >= ?")
        live_params.append(day_start(filters["live_start"]))
    if filters.get("live_end"):
        live_parts.append("l.live_start_at <= ?")
        live_params.append(day_end(filters["live_end"]))

    live_filter = ""
    if live_parts:
        live_filter = f"AND b.live_id IN (SELECT l.live_id FROM lives l WHERE {' AND '.join(live_parts)})"
    where = f"WHERE {' AND '.join(where_parts)}" if where_parts else ""
    return [
        dict(row)
        for row in conn.execute(
            f"""
            SELECT
              u.user_id,
              u.nickname,
              u.real_name,
              u.mobile,
              u.city,
              u.registered_at,
              u.is_new_registered,
              COUNT(DISTINCT b.live_id) AS entered_live_count,
              COALESCE(SUM(b.stay_seconds), 0) AS total_stay_seconds,
              COALESCE(SUM(b.total_watch_seconds), 0) AS total_watch_seconds,
              COALESCE(SUM(b.live_watch_seconds), 0) AS live_watch_seconds,
              COALESCE(SUM(b.replay_watch_seconds), 0) AS replay_watch_seconds,
              COALESCE(SUM(b.comment_count), 0) AS total_comment_count,
              MIN(b.first_entered_at) AS first_entered_at,
              MAX(b.last_left_at) AS last_seen_at
            FROM users u
            LEFT JOIN live_user_behaviors b ON b.user_id = u.user_id {live_filter}
            {where}
            GROUP BY u.user_id
            ORDER BY entered_live_count DESC, total_watch_seconds DESC
            """,
            live_params + where_params,
        )
    ]


def build_dashboard_summary(conn, filters=None):
    users = user_summary_rows(conn, only_new=True, filters=filters)
    total_new_users = len(users)
    entered_users = [u for u in users if int(u["entered_live_count"] or 0) > 0]
    entered_total = len(entered_users)
    live_counts = [int(u["entered_live_count"] or 0) for u in entered_users]

    total_watch_seconds = sum(int(u["total_watch_seconds"] or 0) for u in entered_users)
    total_stay_seconds = sum(int(u["total_stay_seconds"] or 0) for u in entered_users)
    total_comments = sum(int(u["total_comment_count"] or 0) for u in entered_users)

    funnel_counts = {
        "at_least_1": sum(1 for c in live_counts if c >= 1),
        "at_least_2": sum(1 for c in live_counts if c >= 2),
        "at_least_3": sum(1 for c in live_counts if c >= 3),
        "at_least_5": sum(1 for c in live_counts if c >= 5),
        "at_least_9": sum(1 for c in live_counts if c >= 9),
    }

    segments = {
        "lost": [u for u in entered_users if int(u["entered_live_count"] or 0) == 1],
        "nurture": [u for u in entered_users if 2 <= int(u["entered_live_count"] or 0) <= 4],
        "core": [u for u in entered_users if int(u["entered_live_count"] or 0) >= 5],
        "deal": [u for u in entered_users if int(u["entered_live_count"] or 0) >= 9],
    }

    watch_distribution = []
    for label, _, _ in WATCH_BUCKETS:
        count = sum(
            1
            for u in entered_users
            if watch_bucket(int(u["total_watch_seconds"] or 0) / 60) == label
        )
        watch_distribution.append({"label": label, "count": count, "pct": pct(count, entered_total)})

    comment_bucket_defs = [
        ("0次", lambda c: c == 0),
        ("1次", lambda c: c == 1),
        ("2-5次", lambda c: 2 <= c <= 5),
        ("6-10次", lambda c: 6 <= c <= 10),
        ("11-20次", lambda c: 11 <= c <= 20),
        (">21次", lambda c: c >= 21),
    ]
    comment_distribution = [
        {
            "label": label,
            "count": sum(1 for u in entered_users if pred(int(u["total_comment_count"] or 0))),
            "pct": pct(sum(1 for u in entered_users if pred(int(u["total_comment_count"] or 0))), entered_total),
        }
        for label, pred in comment_bucket_defs
    ]

    heatmap = []
    for bucket in watch_distribution:
        bucket_users = [
            u
            for u in entered_users
            if watch_bucket(int(u["total_watch_seconds"] or 0) / 60) == bucket["label"]
        ]
        base = len(bucket_users)
        cells = []
        pcts = []
        for live_count in range(1, 10):
            count = sum(1 for u in bucket_users if int(u["entered_live_count"] or 0) >= live_count)
            cells.append(count)
            pcts.append(pct(count, base))
        heatmap.append({"label": bucket["label"], "share": pct(base, entered_total), "cells": cells, "pcts": pcts})

    top_users = {}
    for key, rows in segments.items():
        top_users[key] = [
            {
                "user_id": row["user_id"],
                "name": row["nickname"] or row["real_name"] or row["user_id"],
                "entered_live_count": int(row["entered_live_count"] or 0),
                "total_watch_minutes": round(int(row["total_watch_seconds"] or 0) / 60),
                "total_comment_count": int(row["total_comment_count"] or 0),
            }
            for row in sorted(
                rows,
                key=lambda r: (int(r["entered_live_count"] or 0), int(r["total_watch_seconds"] or 0)),
                reverse=True,
            )[:10]
        ]

    return {
        "new_user_total": total_new_users,
        "entered_new_user_total": entered_total,
        "not_entered_new_user_total": total_new_users - entered_total,
        "total_watch_minutes": round(total_watch_seconds / 60),
        "total_stay_minutes": round(total_stay_seconds / 60),
        "total_comments": total_comments,
        "comment_active_users": sum(1 for u in entered_users if int(u["total_comment_count"] or 0) > 0),
        "funnel": {key: {"count": value, "pct": pct(value, entered_total)} for key, value in funnel_counts.items()},
        "segments": {
            key: {"count": len(rows), "pct": pct(len(rows), entered_total)}
            for key, rows in segments.items()
        },
        "watch_distribution": watch_distribution,
        "comment_distribution": comment_distribution,
        "heatmap": heatmap,
        "top_users": top_users,
    }
