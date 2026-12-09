"""工程训练单班收交名单与站内催交通知。"""

from collections import Counter
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
import json
import os
import re
import secrets
import smtplib
from urllib.parse import unquote
from urllib.request import Request, urlopen


LOCAL_TZ = timezone(timedelta(hours=8))


def initialize(db):
    db.execute("""CREATE TABLE IF NOT EXISTS collection_class (
        id INTEGER PRIMARY KEY, className TEXT NOT NULL, deadline TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS collection_roster (
        studentNo TEXT PRIMARY KEY, name TEXT NOT NULL, accessCode TEXT NOT NULL)""")
    if "accessCode" not in [r[1] for r in db.execute("PRAGMA table_info(collection_roster)")]:
        db.execute("ALTER TABLE collection_roster ADD COLUMN accessCode TEXT")
    for number, in db.execute("SELECT studentNo FROM collection_roster WHERE coalesce(accessCode,'')=''").fetchall():
        db.execute("UPDATE collection_roster SET accessCode=? WHERE studentNo=?", (secrets.token_urlsafe(9), number))
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS roster_access_code ON collection_roster(accessCode)")
    db.execute("""CREATE TABLE IF NOT EXISTS collection_notices (
        id INTEGER PRIMARY KEY, studentNo TEXT NOT NULL, kind TEXT NOT NULL,
        day TEXT NOT NULL, deadline TEXT NOT NULL, message TEXT NOT NULL, createdAt TEXT NOT NULL,
        UNIQUE(studentNo, kind, day, deadline))""")
    db.execute("CREATE TABLE IF NOT EXISTS collection_contacts (studentNo TEXT PRIMARY KEY, email TEXT)")
    db.execute("""CREATE TABLE IF NOT EXISTS collection_delivery (
        noticeId INTEGER, channel TEXT, status TEXT, PRIMARY KEY(noticeId,channel))""")
    db.execute("INSERT OR IGNORE INTO collection_class VALUES (1, '', '')")


def roster_state(db):
    settings = dict(db.execute("SELECT className,deadline FROM collection_class WHERE id=1").fetchone())
    roster = [dict(row) for row in db.execute("""SELECT r.studentNo,r.name,r.accessCode,c.email FROM collection_roster r
        LEFT JOIN collection_contacts c USING(studentNo) ORDER BY r.studentNo""")]
    numbers = {s["studentNo"]: s for s in roster}
    names = Counter(s["name"] for s in roster)
    unique_names = {s["name"]: s for s in roster if names[s["name"]] == 1}
    unmatched = []
    for student in roster:
        student.update(status="missing", reportId=None, reportTitle="", reportCount=0)
    for row in db.execute("SELECT id,student,studentNo,title,result IS NOT NULL AS graded FROM reports ORDER BY id DESC"):
        number = (row["studentNo"] or "").strip()
        student = numbers.get(number) if number else unique_names.get((row["student"] or "").strip())
        if student is None:
            unmatched.append({k: row[k] for k in ("id", "student", "studentNo", "title")})
            continue
        student["reportCount"] += 1
        if student["reportId"] is None:
            student.update(status="graded" if row["graded"] else "submitted",
                           reportId=row["id"], reportTitle=row["title"])
    return dict(settings, title="实训报告", students=roster, unmatched=unmatched)


def _send_mail(address, text):
    port = int(os.getenv("GRADE_SMTP_PORT") or "465")
    connection = smtplib.SMTP_SSL if port == 465 else smtplib.SMTP
    message = EmailMessage()
    message["Subject"] = "工程训练实训报告催交通知"
    message["From"] = os.environ["GRADE_SMTP_FROM"]
    message["To"] = address
    message.set_content(text)
    with connection(os.environ["GRADE_SMTP_HOST"], port, timeout=7) as smtp:
        if port != 465:
            smtp.starttls()
        if os.getenv("GRADE_SMTP_USER"):
            smtp.login(os.environ["GRADE_SMTP_USER"], os.getenv("GRADE_SMTP_PASSWORD", ""))
        smtp.send_message(message)


def _send_group(text):
    payload = json.dumps({"msgtype": "text", "text": {"content": text}}, ensure_ascii=False).encode()
    req = Request(os.environ["GRADE_WECOM_WEBHOOK"], data=payload, headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=7) as response:
        if json.load(response).get("errcode") != 0:
            raise ValueError("企业微信没有接受这条提醒。")


def _start_delivery(db, notice_id, channel):
    return db.execute("""INSERT INTO collection_delivery VALUES (?,?,'sending')
        ON CONFLICT(noticeId,channel) DO UPDATE SET status='sending'
        WHERE collection_delivery.status='failed'""", (notice_id, channel)).rowcount


def _deliver(db, channel, notice_ids, send):
    db.commit()
    try:
        send()
        status = "sent"
    except (OSError, smtplib.SMTPException, ValueError):
        status = "failed"
    db.executemany("UPDATE collection_delivery SET status=? WHERE noticeId=? AND channel=?",
                   [(status, notice_id, channel) for notice_id in notice_ids])
    db.commit()


def _notify(db, state, kind, now, number=None):
    phases = {
        "before": "明天截止，请完成并提交实训报告。",
        "due": "今天截止，请及时提交实训报告。",
        "after": "提交已截止，请尽快补交实训报告。",
        "manual": "老师提醒你提交本次实训报告。",
    }
    stamp = now.isoformat(timespec="minutes")
    day = now.date().isoformat()
    count = 0
    wecom = []
    email_on = bool(os.getenv("GRADE_SMTP_HOST") and os.getenv("GRADE_SMTP_FROM"))
    wecom_on = bool(os.getenv("GRADE_WECOM_WEBHOOK"))
    due_note = f"截止日期为 {state['deadline']}。" if state["deadline"] else ""
    for student in state["students"]:
        if student["status"] != "missing" or (number and student["studentNo"] != number):
            continue
        message = f"{student['name']}，{phases[kind]}{due_note}"
        created = db.execute("""INSERT OR IGNORE INTO collection_notices
            (studentNo,kind,day,deadline,message,createdAt) SELECT ?,?,?,?,?,?
            WHERE NOT EXISTS (SELECT 1 FROM collection_notices WHERE studentNo=? AND day=? AND deadline=?)""",
            (student["studentNo"], kind, day, state["deadline"], message, stamp,
             student["studentNo"], day, state["deadline"]))
        count += created.rowcount
        if not (email_on or wecom_on) or (not created.rowcount and kind != "manual"):
            continue
        notice_id = created.lastrowid if created.rowcount else db.execute("""SELECT id FROM collection_notices
            WHERE studentNo=? AND day=? AND deadline=?""",
            (student["studentNo"], day, state["deadline"])).fetchone()[0]
        if email_on and student["email"] and _start_delivery(db, notice_id, "email"):
            _deliver(db, "email", [notice_id], lambda: _send_mail(student["email"], message))
        if wecom_on and _start_delivery(db, notice_id, "wecom"):
            wecom.append((notice_id, student["name"]))
    if wecom:
        names = "、".join(s[1] for s in wecom)
        message = f"{state['className']}实训报告催交\n待交学生：{names}。请尽快提交。{due_note}"
        _deliver(db, "wecom", [s[0] for s in wecom], lambda: _send_group(message))
    return count


def _scheduled(db, state, now):
    if now.hour < 18 or not state["deadline"]:
        return 0
    delta = (date.fromisoformat(state["deadline"]) - now.date()).days
    phase = {1: "before", 0: "due", -1: "after"}.get(delta)
    return _notify(db, state, phase, now) if phase else 0


def tick(db, now=None):
    return _scheduled(db, roster_state(db), now or datetime.now(LOCAL_TZ))


def board(db):
    state = roster_state(db)
    _scheduled(db, state, datetime.now(LOCAL_TZ))
    latest = {row["studentNo"]: dict(row) for row in db.execute("""SELECT n.studentNo,n.createdAt,
        e.status AS emailStatus, w.status AS wecomStatus
        FROM collection_notices n JOIN (SELECT MAX(id) AS id FROM collection_notices GROUP BY studentNo) l ON l.id=n.id
        LEFT JOIN collection_delivery e ON e.noticeId=n.id AND e.channel='email'
        LEFT JOIN collection_delivery w ON w.noticeId=n.id AND w.channel='wecom'""")}
    for student in state["students"]:
        notice = latest.get(student["studentNo"], {})
        student.update(lastNoticeAt=notice.get("createdAt"), emailStatus=notice.get("emailStatus"),
                       wecomStatus=notice.get("wecomStatus"))
    students = state["students"]
    missing = sum(student["status"] == "missing" for student in students)
    graded = sum(student["status"] == "graded" for student in students)
    state["counts"] = dict(total=len(students), submitted=len(students) - missing, missing=missing, graded=graded)
    return state


def _add_roster(db, text):
    rows = []
    contacts = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        cells = re.split(r"[\s,，;；]+", line.strip())
        if len(cells) not in (2, 3):
            raise ValueError(f"名单第 {line_no} 行请按学号、姓名、选填邮箱的顺序填写。")
        number, name = cells[:2]
        if (number, name) in {("学号", "姓名"), ("姓名", "学号")}:
            continue
        if not any(c.isdigit() for c in number) and any(c.isdigit() for c in name):
            number, name = name, number
        if not any(c.isdigit() for c in number):
            raise ValueError(f"名单第 {line_no} 行请填写包含数字的学号。")
        rows.append((number, name))
        if len(cells) == 3:
            if "@" not in cells[2]:
                raise ValueError(f"名单第 {line_no} 行的邮箱格式不正确。")
            contacts.append((number, cells[2]))
    if not rows:
        raise ValueError("请至少填写一位学生的学号和姓名。")
    db.executemany("""INSERT INTO collection_roster (studentNo,name,accessCode) VALUES (?,?,?)
        ON CONFLICT(studentNo) DO UPDATE SET name=excluded.name""",
        [(number, name, secrets.token_urlsafe(9)) for number, name in rows])
    db.executemany("""INSERT INTO collection_contacts VALUES (?,?)
        ON CONFLICT(studentNo) DO UPDATE SET email=excluded.email""", contacts)
    return len({n for n, _ in rows})


def dispatch(method, path, body, db):
    if path == "/api/collection" and method == "GET":
        return board(db)
    if path == "/api/collection/settings" and method == "PUT":
        name = str(body.get("className") or "").strip()
        deadline = str(body.get("deadline") or "").strip()
        if deadline:
            try:
                deadline = date.fromisoformat(deadline).isoformat()
            except ValueError:
                raise ValueError("请选择有效的提交截止日期。") from None
        if not name:
            raise ValueError("请填写班级名称。")
        db.execute("UPDATE collection_class SET className=?,deadline=? WHERE id=1", (name, deadline))
        return board(db)
    if path == "/api/collection/roster" and method == "POST":
        count = _add_roster(db, str(body.get("text") or ""))
        return {**board(db), "updated": count}
    if path == "/api/collection/remind" and method == "POST":
        state = roster_state(db)
        number = str(body.get("studentNo") or "").strip()
        created = _notify(db, state, "manual", datetime.now(LOCAL_TZ), number)
        return {**board(db), "created": created}
    match = re.fullmatch(r"/api/collection/students/([^/]+)/notifications", path)
    if method == "GET" and match:
        number = unquote(match[1])
        state = board(db)
        student = next((s for s in state["students"] if s["studentNo"] == number), None)
        notices = [dict(row) for row in db.execute("""SELECT id,message,createdAt,kind
            FROM collection_notices WHERE studentNo=? ORDER BY id DESC""", (number,))]
        public = {k: student[k] for k in ("studentNo","name","status","reportId","reportTitle","reportCount")} if student else None
        return {k: state[k] for k in ("title", "className", "deadline")} | {"student": public, "notifications": notices}
    raise ValueError("没有找到这个收交管理操作。")
