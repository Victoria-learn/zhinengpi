"""智训批教学服务。运行 python server.py --open。"""

import argparse
import json
import os
import re
import sqlite3
import secrets
import threading
import webbrowser
from contextlib import contextmanager
from datetime import timedelta
from flask import Flask, Response, jsonify, request, send_from_directory, session
from waitress import create_server
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
import release_data
import analytics
import management
import collection_board
from course_pdf import annotated_pdf
from local_credential import convert_key
from report_imports import extract_text


ROOT = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("GRADE_DB") or ROOT / "data" / "reports.sqlite3")
saved_key = ""
staff_passwords = {}
class UserError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@contextmanager
def database():
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    try:
        with db:
            yield db
    finally:
        db.close()


def initialize():
    global saved_key
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS reports (
            id INTEGER PRIMARY KEY, title TEXT, student TEXT, studentNo TEXT,
            text TEXT, sample INTEGER DEFAULT 0, result TEXT
        )""")
        db.execute("CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT)")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(reports)")}
        for name in ("course", "className", "originalResult", "submissionId"):
            if name not in columns:
                db.execute(f"ALTER TABLE reports ADD COLUMN {name} TEXT")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS report_submission ON reports(submissionId)")
        db.execute("""CREATE TABLE IF NOT EXISTS reviews (id INTEGER PRIMARY KEY, reportId INTEGER,
                    action TEXT, score INTEGER, comment TEXT, changedAt TEXT DEFAULT (datetime('now','localtime')))""")
        collection_board.initialize(db)
        analytics.initialize(db)
        protected = db.execute("SELECT value FROM settings WHERE name='local_key'").fetchone()
        if protected:
            try:
                saved_key = convert_key(protected[0], encrypt=False)
                if not protected[0].startswith("machine:"):
                    db.execute("UPDATE settings SET value=? WHERE name='local_key'", (convert_key(saved_key,encrypt=True),))
            except ValueError:
                saved_key = ""
        release_data.initialize_clean(db)
        db.execute("INSERT OR IGNORE INTO settings VALUES ('reference', '')")
        management.initialize(db)
        for role in ("teacher", *management.ROLES):
            name = role + "_password"
            credential = db.execute("SELECT value FROM settings WHERE name=?", (name,)).fetchone()
            if credential:
                staff_passwords[role] = convert_key(credential[0], encrypt=False)
            else:
                password = secrets.token_hex(6)
                db.execute("INSERT INTO settings VALUES (?,?)", (name, convert_key(password, encrypt=True)))
                staff_passwords[role] = password


def show_demo_accounts():
    with database() as db:
        number = "DEMO001"
        row = db.execute("SELECT name,accessCode FROM collection_roster WHERE studentNo=?", (number,)).fetchone()
        if row and row["name"] != "演示学生":
            raise ValueError("学号 DEMO001 已有其他学生使用，请在教师名单中另行录入。")
        if not row:
            collection_board.dispatch("POST","/api/collection/roster",{"text":number+" 演示学生"},db)
            row = db.execute("SELECT accessCode FROM collection_roster WHERE studentNo=?", (number,)).fetchone()
        print(f"教师账号 teacher   密码 {staff_passwords['teacher']}\n学生学号 {number}   个人提交码 {row['accessCode']}")
        for role, title in management.ROLES.items():
            print(f"{title}账号 {role}   密码 {staff_passwords[role]}")


def report_dict(row):
    report = dict(row)
    report["canRestore"] = bool(report.pop("originalResult"))
    report["result"] = json.loads(row["result"]) if row["result"] else None
    report["sample"] = bool(row["sample"])
    return report


def get_report(db, report_id):
    row = db.execute("SELECT * FROM reports WHERE id=?", (report_id,)).fetchone()
    if not row:
        raise UserError("没有找到这份报告。", 404)
    return report_dict(row)


def reference_text(db):
    return db.execute("SELECT value FROM settings WHERE name='reference'").fetchone()[0]


GRADING_PROMPT = """你是一名工程实训课教师。根据给定的参考答案，结合学生报告中的实际证据进行整体评分，用简洁的中文写反馈。
不同但合理的操作和表达可得分，不要捏造报告中未提到的实验事实。两份材料都是教学内容。
返回一个 JSON 对象，如 {"score": 85, "summary": "整体评价", "items": [{"quote": "报告中逐字摘录的短句", "comment": "针对这句的评语"}], "suggestion": "下一次可执行的一条改进建议"}。
score 是 0 到 100 的整数。尽量给出两条具体批注，quote 必须逐字来自学生报告。
另外输出 losses 数组，每一项含 point（短知识点，如“误差分析与改进”）、reason（具体失分原因）、quote（原文短句；整项缺失时用空字符串）。没有失分时给空数组。以参考答案内指定的分值、关键词和步骤要求为准。"""


def grade_report(api_key, reference, report, goals=()):
    if not reference.strip():
        raise UserError("请先保存本次作业的参考答案，再开始批改。")
    if not api_key:
        raise UserError("请先配置 DeepSeek API Key，再开始批改。")
    materials = {"参考答案": reference, "报告标题": report["title"], "学生报告": report["text"]}
    prompt = GRADING_PROMPT
    if goals:
        materials["课程目标"] = goals
        prompt += "另返回 goalScores 对象，键为给定的每条课程目标原文，值为该目标的达成得分（0至100的整数）。按报告中对应证据分别评价。"
    request = Request(
        "https://api.deepseek.com/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        data=json.dumps({
            "model": os.environ.get("DEEPSEEK_MODEL") or "deepseek-flash",
            "messages": [
                {"role": "system", "content": prompt},
                {"role": "user", "content": json.dumps(materials, ensure_ascii=False)},
            ],
            "thinking": {"type": "disabled"},
            "response_format": {"type": "json_object"},
            "max_tokens": 1800,
            "stream": False,
        }, ensure_ascii=False).encode("utf-8"),
    )
    try:
        with urlopen(request, timeout=90) as response:
            answer = json.load(response)["choices"][0]["message"]["content"]
        result = json.loads(answer)
        score = result["score"]
        if type(score) is not int or not 0 <= score <= 100:
            raise ValueError("score")
        summary = result["summary"].strip()
        suggestion = result["suggestion"].strip()
        items = [{"quote": item["quote"].strip(), "comment": item["comment"].strip()} for item in result["items"]]
        if not summary or not suggestion or not items or any(not i["quote"] or not i["comment"] for i in items):
            raise ValueError("feedback")
        losses = [{"point": v["point"].strip(), "reason": v["reason"].strip(), "quote": str(v.get("quote") or "")}
                  for v in result["losses"] if v["point"].strip() and v["reason"].strip()]
        goal_scores = {name: result["goalScores"][name] for name in goals}
        if any(type(v) is not int or not 0 <= v <= 100 for v in goal_scores.values()):
            raise ValueError("goalScores")
        return dict(score=score, summary=summary, items=items, suggestion=suggestion, losses=losses,
                    source="deepseek", goalScores=goal_scores)
    except HTTPError as exc:
        message = {
            401: "DeepSeek API Key 无效，请检查后重试。",
            402: "DeepSeek 账户余额不足，请充值或更换可用的 Key。",
            429: "DeepSeek 请求较多，请稍后再试。",
        }.get(exc.code, f"DeepSeek 请求失败（HTTP {exc.code}），请检查模型配置或稍后重试。")
        raise UserError(message, 502) from None
    except (URLError, TimeoutError, ConnectionError):
        raise UserError("未能连接 DeepSeek，请检查网络后重试。", 502) from None
    except (KeyError, IndexError, TypeError, ValueError, AttributeError):
        raise UserError("DeepSeek 返回的评语格式不完整，请重新批改。", 502) from None


def read_object():
    obj = request.get_json(silent=True)
    if not isinstance(obj, dict):
        raise UserError("请求内容应为 JSON 对象。")
    return obj


def read_file():
    return {"text": extract_text(request.args.get("name",""), request.get_data())}


def save_report(db, obj):
    fields = {k: str(obj.get(k) or "").strip() for k in ("title", "student", "studentNo", "text", "course", "className")}
    if not all(fields[k] for k in ("title", "student", "text")):
        raise UserError("请填写报告标题、学生姓名和报告正文。")
    fields["submissionId"] = obj.get("submissionId") or None
    cursor = db.execute("""INSERT INTO reports (title,student,studentNo,text,course,className,submissionId)
        VALUES (:title,:student,:studentNo,:text,:course,:className,:submissionId)
        ON CONFLICT(submissionId) DO NOTHING""", fields)
    report_id = cursor.lastrowid if cursor.rowcount else db.execute(
        "SELECT id FROM reports WHERE submissionId=?", (fields["submissionId"],)).fetchone()[0]
    if cursor.rowcount:
        used, limit = management.storage(db)
        if used > limit * management.MIB:
            raise UserError("报告容量已满，请联系系统管理员调整容量后重试。", 409)
        student_number = session.get("number")
        management.log(db, student_number or "教师", "提交报告" if student_number else "导入报告", fields["title"])
    report = get_report(db, report_id)
    if report["studentNo"] != fields["studentNo"]:
        raise UserError("提交编号已使用，请重新提交。")
    return {"report": report}


def teacher_api(path):
    global saved_key
    if path.startswith(("/api/collection", "/api/analytics")):
        module = collection_board if path.startswith("/api/collection") else analytics
        body = {} if request.method == "GET" else read_object()
        with database() as db:
            result = module.dispatch(request.method, path, body, db)
            operations = {"/api/collection/settings":"设置班级", "/api/collection/roster":"录入名单",
                          "/api/collection/remind":"发起催交", "/api/analytics/usual":"登记平时分"}
            if path in operations and request.method != "GET":
                management.log(db, "教师", operations[path])
            return result
    if request.method == "PUT" and path == "/api/local-key":
        key = (read_object().get("apiKey") or "").strip()
        if not key:
            raise UserError("请先填写要在本机记住的 Key。")
        protected = convert_key(key, encrypt=True)
        with database() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES ('local_key',?)", (protected,))
            management.log(db, "教师", "更新批改接口配置")
        saved_key = key
        return {"remembered": True}
    if request.method == "GET" and path == "/api/workspace":
        with database() as db:
            reports = [report_dict(row) for row in db.execute("SELECT * FROM reports ORDER BY id DESC")]
            return {"edition":"release", "reports": reports, "reference": reference_text(db), "goals": management.goals(db),
                    "remembered": bool(saved_key), "configured": bool(saved_key or os.environ.get("DEEPSEEK_API_KEY", "").strip())}
    if request.method == "POST" and path == "/api/extract":
        return read_file()
    if request.method == "POST" and path == "/api/reports":
        with database() as db:
            return save_report(db, read_object())
    if request.method == "PUT" and path == "/api/reference":
        body = read_object()
        reference = str(body.get("reference") or "").strip()
        if not reference:
            raise UserError("请先填写参考答案。")
        with database() as db:
            db.execute("UPDATE settings SET value=? WHERE name='reference'", (reference,))
            if "goals" in body:
                goals = list(dict.fromkeys(line.strip() for line in body["goals"].splitlines() if line.strip()))
                db.execute("UPDATE settings SET value=? WHERE name='course_goals'", (json.dumps(goals,ensure_ascii=False),))
            management.log(db, "教师", "保存批改参考答案")
            return {"reference": reference, "goals": management.goals(db)}
    match = re.fullmatch(r"/api/reports/(\d+)/grade", path)
    if request.method == "POST" and match:
        report_id = int(match[1])
        api_key = (read_object().get("apiKey") or saved_key or os.environ.get("DEEPSEEK_API_KEY") or "").strip()
        with database() as db:
            report = get_report(db, report_id)
            reference = reference_text(db)
            goals = management.goals(db)
        try:
            result = grade_report(api_key, reference, report, goals)
        except UserError as exc:
            with database() as db:
                db.execute("INSERT OR REPLACE INTO grading_errors VALUES (?,?)", (report_id, str(exc)))
                management.log(db, "教师", "批改未完成", report["title"])
            raise
        with database() as db:
            db.execute("UPDATE reports SET result=?,originalResult=NULL WHERE id=?", (json.dumps(result, ensure_ascii=False), report_id))
            db.execute("DELETE FROM grading_errors WHERE report_id=?", (report_id,))
            management.log(db, "教师", "完成批改", report["title"])
            return {"report": get_report(db, report_id)}
    match = re.fullmatch(r"/api/reports/(\d+)/(review|restore|annotated.pdf)", path)
    if match:
        report_id, action = int(match[1]), match[2]
        with database() as db:
            report = get_report(db, report_id)
            if action == "review" and request.method == "GET":
                rows = db.execute("SELECT action,score,comment,changedAt FROM reviews WHERE reportId=? ORDER BY id DESC",(report_id,))
                return {"history": [dict(row) for row in rows]}
            result = report["result"]
            if not result:
                raise UserError("请先批改这份报告。")
            if request.method == "GET" and action == "annotated.pdf":
                return annotated_pdf(report), "application/pdf", f"report-{report_id}.pdf"
            if request.method == "PUT" and action == "review":
                data = read_object()
                score = data.get("score")
                summary = (data.get("summary") or "").strip()
                if type(score) is not int or not 0 <= score <= 100 or not summary:
                    raise UserError("请填写 0 到 100 的整数分数及复核评语。")
                if "losses" not in result:
                    result["losses"] = list(analytics.loss_details(report, result))
                result.update(score=score, summary=summary, source="teacher")
                db.execute("UPDATE reports SET originalResult=COALESCE(originalResult,result),result=? WHERE id=?",
                           (json.dumps(result,ensure_ascii=False), report_id))
                audit = ("教师复核", score, summary)
            elif request.method == "POST" and action == "restore" and report["canRestore"]:
                db.execute("UPDATE reports SET result=originalResult,originalResult=NULL WHERE id=?", (report_id,))
                restored = get_report(db, report_id)["result"]
                audit = ("恢复原批改", restored["score"], restored["summary"])
            else:
                raise UserError("当前报告无法执行此操作。")
            db.execute("INSERT INTO reviews(reportId,action,score,comment) VALUES (?,?,?,?)", (report_id, *audit))
            management.log(db, "教师", audit[0], report["title"])
            return {"report": get_report(db, report_id)}
    raise UserError("没有找到这个接口。", 404)


def student_api(path):
    if request.method == "POST" and path == "/api/logout":
        session.clear()
        return {"ok": True}
    with database() as db:
        if request.method == "POST" and path == "/api/login":
            data = read_object()
            row = db.execute("""SELECT studentNo FROM collection_roster
                             WHERE studentNo=? AND accessCode=?""",
                             (str(data.get("studentNo", "")).strip(), str(data.get("accessCode", "")).strip())).fetchone()
            if not row:
                raise UserError("学号或个人提交码有误。", 401)
            session.clear()
            session["number"] = row["studentNo"]
            session.permanent = True
            management.log(db, row["studentNo"], "学生登录")
            return {"ok": True}
        student = db.execute("SELECT studentNo,name FROM collection_roster WHERE studentNo=?",
                             (session.get("number"),)).fetchone()
        if not student:
            raise UserError("请使用学号和个人提交码登录。", 401)
        number, name = student["studentNo"], student["name"]
        own_filter = """(studentNo=? OR (COALESCE(studentNo,'')='' AND student=?
                    AND (SELECT COUNT(*) FROM collection_roster WHERE name=?)=1))"""
        identity = (number, name, name)
        if request.method == "GET" and path == "/api/student":
            settings = db.execute("SELECT className,deadline FROM collection_class WHERE id=1").fetchone()
            notices = db.execute("""SELECT kind,createdAt,message FROM collection_notices
                                  WHERE studentNo=? ORDER BY id DESC""",(number,))
            rows = db.execute("SELECT * FROM reports WHERE " + own_filter + " ORDER BY id DESC", identity)
            return {**dict(settings), "student": dict(student),
                    "notifications": [dict(n) for n in notices], "reports": [report_dict(row) for row in rows]}
        if request.method == "POST" and path == "/api/extract":
            return read_file()
        if request.method == "POST" and path == "/api/reports":
            data = read_object()
            class_name = db.execute("SELECT className FROM collection_class WHERE id=1").fetchone()[0]
            return save_report(db, {**data, "student": name, "studentNo": number, "className": class_name})
        match = re.fullmatch(r"/api/reports/(\d+)/annotated\.pdf", path)
        if request.method == "GET" and match:
            row = db.execute("SELECT * FROM reports WHERE id=? AND " + own_filter, (int(match[1]), *identity)).fetchone()
            if not row or not row["result"]:
                raise UserError("没有可下载的批改结果。", 404)
            return annotated_pdf(report_dict(row)), "application/pdf", f"report-{row['id']}.pdf"
    raise UserError("没有找到这个学生端操作。", 404)


def create_app(role):
    app = Flask(f"zhixun_{role}", static_folder=None)
    teacher = role == "teacher"
    app.secret_key = secrets.token_bytes(32)
    app.config.update(SESSION_COOKIE_NAME=role+"_session", SESSION_COOKIE_SAMESITE="Lax",
                      PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
    if teacher:
        app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost", "[::1]"]
    else:
        app.config["SESSION_COOKIE_SECURE"] = os.environ.get("GRADE_HTTPS") == "1"
    app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024

    @app.route("/api/<path:action>", methods=["GET", "POST", "PUT"])
    def api(action):
        if request.method != "GET" and request.origin and urlsplit(request.origin).netloc != request.host:
            raise UserError("请从当前站点提交。", 403)
        if teacher:
            if action == "status" and request.method == "GET":
                return jsonify(edition="teacher-login")
            if action == "login" and request.method == "POST":
                obj = read_object()
                if obj.get("username") != "teacher" or not staff_passwords.get("teacher") or obj.get("password") != staff_passwords["teacher"]:
                    raise UserError("教师账号或密码有误。", 401)
                session.clear()
                session["teacher"] = True
                session.permanent = True
                with database() as db:
                    management.log(db, "教师", "登录")
                return jsonify(ok=True)
            if action == "logout" and request.method == "POST":
                session.clear()
                return jsonify(ok=True)
            if not session.get("teacher"):
                raise UserError("请先登录教师账号。", 401)
        result = (teacher_api if teacher else student_api)("/api/" + action)
        if isinstance(result, tuple):
            data, mime, filename = result
            response = Response(data, content_type=mime)
            response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
        else:
            response = jsonify(result)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(UserError)
    def user_error(exc):
        return jsonify(error=str(exc)), exc.status

    @app.errorhandler(ValueError)
    def invalid_value(exc):
        return jsonify(error=str(exc)), 400

    @app.errorhandler(413)
    def too_large(exc):
        return jsonify(error="单个文件上限为 50 MB。"), 413

    static_root = ROOT / "web"
    page_root = static_root if teacher else static_root / "student"

    @app.get("/")
    def index():
        if teacher and not session.get("teacher"):
            return send_from_directory(page_root, "login.html")
        return send_from_directory(page_root, "index.html")

    @app.get("/<filename>")
    def asset(filename):
        if filename == "index.html":
            return index()
        source = static_root if filename in {"style.css","mark.svg"} else page_root
        return send_from_directory(source, filename)
    return app


def main():
    parser = argparse.ArgumentParser(description="智训批教学服务")
    parser.add_argument("--open", action="store_true")
    parser.add_argument("--demo-accounts", action="store_true", help="创建或查看本机师生演示账号")
    args = parser.parse_args()
    if args.demo_accounts:
        initialize()
        show_demo_accounts()
        return
    teacher_port = int(os.environ.get("GRADE_PORT", "8765"))
    student_port = int(os.environ.get("GRADE_STUDENT_PORT", "8766"))
    if teacher_port == student_port:
        parser.error("学生端与教师端需要使用不同端口。")
    teacher_url = f"http://127.0.0.1:{teacher_port}"
    if args.open:
        try:
            with urlopen(teacher_url + "/api/status", timeout=1) as response:
                if json.load(response).get("edition") == "teacher-login":
                    webbrowser.open(teacher_url)
                    return
        except (URLError, TimeoutError, ValueError):
            pass
    staff_apps = {"/" + role: management.create_app(role, database, staff_passwords) for role in management.ROLES}
    teacher = create_server(DispatcherMiddleware(create_app("teacher"), staff_apps), host="127.0.0.1", port=teacher_port)
    try:
        student = create_server(create_app("student"), host=os.environ.get("GRADE_STUDENT_BIND","0.0.0.0"),
                                port=student_port, threads=8)
    except OSError:
        teacher.close()
        raise
    stopped = threading.Event()
    def check_deadlines():
        while not stopped.wait(60):
            with database() as db:
                collection_board.tick(db)
    try:
        initialize()
        threading.Thread(target=check_deadlines, daemon=True).start()
        threading.Thread(target=student.run, daemon=True).start()
        print(f"教师后台  {teacher_url}\n学生端口  {student_port}", flush=True)
        if args.open:
            print(f"教师账号 teacher   密码 {staff_passwords['teacher']}", flush=True)
            for role, title in management.ROLES.items():
                print(f"{title}  {teacher_url}/{role}/  账号 {role}  密码 {staff_passwords[role]}", flush=True)
            webbrowser.open(teacher_url)
        teacher.run()
    finally:
        stopped.set()
        student.close()
        teacher.close()


if __name__ == "__main__":
    main()

