from datetime import datetime, timedelta

from app.importers import upsert_user


def seed_demo_data(conn, reset=False):
    if reset:
        conn.executescript(
            """
            DELETE FROM user_events;
            DELETE FROM live_user_behaviors;
            DELETE FROM lives;
            DELETE FROM users;
            DELETE FROM import_batches;
            """
        )

    existing = conn.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"]
    if existing and not reset:
        return {"skipped": True, "reason": "database already has data", "users": existing}

    start = datetime(2026, 5, 4, 19, 30)
    lives = []
    for index in range(1, 10):
        live_id = f"demo_live_{index:02d}"
        live_at = start + timedelta(days=index * 5)
        lives.append((live_id, f"示例课程直播第{index}场", live_at.strftime("%Y-%m-%d %H:%M:%S")))
        conn.execute(
            """
            INSERT INTO lives (live_id, title, live_start_at, source_file)
            VALUES (?, ?, ?, 'demo')
            ON CONFLICT(live_id) DO NOTHING
            """,
            (live_id, f"示例课程直播第{index}场", live_at.strftime("%Y-%m-%d %H:%M:%S")),
        )

    users = []
    for index in range(1, 121):
        user_id = f"demo_user_{index:04d}"
        nickname = f"用户{index:03d}"
        registered_at = (datetime(2026, 5, 1) + timedelta(days=index % 54)).strftime("%Y-%m-%d %H:%M:%S")
        upsert_user(
            conn,
            {
                "user_id": user_id,
                "nickname": nickname,
                "registered_at": registered_at,
                "city": "杭州" if index % 3 == 0 else "上海" if index % 3 == 1 else "北京",
                "promoter_name": "默认推广员",
                "is_new_registered": 1,
            },
        )
        users.append(user_id)

    for index, user_id in enumerate(users, start=1):
        if index <= 40:
            listen_count = 1
        elif index <= 78:
            listen_count = 2 + (index % 3)
        elif index <= 105:
            listen_count = 5 + (index % 4)
        else:
            listen_count = 9

        for live_index in range(1, listen_count + 1):
            live_id, _, live_at = lives[live_index - 1]
            total_watch_seconds = (8 + (index * live_index) % 210) * 60
            stay_seconds = total_watch_seconds + ((index + live_index) % 35) * 60
            live_watch_seconds = int(total_watch_seconds * 0.68)
            replay_watch_seconds = total_watch_seconds - live_watch_seconds
            comment_count = 0 if index % 4 == 0 else (index + live_index) % 12
            conn.execute(
                """
                INSERT INTO live_user_behaviors (
                  live_id, user_id, first_entered_at, last_left_at, enter_count,
                  stay_seconds, total_watch_seconds, live_watch_seconds,
                  replay_watch_seconds, comment_count
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(live_id, user_id) DO UPDATE SET
                  stay_seconds = excluded.stay_seconds,
                  total_watch_seconds = excluded.total_watch_seconds,
                  live_watch_seconds = excluded.live_watch_seconds,
                  replay_watch_seconds = excluded.replay_watch_seconds,
                  comment_count = excluded.comment_count
                """,
                (
                    live_id,
                    user_id,
                    live_at,
                    live_at,
                    1,
                    stay_seconds,
                    total_watch_seconds,
                    live_watch_seconds,
                    replay_watch_seconds,
                    comment_count,
                ),
            )
            conn.execute(
                """
                INSERT INTO user_events (
                  live_id, user_id, event_type, event_name, event_time, value, source_field
                ) VALUES (?, ?, 'watch_total', '累计观看', ?, ?, '累计观看时长(秒)')
                """,
                (live_id, user_id, live_at, total_watch_seconds),
            )
            if comment_count:
                conn.execute(
                    """
                    INSERT INTO user_events (
                      live_id, user_id, event_type, event_name, event_time, value, source_field
                    ) VALUES (?, ?, 'comment', '评论', ?, ?, '评论次数')
                    """,
                    (live_id, user_id, live_at, comment_count),
                )

    conn.execute(
        """
        INSERT INTO import_batches (source_type, source_path, row_count, notes)
        VALUES ('demo_seed', 'internal', ?, '系统示例数据')
        """,
        (len(users),),
    )
    conn.commit()
    return {"skipped": False, "users": len(users), "lives": len(lives)}
