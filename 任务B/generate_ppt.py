"""生成任务B答辩PPT（3页），风格对齐任务A答辩PPT。"""
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

OUT = Path(__file__).with_name('任务B答辩PPT.pptx')

NAVY = RGBColor(0x2C, 0x5F, 0x8D)
NAVY_LIGHT = RGBColor(0x3E, 0x7C, 0xB1)
ORANGE = RGBColor(0xF5, 0xA6, 0x23)
BG = RGBColor(0xF5, 0xF9, 0xFF)
INK = RGBColor(0x2C, 0x3E, 0x50)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)
PALE = RGBColor(0xD4, 0xDF, 0xE8)
FONT = '微软雅黑'

prs = Presentation()
prs.slide_width = Inches(13.333)
prs.slide_height = Inches(7.5)
blank = prs.slide_layouts[6]


def set_font(run, size, bold=False, color=INK):
    run.font.name = FONT
    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.color.rgb = color
    rpr = run._r.get_or_add_rPr()
    for tag in ('a:ea', 'a:cs'):
        el = rpr.find(qn(tag))
        if el is None:
            el = rpr.makeelement(qn(tag), {})
            rpr.append(el)
        el.set('typeface', FONT)


def add_rect(slide, x, y, w, h, fill, shape=MSO_SHAPE.RECTANGLE):
    sh = slide.shapes.add_shape(shape, Inches(x), Inches(y), Inches(w), Inches(h))
    sh.fill.solid()
    sh.fill.fore_color.rgb = fill
    sh.line.fill.background()
    sh.shadow.inherit = False
    return sh


def add_text(slide, x, y, w, h, paragraphs, align=PP_ALIGN.LEFT):
    """paragraphs: list of (text, size, bold, color)."""
    box = slide.shapes.add_textbox(Inches(x), Inches(y), Inches(w), Inches(h))
    tf = box.text_frame
    tf.word_wrap = True
    tf.margin_left = tf.margin_right = Inches(0.02)
    tf.margin_top = tf.margin_bottom = 0
    for i, (text, size, bold, color) in enumerate(paragraphs):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        p.alignment = align
        p.space_after = Pt(11)
        r = p.add_run()
        r.text = text
        set_font(r, size, bold, color)
    return box


def content_slide(title, badge, paragraphs):
    slide = prs.slides.add_slide(blank)
    slide.background.fill.solid()
    slide.background.fill.fore_color.rgb = BG
    add_rect(slide, 0, 0, 13.33, 1.1, NAVY)
    add_rect(slide, 0.3, 0.3, 0.6, 0.6, ORANGE)
    b = slide.shapes[-1]
    b.text_frame.text = badge
    b.text_frame.paragraphs[0].alignment = PP_ALIGN.CENTER
    set_font(b.text_frame.paragraphs[0].runs[0], 22, True, WHITE)
    add_text(slide, 1.2, 0.28, 11.53, 0.6, [(title, 24, True, WHITE)])
    add_text(slide, 0.8, 1.5, 11.73, 5.3, paragraphs)
    return slide


def style_cell(cell, text, size, bold, color, fill=None):
    cell.text = ''
    cell.margin_left = cell.margin_right = Inches(0.15)
    cell.margin_top = cell.margin_bottom = Inches(0.08)
    cell.vertical_anchor = MSO_ANCHOR.MIDDLE
    if fill is not None:
        cell.fill.solid()
        cell.fill.fore_color.rgb = fill
    p = cell.text_frame.paragraphs[0]
    r = p.add_run()
    r.text = text
    set_font(r, size, bold, color)


# ---------- Slide 1：封面 ----------
s1 = prs.slides.add_slide(blank)
s1.background.fill.solid()
s1.background.fill.fore_color.rgb = NAVY
add_rect(s1, 0, 5.5, 13.33, 2.0, NAVY_LIGHT)
add_text(s1, 1.0, 1.5, 11.33, 1.5, [('校园图书借阅管理系统', 40, True, WHITE)])
add_text(s1, 1.0, 3.2, 11.33, 0.8, [('数据库课程设计答辩 · 数据库逻辑设计与建库（任务 B）', 20, False, PALE)])
add_text(s1, 1.0, 6.35, 11.33, 0.5, [('2026年12月  |  B（DBA）', 13, True, WHITE)])

# ---------- Slide 2：ER → 关系模式与表结构 ----------
content_slide('ER → 关系模式：9 张表落地', '02', [
    ('① 转换规则：实体→表，M:N→联系表，1:N→外键', 17, True, INK),
    ('9 个实体落成 9 张表；借阅/预约两条 M:N 实体化为 borrow_record、reservation', 17, False, INK),
    ('② 字段与约束：53 字段、10 外键、19 CHECK、4 UNIQUE', 17, True, INK),
    ('主键/外键/非空/检查/唯一约束全部写入 DDL，MySQL 实测拒绝非法数据', 17, False, INK),
    ('③ 索引设计：高频检索路径全覆盖', 17, True, INK),
    ('ISBN 由主键索引覆盖，书名 idx_book_title，学号 uk_reader_reader_no；共 17 个普通/组合索引', 17, False, INK),
    ('④ 按 A 修正：读者类型表 4 行', 17, True, INK),
    ('A《数据字典》的 DB02 规定 3~5 行，不虚构类型凑数', 17, False, INK),
])

# ---------- Slide 3：交付物与实测 ----------
s3 = content_slide('示例数据、MySQL 实测与交付物', '02', [])
# 移除上面自动生成的正文框，改用表格 + 要点
body_box = s3.shapes[-1]
s3.shapes._spTree.remove(body_box._element)

table = s3.shapes.add_table(4, 3, Inches(0.8), Inches(1.5), Inches(11.73), Inches(2.0)).table
table.columns[0].width = Inches(3.4)
table.columns[1].width = Inches(6.3)
table.columns[2].width = Inches(2.03)
headers = ['交付物', '内容', '接收人']
for j, h in enumerate(headers):
    style_cell(table.cell(0, j), h, 16, True, WHITE, NAVY)
rows = [
    ('schema.sql', '建库 / 9 表 / 17 索引 / 主键、外键、CHECK、UNIQUE', 'C / D / E'),
    ('sample_data.sql', '每表 4~10 行，覆盖正常与边界，读者类型按 A 取 4 行', 'C / D / E'),
    ('表结构说明书.docx', '字段、约束、索引、MySQL 验证记录；表结构自此冻结', 'C / D / E'),
]
for i, row in enumerate(rows, 1):
    fill = BG if i % 2 == 0 else None
    for j, val in enumerate(row):
        style_cell(table.cell(i, j), val, 14, False, INK, fill)

add_text(s3, 0.8, 3.85, 11.73, 2.9, [
    ('MySQL 26.10 实测（3306，2026-12-20）：schema.sql 与 sample_data.sql 均 RC=0，重复执行仍 RC=0', 16, True, INK),
    ('9 张表、17 个普通/组合索引；5 组约束负向测试（CHECK / FK / UNIQUE / 1:1）全部 PASS', 17, False, INK),
    ('业务校验：逾期未还 2 条、未缴罚款 13.50 元、停借读者 1 名；读者类型保留 4 行（含访问学者边界扩展）', 17, False, INK),
    ('表结构已冻结：C 用 v_ / trg_ / sp_ / fn_，D 按字段名直连，禁止私自改表', 17, True, INK),
])

# ---------- Slide 4：融入平时实验所学的语句与功能 ----------
s4 = content_slide('融入平时实验所学的语句与功能', '02', [])
body_box = s4.shapes[-1]
s4.shapes._spTree.remove(body_box._element)

t4 = s4.shapes.add_table(6, 3, Inches(0.8), Inches(1.4), Inches(11.73), Inches(3.6)).table
t4.columns[0].width = Inches(3.0)
t4.columns[1].width = Inches(5.6)
t4.columns[2].width = Inches(3.13)
for j, h in enumerate(['课程实验', '所学语句 / 知识点', 'B 交付物落实']):
    style_cell(t4.cell(0, j), h, 14, True, WHITE, NAVY)
rows4 = [
    ('实验1.1 定义', 'CREATE/DROP DATABASE、CREATE TABLE、LIKE、ALTER、RENAME、DROP、SHOW、DESC', 'schema.sql 建库 + 第十节自检'),
    ('实验1.2 更新', 'INSERT 批量 / INSERT…SELECT、UPDATE、DELETE、ON DUPLICATE KEY UPDATE', 'sample_data.sql 第九节 DML 演示'),
    ('实验1.3 查询', 'WHERE / JOIN / 子查询 / GROUP BY / HAVING / LIKE / 聚合 / ORDER BY / LIMIT', 'sample_data.sql 第九节 7 条自检'),
    ('实验2.1 索引', 'UNIQUE / 复合 / HASH 索引、SHOW INDEX、DROP INDEX', '17 个 idx_ + 第十节演示'),
    ('实验2.2/2.3 完整性', 'PRIMARY KEY / UNIQUE / CHECK / FK…ON DELETE RESTRICT', '9 表约束 + 负向测试'),
]
for i, row in enumerate(rows4, 1):
    fill = BG if i % 2 == 0 else None
    for j, val in enumerate(row):
        style_cell(t4.cell(i, j), val, 11, False, INK, fill)

add_text(s4, 0.8, 5.25, 11.73, 1.9, [
    ('可看 · 可跑 · 可验证：自检语句全部自清理，跑完即删，不污染冻结的 9 张表', 15, True, INK),
    ('实验3~5（视图/触发器/存储过程/函数、备份恢复、安全与事务）由 C 及后续阶段在 advanced.sql 实现，B 提供冻结表结构作为依赖基础', 14, False, INK),
])

prs.save(OUT)
print('saved:', OUT)
