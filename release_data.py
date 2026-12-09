"""把早期课程样机的 SQLite 数据升级为正式使用的工作台。"""


_LEGACY_ROSTER = (
    ("202603018", "林知远"), ("202603026", "陈雨桐"), ("202603031", "周子航"),
    ("202603035", "许思宁"), ("202603038", "张嘉诚"), ("202603042", "吴清禾"),
)
_LEGACY_REFERENCE = """游标卡尺尺寸测量

测量前应擦净量爪与工件，闭合量爪并检查零位。测外径时让外量爪与工件轻轻接触，保持卡尺与轴线垂直，视线正对刻线。

使用分度值为 0.02 mm 的游标卡尺，按主尺读数加游标读数记录结果。每次读数应符合分度值，标注单位。松开并重新定位，独立测量至少三次，列出原始数据、平均值及计算过程。

结合实际观察解释至少一种误差来源，例如测量力、量爪倾斜或视线偏斜，并提出对应的改进措施。评价报告时兼顾操作、数据和分析，其他合理的方法同样可得分。"""


def initialize_clean(db):
    """在调用方的同一事务里完成一次迁移，后续录入的同名学生不受影响。"""
    first_run = db.execute(
        "INSERT OR IGNORE INTO settings(name,value) VALUES ('release_clean_v1','1')"
    ).rowcount
    if not first_run:
        return

    db.execute("DELETE FROM reviews WHERE reportId IN (SELECT id FROM reports WHERE sample=1)")
    removed_reports = db.execute("DELETE FROM reports WHERE sample=1").rowcount
    removed_reference = db.execute(
        "UPDATE settings SET value='' WHERE name='reference' AND value=?", (_LEGACY_REFERENCE,)
    ).rowcount
    removed_students = 0
    for number, name in _LEGACY_ROSTER:
        removable = db.execute("""
            SELECT 1 FROM collection_roster r WHERE r.studentNo=? AND r.name=?
              AND NOT EXISTS (SELECT 1 FROM reports p WHERE trim(p.studentNo)=r.studentNo
                  OR (coalesce(trim(p.studentNo),'')='' AND trim(p.student)=r.name))
              AND NOT EXISTS (SELECT 1 FROM collection_contacts c WHERE c.studentNo=r.studentNo
                  AND coalesce(trim(c.email),'')<>'')
              AND NOT EXISTS (SELECT 1 FROM usual_scores u WHERE u.student_no=r.studentNo AND u.score IS NOT NULL)
        """, (number, name)).fetchone()
        if not removable:
            continue
        db.execute("""DELETE FROM collection_delivery WHERE noticeId IN
                      (SELECT id FROM collection_notices WHERE studentNo=?)""", (number,))
        db.execute("DELETE FROM collection_notices WHERE studentNo=?", (number,))
        db.execute("DELETE FROM collection_contacts WHERE studentNo=?", (number,))
        db.execute("DELETE FROM usual_scores WHERE student_no=?", (number,))
        db.execute("DELETE FROM collection_roster WHERE studentNo=?", (number,))
        removed_students += 1
    if removed_reports or removed_reference or removed_students:
        db.execute("""UPDATE collection_class SET className='', deadline=''
            WHERE id=1 AND className='工程训练 1 班'
            AND NOT EXISTS (SELECT 1 FROM collection_roster)
            AND NOT EXISTS (SELECT 1 FROM reports)
            AND NOT EXISTS (SELECT 1 FROM settings WHERE name='reference' AND coalesce(value,'')<>'')""")
