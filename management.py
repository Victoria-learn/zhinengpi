"""督导看板与系统管理。两个入口各自登录。"""

from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import secrets
import sqlite3

from flask import Flask, Response, redirect, render_template, request, session, url_for
import collection_board


ROLES = {"supervisor": "督导／系主任", "admin": "系统管理员"}
MIB = 1024 * 1024


def initialize(db):
    db.execute("INSERT OR IGNORE INTO settings VALUES ('quota_mb','500')")
    db.execute("INSERT OR IGNORE INTO settings VALUES ('course_goals','[]')")
    db.execute("""CREATE TABLE IF NOT EXISTS operation_log (
        id INTEGER PRIMARY KEY, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT NOT NULL,
        created TEXT DEFAULT (datetime('now','localtime')))""")
    db.execute("""CREATE TABLE IF NOT EXISTS grading_errors (
        report_id INTEGER PRIMARY KEY, reason TEXT NOT NULL)""")


def log(db, actor, action, detail=""):
    db.execute("INSERT INTO operation_log(actor,action,detail) VALUES(?,?,?)", (actor, action, detail))


def storage(db):
    used = db.execute("SELECT COALESCE(SUM(length(CAST(text AS BLOB))),0) FROM reports").fetchone()[0]
    limit = int(db.execute("SELECT value FROM settings WHERE name='quota_mb'").fetchone()[0])
    return used, limit


def goals(db):
    return json.loads(db.execute("SELECT value FROM settings WHERE name='course_goals'").fetchone()[0])


def overview(db):
    roster = collection_board.roster_state(db)
    latest = {s["reportId"] for s in roster["students"] if s["reportId"]}
    objectives = goals(db)
    scores = defaultdict(list)
    completed = 0
    total = 0
    for row in db.execute("SELECT id,result FROM reports"):
        total += 1
        if row["result"]:
            completed += 1
            if row["id"] in latest:
                for key, value in json.loads(row["result"]).get("goalScores", {}).items():
                    scores[key].append(value)
    attainment = [(key, len(scores[key]), round(sum(scores[key])/len(scores[key]),1) if scores[key] else None)
                  for key in objectives]
    issues = [(r["title"], r["student"], "未匹配班级名单") for r in roster["unmatched"]]
    issues.extend(db.execute("""SELECT r.title,r.student,e.reason FROM grading_errors e
        JOIN reports r ON r.id=e.report_id ORDER BY r.id DESC"""))
    return dict(class_name=roster["className"], total=total, completed=completed,
                attainment=attainment, issues=issues)


def create_app(role, database, passwords):
    app = Flask("role_" + role, template_folder=str(Path(__file__).parent / "templates"), static_folder=None)
    app.secret_key = secrets.token_bytes(32)
    app.config.update(SESSION_COOKIE_NAME=role + "_session", SESSION_COOKIE_PATH="/" + role,
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=8), SESSION_COOKIE_SAMESITE="Lax",
                      TRUSTED_HOSTS=["localhost", "127.0.0.1", "[::1]"])
    title = ROLES[role]

    @app.before_request
    def check_login():
        if request.endpoint and request.endpoint != "login" and not session.get("logged_in"):
            return redirect(url_for("login"))

    @app.after_request
    def no_cache(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.route("/login", methods=["GET","POST"])
    def login():
        error = ""
        if request.method == "POST":
            if request.form.get("username") == role and request.form.get("password") == passwords[role]:
                session.clear()
                session["logged_in"] = True
                session.permanent = True
                with database() as db:
                    log(db, title, "登录")
                return redirect(url_for("home"))
            error = "账号或密码有误。"
        return render_template("management.html", title=title, login=True, error=error)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.get("/")
    def home():
        with database() as db:
            if role == "supervisor":
                return render_template("management.html", title=title, **overview(db))
            used, limit = storage(db)
            page = max(request.args.get("page", 1, type=int), 1)
            events = db.execute("SELECT * FROM operation_log ORDER BY id DESC LIMIT 31 OFFSET ?",
                                ((page-1)*30,)).fetchall()
            return render_template("management.html", title=title, admin=True, used=used, limit=limit,
                                   events=events[:30], page=page, more=len(events)>30,
                                   notice=session.pop("notice", ""))

    if role == "admin":
        @app.post("/quota")
        def quota():
            limit = request.form.get("limit", type=int)
            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                used, previous = storage(db)
                if not limit or limit < 1 or limit * MIB < used:
                    session["notice"] = "容量须为正整数，且能容纳当前全部报告正文。"
                else:
                    db.execute("UPDATE settings SET value=? WHERE name='quota_mb'", (str(limit),))
                    log(db, title, "分配报告容量", f"{previous} → {limit} MiB")
                    session["notice"] = "已保存报告容量。"
            return redirect(url_for("home"))

        @app.post("/backup")
        def backup():
            with TemporaryDirectory() as folder:
                dest = Path(folder) / "backup.sqlite3"
                with database() as db:
                    target = sqlite3.connect(dest)
                    try:
                        db.backup(target)
                    finally:
                        target.close()
                    contents = dest.read_bytes()
                    log(db, title, "生成数据库备份")
            name = datetime.now().strftime("zhixun-%Y%m%d-%H%M%S.sqlite3")
            return Response(contents, mimetype="application/octet-stream",
                            headers={"Content-Disposition": f'attachment; filename="{name}"'})

    return app
