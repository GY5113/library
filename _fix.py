"""修复核验发现的两个问题：第31页文字粘连、第41页卡片标题与内容错配。"""
from pptx import Presentation
from pptx.util import Pt
from copy import deepcopy

PPT = r"C:\Users\34123\Desktop\校园图书借阅管理系统_答辩_详细版.pptx"
prs = Presentation(PPT)

def set_text(shape, lines, size=12):
    if shape.has_table:
        tbl = shape.table
        while len(tbl.rows) < len(lines):
            tbl._tbl.append(deepcopy(tbl._tbl.tr_lst[-1]))
        while len(tbl.rows) > len(lines):
            tbl._tbl.remove(tbl._tbl.tr_lst[-1])
        for i, row in enumerate(lines):
            for j, text in enumerate(row):
                cell = tbl.rows[i].cells[j]
                tf = cell.text_frame
                runs = tf.paragraphs[0].runs
                if runs:
                    runs[0].text = text
                    for r in runs[1:]:
                        r.text = ""
                else:
                    tf.paragraphs[0].add_run().text = text
                for r in tf.paragraphs[0].runs:
                    r.font.size = Pt(size)
                for p in tf.paragraphs[1:]:
                    for r in p.runs:
                        r.text = ""
        return
    tf = shape.text_frame
    while len(tf.paragraphs) < len(lines):
        tf._txBody.append(deepcopy(tf.paragraphs[-1]._p))
    while len(tf.paragraphs) > len(lines):
        tf._txBody.remove(tf.paragraphs[-1]._p)
    for p, text in zip(tf.paragraphs, lines):
        runs = p.runs
        if runs:
            runs[0].text = text
            for r in runs[1:]:
                r.text = ""
        else:
            p.add_run().text = text
        for r in p.runs:
            r.font.size = Pt(size)

# 修复1：第31页 db.py 卡片（shape 12）恢复为 7 段
s = prs.slides[30]
set_text(s.shapes[12], [
    "query / execute / call_procedure",
    "OUT 参数按位置从会话变量取回",
    "参数化 SQL，防注入",
    "bootstrap_if_needed 按需补建",
    "sys_user 缺失才建，不覆盖",
    "utf8mb4 + DictCursor",
    "连接每次开关",
], 12)

# 修复2：第41页两张卡片标题改为和内容匹配
s = prs.slides[40]
set_text(s.shapes[6], ["为什么给这三个模块"], 12)
set_text(s.shapes[9], ["为什么自测够用"], 12)

prs.save(PPT)
print("saved")
