"""按班级名单生成实训成绩与失分统计。"""

import io
import json
import math
from collections import defaultdict
from statistics import fmean, pstdev


RANK_NOTE = "每名学生取最近一次提交。综合分按报告分 70%、平时分 30% 计算，两项齐全后排名，同分同名次。"


def initialize(db):
    db.execute("CREATE TABLE IF NOT EXISTS usual_scores (student_no TEXT PRIMARY KEY, score REAL)")


def loss_details(report, result):
    if result.get("score") == 100:
        return
    for loss in result.get("losses", []):
        quote = (loss.get("quote") or "").strip()
        yield {
            "point": loss["point"], "reason": loss["reason"],
            "quote": quote if quote and quote in report["text"] else "",
        }


def summary_statistics(scores):
    if not scores:
        return {"count": 0, "average": None, "deviation": None, "difficulty": None, "discrimination": None, "groupSize": 0}
    group_size = max(2, round(len(scores) * 0.27)) if len(scores) >= 8 else 0
    ordered = sorted(scores)
    difference = (fmean(ordered[-group_size:]) - fmean(ordered[:group_size])) / 100 if group_size else None
    return {
        "count": len(ordered), "average": round(fmean(ordered), 2),
        "deviation": round(pstdev(ordered), 2), "difficulty": round(fmean(ordered) / 100, 3),
        "discrimination": round(difference, 3) if difference is not None else None, "groupSize": group_size,
    }


def gradebook(db):
    from collection_board import roster_state

    roster = roster_state(db)
    grade_rows = []
    losses_by_point = defaultdict(list)
    usual_scores = dict(db.execute("SELECT student_no, score FROM usual_scores"))
    reports = {r["id"]: r for r in db.execute("SELECT id, title, text, result FROM reports")}
    missing_loss_data = 0
    for student in roster["students"]:
        number = student["studentNo"]
        report = reports.get(student["reportId"])
        result = json.loads(report["result"]) if report and report["result"] else {}
        report_score = result.get("score")
        usual = usual_scores.get(number)
        total = round((report_score * 7 + usual * 3) / 10, 2) if report_score is not None and usual is not None else None
        row = {
            "key": number, "studentNo": number, "name": student["name"],
            "reportId": student["reportId"], "title": report["title"] if report else "",
            "reportScore": report_score, "usual": usual, "total": total, "rank": None,
        }
        grade_rows.append(row)
        seen = set()
        for detail in loss_details(report, result):
            point = detail["point"].strip()
            if not point or point in seen:
                continue
            seen.add(point)
            losses_by_point[point].append({
                "studentNo": number, "name": student["name"], "reportId": report["id"],
                "title": report["title"], "reason": detail["reason"], "quote": detail["quote"],
            })
        if result and report_score < 100 and "losses" not in result and not seen:
            missing_loss_data += 1

    grade_rows.sort(key=lambda r: (r["total"] is None, -(r["total"] or 0), r["reportScore"] is None, r["studentNo"]))
    previous_score = previous_rank = None
    for position, row in enumerate(grade_rows, 1):
        if row["total"] is None:
            break
        if row["total"] != previous_score:
            previous_rank = position
            previous_score = row["total"]
        row["rank"] = previous_rank
    points = sorted(losses_by_point, key=lambda point: (-len(losses_by_point[point]), point))
    return {
        "className": roster["className"], "rows": grade_rows,
        "stats": summary_statistics([r["reportScore"] for r in grade_rows if r["reportScore"] is not None]),
        "losses": [{"point": p, "count": len(losses_by_point[p]), "details": losses_by_point[p]} for p in points],
        "unmatched": len(roster.get("unmatched", [])), "missingLossData": missing_loss_data, "rankNote": RANK_NOTE,
    }


def export_workbook(data):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    workbook = Workbook()
    grades = workbook.active
    grades.title = "成绩登记表"
    losses = workbook.create_sheet("失分分析表")

    def heading(sheet, title, note, widths):
        last_column = len(widths)
        for row, text in ((1, title), (2, note)):
            sheet.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last_column)
            cell = sheet.cell(row, 1, text)
            cell.font = Font(name="微软雅黑", bold=row == 1, size=16 if row == 1 else 10, color="164F40")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.row_dimensions[1].height = 35
        sheet.row_dimensions[2].height = 33
        for i, width in enumerate(widths, 1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.fitToWidth = 1
        sheet.page_setup.fitToHeight = 0
        sheet.page_setup.orientation = "landscape"

    def table_header(sheet, row, names):
        for i, name in enumerate(names, 1):
            cell = sheet.cell(row, i, name)
            cell.fill = PatternFill("solid", fgColor="175543")
            cell.font = Font(name="微软雅黑", color="FFFFFF", bold=True, size=10)
            cell.alignment = Alignment(vertical="center")
        sheet.row_dimensions[row].height = 25

    def write_row(sheet, row, values):
        for i, value in enumerate(values, 1):
            cell = sheet.cell(row, i, value)
            if isinstance(value, str):
                cell.data_type = "s"
            cell.font = Font(name="微软雅黑", size=10, color="203D32")
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if row % 2:
                cell.fill = PatternFill("solid", fgColor="F0F5EE")

    class_prefix = data["className"] + " · " if data["className"] else ""
    heading(grades, class_prefix + "成绩登记表", RANK_NOTE, [9, 18, 15, 30, 13, 13, 13, 13])
    table_header(grades, 4, ["排名", "学号", "姓名", "最近提交的报告", "报告分", "平时分", "综合分", "报告状态"])
    for i, row in enumerate(data["rows"], 5):
        status = "已批改" if row["reportScore"] is not None else ("待批改" if row["reportId"] else "未提交")
        write_row(grades, i, [row["rank"], row["studentNo"], row["name"], row["title"], row["reportScore"], row["usual"], row["total"], status])
    grades.freeze_panes = "D5"
    grades.auto_filter.ref = f"A4:H{4 + len(data['rows'])}"
    grades.print_title_rows = "1:4"

    stats = data["stats"]
    heading(losses, class_prefix + "失分分析", "按最新已批报告统计。同一名学生在一个失分点下只计一次。", [27, 18, 14, 30, 55, 50])
    table_header(losses, 4, ["已批人数", "平均分", "总体标准差", "难度系数（平均得分率）", "区分度（高低组均分差 / 满分）"])
    write_row(losses, 5, [stats["count"], stats["average"], stats["deviation"], stats["difficulty"], stats["discrimination"] if stats["discrimination"] is not None else "至少需 8 份已批报告"])
    table_header(losses, 7, ["高频失分点 TOP 10", "涉及人数"])
    for i, group in enumerate(data["losses"][:10], 8):
        write_row(losses, i, [group["point"], group["count"]])
    detail_start = 9 + min(10, len(data["losses"]))
    table_header(losses, detail_start, ["失分点", "学号", "姓名", "报告名称", "失分原因", "原文摘录"])
    row_index = detail_start + 1
    for group in data["losses"]:
        for entry in group["details"]:
            write_row(losses, row_index, [group["point"], entry["studentNo"], entry["name"], entry["title"], entry["reason"], entry["quote"]])
            row_index += 1
    losses.freeze_panes = "A4"
    stream = io.BytesIO()
    workbook.save(stream)
    return stream.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "training-grades.xlsx"


def export_pdf(data):
    from course_pdf import build_pdf

    def display(value):
        return "—" if value is None else str(value)

    rows = [["排名", "学号", "姓名", "报告分", "平时分", "综合分"]]
    for row in data["rows"]:
        rows.append([display(row[k]) for k in ("rank", "studentNo", "name", "reportScore", "usual", "total")])
    stats = data["stats"]
    blocks = [
        ("heading", "成绩登记表"), ("note", RANK_NOTE), ("table", rows),
        ("heading", "失分分析"),
        ("text", f"已批 {stats['count']} 份   平均分 {display(stats['average'])}   总体标准差 {display(stats['deviation'])}"),
        ("text", f"难度系数（平均得分率） {display(stats['difficulty'])}   区分度（高低组均分差 / 满分） {display(stats['discrimination'])}"),
    ]
    if not stats["groupSize"]:
        blocks.append(("note", "至少 8 份已批报告才计算区分度。"))
    if data["losses"]:
        blocks.append(("heading", "高频失分点 TOP 10"))
        blocks.append(("table", [["失分点", "涉及人数"]] + [[g["point"], str(g["count"])] for g in data["losses"][:10]]))
        blocks.append(("heading", "学生失分明细"))
        for group in data["losses"]:
            for entry in group["details"]:
                blocks.append(("text", f"{group['point']}  /  {entry['name']}（{entry['studentNo']}） · {entry['title']}"))
                if entry["quote"]:
                    blocks.append(("note", f"原文：“{entry['quote']}”"))
                blocks.append(("red", entry["reason"]))
    else:
        blocks.append(("text", "当前没有可统计的失分点。"))
    class_prefix = data["className"] + " · " if data["className"] else ""
    return build_pdf(class_prefix + "实训成绩与失分分析", "教师工作台", blocks), "application/pdf", "training-grades.pdf"


def dispatch(method, path, body, db):
    if method == "GET" and path == "/api/analytics":
        return gradebook(db)
    if method == "GET" and path == "/api/analytics/export.xlsx":
        return export_workbook(gradebook(db))
    if method == "GET" and path == "/api/analytics/export.pdf":
        return export_pdf(gradebook(db))
    if method == "PUT" and path == "/api/analytics/usual":
        number = str(body.get("key") or "")
        if not db.execute("SELECT 1 FROM collection_roster WHERE studentNo=?", (number,)).fetchone():
            raise ValueError("班级名单内没有这名学生。")
        score = body.get("score")
        if score is not None:
            try:
                score = float(score)
            except (TypeError, ValueError):
                raise ValueError("请输入 0 至 100 的平时分。") from None
            if not math.isfinite(score) or not 0 <= score <= 100:
                raise ValueError("请输入 0 至 100 的平时分。")
            score = round(score, 1)
        db.execute("INSERT INTO usual_scores VALUES (?, ?) ON CONFLICT(student_no) DO UPDATE SET score=excluded.score", (number, score))
        return gradebook(db)
    raise ValueError("没有找到这个成绩统计接口。")
