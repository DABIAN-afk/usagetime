import sqlite3
import os
import sys
from contextlib import contextmanager, closing
from datetime import date, timedelta, datetime
from threading import Lock


def _get_db_path():
    override = os.environ.get('USAGETIME_DATA_DIR')
    if override:
        os.makedirs(override, exist_ok=True)
        return os.path.join(override, 'usage.db')
    if getattr(sys, 'frozen', False):
        appdata = os.environ.get('APPDATA', os.path.expanduser('~'))
        db_dir = os.path.join(appdata, 'UsageTracker')
        os.makedirs(db_dir, exist_ok=True)
        return os.path.join(db_dir, 'usage.db')
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "usage.db")


DB_PATH = _get_db_path()
_lock = Lock()
_settings_cache = {}
_ignored_cache = None

# 内置默认中文名（用户自定义规则优先级更高）
_APP_NAMES = {
    "chrome.exe": "Chrome 浏览器",
    "msedge.exe": "Edge 浏览器",
    "firefox.exe": "Firefox 浏览器",
    "code.exe": "VS Code",
    "code - insiders.exe": "VS Code",
    "codex.exe": "Codex",
    "explorer.exe": "文件资源管理器",
    "wechat.exe": "微信",
    "wechatappex.exe": "微信",
    "weixin.exe": "微信",
    "baidunetdisk.exe": "百度网盘",
    "baidunetdiskunite.exe": "百度网盘",
    "hpeesofde.exe": "Keysight ADS",
    "hpeesofdds.exe": "Keysight ADS",
    "hpeesofsess.exe": "Keysight ADS",
    "qq.exe": "QQ",
    "dingtalk.exe": "钉钉",
    "feishu.exe": "飞书",
    "slack.exe": "Slack",
    "spotify.exe": "Spotify",
    "telegram.exe": "Telegram",
    "notepad.exe": "记事本",
    "notepad++.exe": "Notepad++",
    "photos.exe": "照片",
    "snippingtool.exe": "截图工具",
    "python.exe": "Python",
    "pythonw.exe": "Python",
    "cmd.exe": "命令提示符",
    "windowsterminal.exe": "终端",
    "pwsh.exe": "PowerShell",
    "7zg.exe": "7-Zip",
    "winrar.exe": "WinRAR",
    "gameviewer.exe": "UU远程",
    "anydesk.exe": "AnyDesk",
    "teamviewer.exe": "TeamViewer",
    "steam.exe": "Steam",
    "wegame.exe": "WeGame",
    "tyty.exe": "Tyty",
    "shellexperiencehost.exe": "开始菜单",
    "openwith.exe": "打开方式",
    "searchui.exe": "搜索",
    "textinputhost.exe": "输入法",
    "leagueclientux.exe": "英雄联盟",
}

_APP_NAMES_LOWER = {k.lower(): v for k, v in _APP_NAMES.items()}

# 默认合并规则（会被 DB 中的 app_rules 覆盖）
_DEFAULT_APP_GROUPS = {
    "leagueclientux.exe":     "leagueclientux.exe",
    "league of legends.exe":  "leagueclientux.exe",
    "riotclientux.exe":       "leagueclientux.exe",
    "riotclientservices.exe": "leagueclientux.exe",
    "wechatappex.exe":        "wechat.exe",
    "wechat.exe":             "weixin.exe",
    "weixin.exe":             "weixin.exe",
    "baidunetdiskunite.exe":  "baidunetdisk.exe",
    "baidunetdisk.exe":       "baidunetdisk.exe",
    "hpeesofdds.exe":         "hpeesofde.exe",
    "hpeesofsess.exe":        "hpeesofde.exe",
    "hpeesofde.exe":          "hpeesofde.exe",
    "code - insiders.exe":    "code.exe",
}

# 运行时缓存
_app_groups_cache = None

_PREFERRED_ICON_EXECUTABLES = {
    "hpeesofde.exe": "hpeesofdds.exe",
}


@contextmanager
def _get_conn():
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    global _app_groups_cache, _ignored_cache
    _app_groups_cache = None
    _ignored_cache = None
    _settings_cache.clear()
    with _lock, _get_conn() as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        tables = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        # Backup precedes all writes; the SQLite backup API also includes WAL data.
        if version < 2 and tables and not os.path.exists(DB_PATH + ".pre-v2.bak"):
            with closing(sqlite3.connect(DB_PATH + ".pre-v2.bak")) as backup:
                conn.backup(backup)
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS usage_fragments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                app_name TEXT NOT NULL,
                window_title TEXT,
                exe_path TEXT,
                start_time TEXT NOT NULL,
                end_time TEXT NOT NULL,
                duration_seconds REAL NOT NULL,
                is_idle INTEGER DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_frag_date_app
            ON usage_fragments(date, app_name)
        """)
        # 检查 app_usage 表是否有正确的列
        need_recreate = False
        try:
            cols = conn.execute("PRAGMA table_info(app_usage)").fetchall()
            col_names = {c[1] for c in cols}
            if col_names and ("total_seconds" not in col_names or "session_count" not in col_names):
                need_recreate = True
        except Exception:
            pass

        if need_recreate:
            conn.execute("ALTER TABLE app_usage RENAME TO app_usage_legacy_v1")

        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_usage (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date TEXT NOT NULL,
                app_name TEXT NOT NULL,
                total_seconds REAL NOT NULL DEFAULT 0,
                session_count INTEGER NOT NULL DEFAULT 1,
                UNIQUE(date, app_name)
            )
        """)
        if need_recreate or not conn.execute(
            "SELECT 1 FROM app_usage LIMIT 1"
        ).fetchone():
            conn.execute("""
                INSERT INTO app_usage(date, app_name, total_seconds, session_count)
                SELECT date, LOWER(app_name), SUM(duration_seconds), COUNT(*)
                FROM usage_fragments WHERE is_idle = 0
                GROUP BY date, LOWER(app_name)
                ON CONFLICT(date, app_name) DO UPDATE SET
                    total_seconds=excluded.total_seconds,
                    session_count=excluded.session_count
            """)
            if need_recreate:
                duration_column = next(
                    (c for c in ("total_seconds", "duration_seconds", "duration")
                     if c in col_names), None
                )
                if duration_column and {"date", "app_name"} <= col_names:
                    # Preserve summary-only legacy history when no detail survives.
                    conn.execute(f"""
                        INSERT OR IGNORE INTO app_usage
                            (date, app_name, total_seconds, session_count)
                        SELECT date, LOWER(app_name), SUM({duration_column}), 1
                        FROM app_usage_legacy_v1 GROUP BY date, LOWER(app_name)
                    """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_metadata (
                app_name TEXT NOT NULL, exe_path TEXT NOT NULL,
                last_seen TEXT NOT NULL, PRIMARY KEY(app_name, exe_path)
            )
        """)
        if version < 2:
            conn.execute("""
                INSERT OR REPLACE INTO app_metadata(app_name, exe_path, last_seen)
                SELECT LOWER(app_name), exe_path, MAX(end_time)
                FROM usage_fragments
                WHERE exe_path IS NOT NULL AND TRIM(exe_path) != ''
                GROUP BY LOWER(app_name), exe_path
            """)
            conn.execute("PRAGMA user_version=2")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ignored_apps (
                app_name TEXT PRIMARY KEY
            )
        """)
        # 应用合并/重命名规则表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS app_rules (
                child_name TEXT PRIMARY KEY,
                parent_name TEXT NOT NULL,
                display_name TEXT
            )
        """)
        # 设置表
        conn.execute("""
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
        """)
        # 初始化默认设置
        defaults = {
            "save_window_title": "0",
            "idle_threshold": "300",
            "first_run_done": "0",
            "autostart": "0",
        }
        for k, v in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (k, v),
            )
        # 始终补齐新版本加入的默认规则，已有自定义规则不会被覆盖。
        for child, parent in _DEFAULT_APP_GROUPS.items():
            display = _APP_NAMES_LOWER.get(child) if child != parent else None
            conn.execute(
                "INSERT OR IGNORE INTO app_rules (child_name, parent_name, display_name) VALUES (?, ?, ?)",
                (child, parent, display),
            )
        # 旧版本曾把 WeChatAppEx 映射到 wechat.exe；新版统一到 weixin.exe。
        conn.execute(
            """UPDATE app_rules
               SET parent_name = 'weixin.exe', display_name = ?
               WHERE child_name = 'wechatappex.exe'
                 AND parent_name = 'wechat.exe'""",
            (_APP_NAMES_LOWER["weixin.exe"],),
        )
        # 旧版本可能把统计器自己的窗口计入使用时间，升级时清理这些记录。
        self_apps = ("usagetracker.exe", "usagetime.exe")
        placeholders = ",".join("?" for _ in self_apps)
        conn.execute(
            f"DELETE FROM usage_fragments WHERE LOWER(app_name) IN ({placeholders})",
            self_apps,
        )
        conn.execute(
            f"DELETE FROM app_usage WHERE LOWER(app_name) IN ({placeholders})",
            self_apps,
        )


# ── 设置 ──────────────────────────────────────────────────────

def get_setting(key, default=None):
    if key not in _settings_cache:
        with _get_conn() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key = ?", (key,)
            ).fetchone()
        if row is not None:
            _settings_cache[key] = row["value"]
    return _settings_cache.get(key, default)


def set_setting(key, value):
    with _lock, _get_conn() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
            (key, str(value)),
        )
        _settings_cache[key] = str(value)


def get_all_settings():
    with _get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    return {r["key"]: r["value"] for r in rows}


def is_first_run():
    return get_setting("first_run_done", "0") != "1"


def mark_first_run_done():
    set_setting("first_run_done", "1")


# ── 应用规则 ──────────────────────────────────────────────────

def get_app_rules():
    """返回 {child: parent} 字典，合并内置默认 + DB 自定义。"""
    global _app_groups_cache
    if _app_groups_cache is not None:
        return _app_groups_cache
    rules = dict(_DEFAULT_APP_GROUPS)
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT child_name, parent_name FROM app_rules"
        ).fetchall()
    for r in rows:
        rules[r["child_name"].lower()] = r["parent_name"].lower()
    _app_groups_cache = rules
    return rules


def canonical_app_name(app_name, rules=None, exe_path=""):
    """沿合并规则找到最终应用名，并防止循环规则卡死。"""
    rules = get_app_rules() if rules is None else rules
    current = app_name.lower()
    if (current == "chatgpt.exe" and
            "openai.codex_" in exe_path.lower()):
        current = "codex.exe"
    seen = set()
    while current not in seen:
        seen.add(current)
        parent = rules.get(current, current)
        if parent == current:
            break
        current = parent
    return current


def get_app_rules_with_display():
    """返回 [(child, parent, display_name), ...] 用于 UI 展示。"""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT child_name, parent_name, display_name FROM app_rules ORDER BY parent_name"
        ).fetchall()
    return [(r["child_name"], r["parent_name"], r["display_name"]) for r in rows]


def add_app_rule(child_name, parent_name, display_name=None):
    global _app_groups_cache
    _app_groups_cache = None
    with _lock, _get_conn() as conn:
        conn.execute(
            """INSERT OR REPLACE INTO app_rules (child_name, parent_name, display_name)
               VALUES (?, ?, ?)""",
            (child_name.lower(), parent_name.lower(), display_name),
        )


def remove_app_rule(child_name):
    global _app_groups_cache
    _app_groups_cache = None
    with _lock, _get_conn() as conn:
        conn.execute(
            "DELETE FROM app_rules WHERE child_name = ?",
            (child_name.lower(),),
        )


# ── 崩溃恢复 ──────────────────────────────────────────────────

def get_last_unfinished_fragment():
    """获取最后一次未正常结束的片段（end_time 晚于当前时间前 10 分钟的不算）。
    实际上我们检查最近一条 fragment，如果它的 end_time 距现在超过 poll_interval*2，
    说明程序可能异常退出时丢失了中间片段。返回 (app_name, end_time) 或 None。"""
    with _get_conn() as conn:
        row = conn.execute(
            """SELECT app_name, end_time FROM usage_fragments
               WHERE is_idle = 0
               ORDER BY id DESC LIMIT 1"""
        ).fetchone()
    if row:
        return {"app_name": row["app_name"], "end_time": row["end_time"]}
    return None


# ── 记录 ──────────────────────────────────────────────────────

def record_fragment(app_name, window_title, exe_path, start_iso, end_iso,
                    duration, is_idle=False):
    record_fragments_batch([{
        "app_name": app_name,
        "window_title": window_title,
        "exe_path": exe_path,
        "start_time": start_iso,
        "end_time": end_iso,
        "duration": duration,
        "is_idle": is_idle,
    }])


def _split_fragment_by_day(fragment):
    """按本地午夜拆分片段，保证每日统计归属正确。"""
    try:
        start = datetime.fromisoformat(fragment["start_time"])
        end = datetime.fromisoformat(fragment["end_time"])
    except (KeyError, TypeError, ValueError):
        fallback = dict(fragment)
        fallback["date"] = date.today().isoformat()
        return [fallback]

    if end <= start:
        return []

    parts = []
    cursor = start
    while cursor < end:
        next_midnight = (cursor + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        part_end = min(end, next_midnight)
        part = dict(fragment)
        part["date"] = cursor.date().isoformat()
        part["start_time"] = cursor.isoformat()
        part["end_time"] = part_end.isoformat()
        part["duration"] = (part_end - cursor).total_seconds()
        parts.append(part)
        cursor = part_end
    return parts


def record_fragments_batch(fragments):
    """批量写入片段。fragments 是 list of dict。"""
    if not fragments:
        return
    save_title = get_setting("save_window_title", "0") == "1"
    with _lock, _get_conn() as conn:
        for original in fragments:
            for f in _split_fragment_by_day(original):
                if f["duration"] < 0.001:
                    continue
                title = f.get("window_title") if save_title else None
                fragment_date = f["date"]
                previous = conn.execute(
                    """SELECT app_name, end_time, is_idle FROM usage_fragments
                       WHERE date = ? ORDER BY id DESC LIMIT 1""",
                    (fragment_date,),
                ).fetchone()
                continuous = (
                    previous is not None and not previous["is_idle"]
                    and previous["app_name"] == f["app_name"]
                    and abs((datetime.fromisoformat(f["start_time"])
                             - datetime.fromisoformat(previous["end_time"])
                             ).total_seconds()) <= 0.001
                )
                conn.execute(
                    """INSERT INTO usage_fragments
                       (date, app_name, window_title, exe_path,
                        start_time, end_time, duration_seconds, is_idle)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (fragment_date, f["app_name"], title,
                     f.get("exe_path", ""), f["start_time"], f["end_time"],
                     round(f["duration"], 6), 1 if f.get("is_idle") else 0),
                )
                if f.get("exe_path"):
                    conn.execute(
                        """INSERT INTO app_metadata(app_name, exe_path, last_seen)
                           VALUES (?, ?, ?) ON CONFLICT(app_name, exe_path)
                           DO UPDATE SET last_seen=MAX(last_seen, excluded.last_seen)""",
                        (f["app_name"].lower(), f["exe_path"], f["end_time"]),
                    )
                if not f.get("is_idle"):
                    conn.execute(
                        """INSERT INTO app_usage
                           (date, app_name, total_seconds, session_count)
                           VALUES (?, ?, ?, 1)
                           ON CONFLICT(date, app_name)
                           DO UPDATE SET total_seconds = total_seconds + ?,
                                         session_count = session_count + ?""",
                        (fragment_date, f["app_name"], round(f["duration"], 6),
                         round(f["duration"], 6), 0 if continuous else 1),
                    )


# ── 查询 ──────────────────────────────────────────────────────

def get_display_name(app_name):
    # 优先查 DB 自定义规则的 display_name
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT display_name FROM app_rules WHERE child_name = ? AND display_name IS NOT NULL",
            (app_name.lower(),),
        ).fetchone()
        if row and row["display_name"]:
            return row["display_name"]
        # 查是否被合并到某个 parent
        row2 = conn.execute(
            "SELECT parent_name FROM app_rules WHERE child_name = ?",
            (app_name.lower(),),
        ).fetchone()
        if row2 and row2["parent_name"] != app_name.lower():
            prow = conn.execute(
                "SELECT display_name FROM app_rules WHERE child_name = ? AND display_name IS NOT NULL",
                (row2["parent_name"],),
            ).fetchone()
            if prow and prow["display_name"]:
                return prow["display_name"]

    # 已知应用使用稳定名称，避免 explorer.exe 等通用启动器被快捷方式误认。
    name = _APP_NAMES_LOWER.get(app_name.lower())
    if name:
        return name

    if app_name.lower().endswith(".exe"):
        return app_name[:-4]
    return app_name


_name_cache = {}


def _extract_display_name(app_name):
    if app_name in _name_cache:
        return _name_cache[app_name]
    try:
        import psutil
        import win32api
        rules = get_app_rules()
        aliases = {app_name.lower()}
        for child, parent in rules.items():
            if parent == app_name.lower():
                aliases.add(child)
        for proc in psutil.process_iter(['name', 'exe']):
            try:
                if (proc.info['name'] and
                        proc.info['name'].lower() in aliases and
                        proc.info['exe']):
                    info = win32api.GetFileVersionInfo(
                        proc.info['exe'], "\\VarFileInfo\\Translation")
                    if info:
                        lang, cp = info[0]
                        key = f"\\StringFileInfo\\{lang:04x}{cp:04x}\\FileDescription"
                        desc = win32api.GetFileVersionInfo(proc.info['exe'], key)
                        desc = desc.strip() if desc else ""
                        bad = {"release", "main", "app", "application",
                               "loader", "launcher", "setup", "install"}
                        if desc and len(desc) > 1 and desc.lower() not in bad:
                            _name_cache[app_name] = desc
                            return desc
            except Exception:
                continue
    except Exception:
        pass
    return None


def _get_recent_exe_paths():
    """Bounded metadata lookup; never scan all historical fragments for icons."""
    with _get_conn() as conn:
        rows = conn.execute(
            """SELECT app_name, exe_path, last_seen FROM app_metadata
               ORDER BY last_seen DESC"""
        ).fetchall()
    return [dict(row) for row in rows]


def _preferred_exe_path(app_name, recent_paths, rules):
    candidates = [
        row for row in recent_paths
        if canonical_app_name(
            row["app_name"], rules, row["exe_path"]
        ) == app_name
    ]
    preferred_name = _PREFERRED_ICON_EXECUTABLES.get(app_name)
    if preferred_name:
        for row in candidates:
            if os.path.basename(row["exe_path"]).lower() == preferred_name:
                return row["exe_path"]
    for row in candidates:
        if os.path.basename(row["exe_path"]).lower() == app_name:
            return row["exe_path"]
    return candidates[0]["exe_path"] if candidates else ""


def _merge_rows(rows, recent_paths=None):
    rules = get_app_rules()
    recent_paths = _get_recent_exe_paths() if recent_paths is None else recent_paths
    merged = {}
    for r in rows:
        d = dict(r)
        app = d["app_name"].lower()
        app_paths = [
            path for path in recent_paths
            if path["app_name"] == app
        ]
        latest_path = app_paths[0]["exe_path"] if app_paths else ""
        key = canonical_app_name(app, rules, latest_path)
        if key in merged:
            merged[key]["total_seconds"] += d["total_seconds"]
            if "session_count" in d:
                merged[key]["session_count"] += d["session_count"]
            if "days_used" in d:
                merged[key]["days_used"] = max(merged[key]["days_used"], d["days_used"])
        else:
            merged[key] = {
                "app_name": key,
                "total_seconds": d["total_seconds"],
                "display_name": get_display_name(key),
                "exe_path": _preferred_exe_path(key, recent_paths, rules),
            }
            if "session_count" in d:
                merged[key]["session_count"] = d["session_count"]
            if "days_used" in d:
                merged[key]["days_used"] = d["days_used"]
        if "date" in d:
            merged[key].setdefault("_dates", set()).add(d["date"])
    for item in merged.values():
        if "_dates" in item:
            item["days_used"] = len(item.pop("_dates"))
    return sorted(merged.values(), key=lambda x: x["total_seconds"], reverse=True)


def get_stats(target_date=None):
    if target_date is None:
        target_date = date.today().isoformat()
    with _get_conn() as conn:
        rows = conn.execute(
            """SELECT LOWER(app_name) as app_name,
                      SUM(total_seconds) as total_seconds,
                      SUM(session_count) as session_count
               FROM app_usage
               WHERE date = ?
               GROUP BY LOWER(app_name)
               ORDER BY total_seconds DESC""",
            (target_date,),
        ).fetchall()
    return _merge_rows(rows)


def get_daily_total(target_date=None):
    if target_date is None:
        target_date = date.today().isoformat()
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT COALESCE(SUM(total_seconds), 0) as t FROM app_usage WHERE date = ?",
            (target_date,),
        ).fetchone()
    return row["t"]


def get_available_dates():
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT DISTINCT date FROM app_usage ORDER BY date DESC"
        ).fetchall()
    return [r["date"] for r in rows]


def get_week_stats(start_date=None):
    if start_date is None:
        start_date = date.today().isoformat()
    d = date.fromisoformat(start_date)
    week_start = d - timedelta(days=6)
    with _get_conn() as conn:
        rows = conn.execute(
            """SELECT date, SUM(total_seconds) as total_seconds
               FROM app_usage
               WHERE date >= ? AND date <= ?
               GROUP BY date
               ORDER BY date""",
            (week_start.isoformat(), start_date),
        ).fetchall()
    result = {r["date"]: r["total_seconds"] for r in rows}
    days = []
    for i in range(7):
        dd = week_start + timedelta(days=i)
        ds = dd.isoformat()
        days.append({"date": ds, "total_seconds": result.get(ds, 0)})
    return days


def get_week_app_stats(start_date=None):
    if start_date is None:
        start_date = date.today().isoformat()
    d = date.fromisoformat(start_date)
    week_start = d - timedelta(days=6)
    with _get_conn() as conn:
        rows = conn.execute(
            """SELECT date, LOWER(app_name) as app_name,
                      SUM(total_seconds) as total_seconds
               FROM app_usage
               WHERE date >= ? AND date <= ?
               GROUP BY date, LOWER(app_name)
               ORDER BY total_seconds DESC""",
            (week_start.isoformat(), start_date),
        ).fetchall()
    return _merge_rows(rows)


# ── 时间线 ────────────────────────────────────────────────────

def get_fragments_for_date(target_date=None, include_idle=False):
    """获取某天的所有片段，按时间排序，用于时间线视图。"""
    if target_date is None:
        target_date = date.today().isoformat()
    query = """SELECT app_name, window_title, exe_path,
                      start_time, end_time, duration_seconds, is_idle
               FROM usage_fragments
               WHERE date = ?"""
    params = [target_date]
    if not include_idle:
        query += " AND is_idle = 0"
    query += " ORDER BY start_time"
    with _get_conn() as conn:
        rows = conn.execute(query, params).fetchall()
    rules = get_app_rules()
    result = []
    for row in rows:
        fragment = dict(row)
        fragment["app_name"] = canonical_app_name(
            fragment["app_name"], rules, fragment.get("exe_path", "")
        )
        result.append(fragment)
    return result


# ── 忽略列表 ──────────────────────────────────────────────────

def get_ignored_apps():
    global _ignored_cache
    if _ignored_cache is None:
        with _get_conn() as conn:
            rows = conn.execute("SELECT app_name FROM ignored_apps").fetchall()
        _ignored_cache = frozenset(r["app_name"].lower() for r in rows)
    return _ignored_cache


def add_ignored_app(app_name):
    global _ignored_cache
    with _lock, _get_conn() as conn:
        conn.execute("INSERT OR IGNORE INTO ignored_apps(app_name) VALUES (?)",
                     (app_name.lower(),))
        _ignored_cache = None


def remove_ignored_app(app_name):
    global _ignored_cache
    with _lock, _get_conn() as conn:
        conn.execute("DELETE FROM ignored_apps WHERE app_name = ?",
                     (app_name.lower(),))
        _ignored_cache = None


def get_known_apps():
    with _get_conn() as conn:
        names = [r[0] for r in conn.execute(
            "SELECT app_name FROM app_usage UNION SELECT app_name FROM ignored_apps"
        )]
    rules = get_app_rules()
    # Keep literal ignored aliases visible so every saved exclusion is reversible.
    names = set(canonical_app_name(n, rules) for n in names) | set(get_ignored_apps())
    return sorted(names, key=lambda n: get_display_name(n).casefold())


def get_app_day_details(app_name, target_date=None):
    """Return one app's exact day total and uninterrupted visits, with hourly data.

    Adjacent persistence chunks merge only when they touch and no other app
    intervenes. Gaps (pause, idle, excluded windows) always remain separate.
    """
    target_date = target_date or date.today().isoformat()
    app_name = canonical_app_name(app_name)
    sessions = []
    previous_app = None
    hourly = [0.0] * 24
    for f in get_fragments_for_date(target_date):
        start = datetime.fromisoformat(f["start_time"])
        end = datetime.fromisoformat(f["end_time"])
        if f["app_name"] != app_name:
            previous_app = f["app_name"]
            continue
        if (sessions and previous_app == app_name
                and 0 <= (start - datetime.fromisoformat(
                    sessions[-1]["end_time"])).total_seconds() <= 0.001):
            sessions[-1]["end_time"] = f["end_time"]
            sessions[-1]["duration_seconds"] += f["duration_seconds"]
        else:
            sessions.append({
                "start_time": f["start_time"], "end_time": f["end_time"],
                "duration_seconds": f["duration_seconds"],
            })
        previous_app = app_name
        cur = start
        while cur < end:
            boundary = cur.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            segment_end = min(end, boundary)
            hourly[cur.hour] += (segment_end - cur).total_seconds()
            cur = segment_end
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT app_name, total_seconds FROM app_usage WHERE date = ?",
            (target_date,),
        ).fetchall()
    # Include retained summary-only legacy days while explaining absent intervals.
    total = next(
        (r["total_seconds"] for r in _merge_rows(rows)
         if r["app_name"] == app_name), 0.0
    )
    detail_total = sum(f["duration_seconds"] for f in sessions)
    return {
        "app_name": app_name, "display_name": get_display_name(app_name),
        "date": target_date, "total_seconds": total, "sessions": sessions,
        "hourly": hourly, "detail_seconds": detail_total,
        "missing_detail_seconds": max(0.0, total - detail_total),
    }


# ── 清空数据 ──────────────────────────────────────────────────

def clear_all_data():
    with _lock, _get_conn() as conn:
        conn.execute("DELETE FROM usage_fragments")
        conn.execute("DELETE FROM app_usage")
        conn.execute("DELETE FROM app_metadata")


# ── 格式化 ────────────────────────────────────────────────────

def format_duration(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}秒"
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours > 0:
        return f"{hours}小时{minutes}分钟"
    return f"{minutes}分钟"


def format_duration_short(seconds):
    seconds = int(seconds)
    if seconds < 60:
        return f"{seconds}秒"
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    if hours > 0:
        return f"{hours}小时{minutes}分钟"
    return f"{minutes}分钟"


def get_hourly_stats(target_date=None):
    """获取某天 24 小时的使用统计，返回 [秒数] * 24，每小时上限 3600 秒。"""
    if target_date is None:
        target_date = date.today().isoformat()
    with _get_conn() as conn:
        rows = conn.execute(
            """SELECT start_time, end_time, duration_seconds, is_idle
               FROM usage_fragments
               WHERE date = ? AND is_idle = 0
               ORDER BY start_time""",
            (target_date,),
        ).fetchall()

    hourly = [0.0] * 24
    for r in rows:
        try:
            s = datetime.fromisoformat(r["start_time"])
            e = datetime.fromisoformat(r["end_time"])
        except Exception:
            continue
        # 限制在合理范围内
        if (e - s).total_seconds() > 86400:
            continue
        cur = s
        while cur < e:
            h = cur.hour
            next_hour = cur.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
            seg_end = min(e, next_hour)
            seg_dur = (seg_end - cur).total_seconds()
            if 0 <= h < 24:
                hourly[h] = min(3600, hourly[h] + seg_dur)
            cur = seg_end

    return hourly


def get_week_hourly_stats(end_date=None):
    """获取一周 24 小时的累计使用统计，返回 [秒数] * 24。"""
    if end_date is None:
        end_date = date.today().isoformat()
    end = date.fromisoformat(end_date)
    start = end - timedelta(days=6)
    result = [0.0] * 24
    cur = start
    while cur <= end:
        hourly = get_hourly_stats(cur.isoformat())
        for h in range(24):
            result[h] += hourly[h]
        cur += timedelta(days=1)
    return result


def format_time_short(iso_str):
    """ISO 时间字符串 → HH:MM"""
    try:
        from datetime import datetime
        dt = datetime.fromisoformat(iso_str)
        return dt.strftime("%H:%M")
    except Exception:
        return iso_str
