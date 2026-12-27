"""生成《表结构说明书.docx》（任务B交付物之一）。"""
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

OUT = Path(__file__).with_name('表结构说明书.docx')

doc = Document()
zoom = doc.settings.element.find(qn('w:zoom'))
if zoom is not None:
    zoom.set(qn('w:percent'), '100')

# ---------- 全局样式 ----------
normal = doc.styles['Normal']
normal.font.name = '宋体'
normal.font.size = Pt(10.5)
normal.element.rPr.rFonts.set(qn('w:eastAsia'), '宋体')
for name in ('Heading 1', 'Heading 2', 'Heading 3'):
    st = doc.styles[name]
    st.font.name = '微软雅黑'
    st.font.size = Pt({'Heading 1': 16, 'Heading 2': 13, 'Heading 3': 11}[name])
    st.font.bold = True
    st.font.color.rgb = RGBColor(0x1F, 0x3B, 0x63)
    st.element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')

section = doc.sections[0]
section.left_margin = Cm(2.2)
section.right_margin = Cm(2.2)
section.top_margin = Cm(2.2)
section.bottom_margin = Cm(2.0)


def shade(cell, color):
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), color)
    tc_pr.append(shd)


def add_table(headers, rows, widths=None, size=8.5):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = 'Table Grid'
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    for i, h in enumerate(headers):
        cell = table.rows[0].cells[i]
        cell.text = ''
        run = cell.paragraphs[0].add_run(h)
        run.bold = True
        run.font.size = Pt(size)
        shade(cell, 'D9E2F3')
        if widths:
            cell.width = Cm(widths[i])
    for row in rows:
        cells = table.add_row().cells
        for i, value in enumerate(row):
            cells[i].text = ''
            run = cells[i].paragraphs[0].add_run(str(value))
            run.font.size = Pt(size)
            if widths:
                cells[i].width = Cm(widths[i])
    doc.add_paragraph()
    return table


def para(text, bold=False):
    p = doc.add_paragraph()
    run = p.add_run(text)
    run.bold = bold
    return p


def bullets(items):
    for item in items:
        doc.add_paragraph(item, style='List Bullet')


# ---------- 封面 ----------
for _ in range(5):
    doc.add_paragraph()
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run('校园图书借阅管理系统')
r.bold = True
r.font.size = Pt(26)
r.font.name = '微软雅黑'
r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run('表 结 构 说 明 书')
r.bold = True
r.font.size = Pt(22)
r.font.name = '微软雅黑'
r._element.rPr.rFonts.set(qn('w:eastAsia'), '微软雅黑')

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = p.add_run('数据库逻辑设计与建库 · 任务B交付物')
r.font.size = Pt(13)

doc.add_paragraph()
add_table(
    ['项目', '内容'],
    [
        ('文档版本', 'V1.0（表结构冻结版）'),
        ('编写日期', '2026-12-08'),
        ('编写角色', 'B · 数据库逻辑设计与建库'),
        ('数据库名', 'campus_library'),
        ('目标平台', 'MySQL 8.0.16 及以上（验证环境 MySQL 26.10.0），InnoDB，utf8mb4'),
        ('配套文件', 'schema.sql、sample_data.sql'),
    ],
    widths=[4, 12],
    size=10,
)
doc.add_page_break()

# ---------- 1 文档说明 ----------
doc.add_heading('1 文档说明', level=1)
doc.add_heading('1.1 编写目的', level=2)
para('本文档记录任务B将任务A的概念设计（ER图、数据字典、需求规格说明书、命名规范）转换为 MySQL 关系模式的结果，逐表说明字段、类型、主键、外键、约束与索引，作为 C 阶段高级 SQL、D 阶段应用开发、E 阶段集成测试的基准。本文档发布后表结构冻结，任何变更须全组评审。')

doc.add_heading('1.2 设计依据', level=2)
bullets([
    '《需求规格说明书.md》：业务规则 R01~R09、功能需求 FR-1~FR-6；',
    '《数据字典.md》：9 个数据结构、53 个数据项、取值范围与键约束；',
    '《ER图设计.md》与两张 ER 图：9 实体、7 核心概念联系（M:N 借阅/预约已实体化）；',
    '《命名规范.md》：表名/字段名/索引名/高级 SQL 对象命名强制约定。',
])

doc.add_heading('1.3 交付物与冻结声明', level=2)
add_table(
    ['交付物', '说明'],
    [
        ('schema.sql', '建库、9 张表、PK/FK/UK/CHECK 约束、17 个 idx_ 索引'),
        ('sample_data.sql', '每表 5~10 条示例数据，覆盖正常与边界情况'),
        ('表结构说明书.docx', '本文档，表结构的权威说明'),
    ],
    widths=[4.5, 11.5],
)
para('冻结声明：表名、字段名、字段类型、约束名、索引名自本文档起冻结。C 阶段的视图 v_overdue_borrow / v_borrow_stat、触发器 trg_*、存储过程 sp_*、函数 fn_calc_fine 及 D 阶段应用代码均按本文档引用；若需变更，须由组长组织评审并同步更新全部交付物。', bold=True)

# ---------- 2 ER→关系模式转换 ----------
doc.add_heading('2 ER → 关系模式转换', level=1)
doc.add_heading('2.1 转换规则', level=2)
add_table(
    ['ER 成分', '转换规则', '落地结果'],
    [
        ('普通实体（6 个）', '实体 → 表，实体属性 → 字段，标识键 → 主键',
         'reader_type、category、librarian、reader、book、book_copy'),
        ('M:N 借阅联系（读者×副本，带日期属性）', '联系 → 独立关系表，两端主键作外键，联系属性作字段',
         'borrow_record（含 reader_id、barcode、borrow_date、due_date、renew_count）'),
        ('M:N 预约联系（读者×书目，带排队属性）', '联系 → 独立关系表，两端主键作外键，联系属性作字段',
         'reservation（含 resv_date、queue_no、available_date）'),
        ('1:1 弱实体（罚款依附借阅）', '弱实体 → 表，父实体主键作外键并加唯一约束实现 1:1',
         'fine.borrow_id 为 FK + UNIQUE'),
        ('N:1 联系（属于/拥有/经办）', '在 N 端表中加入 1 端主键作外键',
         'reader.type_id、book.category_id、book_copy.isbn、borrow_record.librarian_id'),
        ('联系属性（经办人留痕 R09）', '作为外键字段写入联系表',
         'borrow_record.librarian_id、fine.librarian_id'),
    ],
    widths=[4.4, 6.0, 5.6],
)

doc.add_heading('2.2 转换结果总表', level=2)
add_table(
    ['序号', '表名', '中文含义', '主键', '字段数', '来源'],
    [
        ('1', 'reader_type', '读者类型', 'type_id', '5', '实体 E2'),
        ('2', 'category', '图书分类', 'category_id', '2', '实体 E4'),
        ('3', 'librarian', '管理员', 'librarian_id', '4', '实体 E9'),
        ('4', 'reader', '读者', 'reader_id', '8', '实体 E1 + FK type_id'),
        ('5', 'book', '书目', 'isbn', '7', '实体 E3 + FK category_id'),
        ('6', 'book_copy', '馆藏副本', 'barcode', '4', '实体 E5 + FK isbn'),
        ('7', 'borrow_record', '借阅记录', 'borrow_id', '9', 'M:N 联系实体化 + FK librarian_id'),
        ('8', 'reservation', '预约记录', 'resv_id', '7', 'M:N 联系实体化'),
        ('9', 'fine', '罚款记录', 'fine_id', '7', '1:1 弱实体 + FK librarian_id'),
        ('合计', '9 张表', '—', '—', '53', '与数据字典 53 个数据项一致'),
    ],
    widths=[1.4, 3.0, 2.6, 3.0, 1.8, 4.2],
)

# ---------- 3 总体设计 ----------
doc.add_heading('3 数据库总体设计', level=1)
add_table(
    ['项目', '取值', '说明'],
    [
        ('数据库名', 'campus_library', 'schema.sql 中 CREATE DATABASE；C/D 连接串按此填写'),
        ('存储引擎', 'InnoDB', '支持事务、外键，满足借还原子性 NFR-2'),
        ('字符集/校验', 'utf8mb4 / utf8mb4_unicode_ci', '支持中文状态值（在馆、借出、未缴等）'),
        ('表数量', '9', '与 ER 图实体数一致'),
        ('字段总数', '53', '与《数据字典》数据项数一致'),
        ('主键', '9', '8 个代理键自增；book.isbn 为业务天然主键'),
        ('外键', '10', '详见第 5.2 节'),
        ('CHECK 约束', '19', 'MySQL 8.0.16+ 真正生效，已实测拒绝非法数据'),
        ('UNIQUE 约束', '4（不含主键）', '学号、类型名、ISBN+排队序号、借阅编号(罚款1:1)'),
        ('索引', '17 个 idx_ 索引（19 个索引列）', '含 2 个组合索引，覆盖高频检索字段'),
    ],
    widths=[3.0, 4.8, 8.2],
)

# ---------- 4 表结构详述 ----------
doc.add_heading('4 表结构详述', level=1)
para('字段“键”列中 PK=主键、FK=外键、UK=唯一约束；“空”列 Y=允许 NULL、N=NOT NULL。所有金额字段均使用 DECIMAL，禁止浮点类型。')

FIELDS = {
    'reader_type': [
        ('type_id', 'INT', 'N', 'PK', ' AUTO_INCREMENT', '类型编号'),
        ('type_name', 'VARCHAR(20)', 'N', 'UK', '—', '本科生/研究生/教师（A定义）+ 访问学者（边界扩展）'),
        ('max_books', 'INT', 'N', '—', 'CHECK > 0', '可借册数 R01'),
        ('loan_days', 'INT', 'N', '—', 'CHECK > 0', '借期天数 R02'),
        ('max_renew', 'INT', 'N', '—', 'DEFAULT 1, CHECK >= 0', '最大续借次数'),
    ],
    'category': [
        ('category_id', 'VARCHAR(10)', 'N', 'PK', '—', '中图法分类号，如 TP311'),
        ('category_name', 'VARCHAR(50)', 'N', '—', '—', '分类名称'),
    ],
    'librarian': [
        ('librarian_id', 'VARCHAR(20)', 'N', 'PK', '—', '馆员工号'),
        ('name', 'VARCHAR(50)', 'N', '—', '—', '馆员姓名'),
        ('password', 'VARCHAR(100)', 'N', '—', '—', '登录密码（建议哈希存储）'),
        ('role', 'VARCHAR(10)', 'N', '—', "DEFAULT '馆员', CHECK IN (馆员,系统管理员)", '权限分级 R09'),
    ],
    'reader': [
        ('reader_id', 'INT', 'N', 'PK', 'AUTO_INCREMENT', '读者编号'),
        ('reader_no', 'VARCHAR(20)', 'N', 'UK', '—', '学号/工号，借书凭证'),
        ('name', 'VARCHAR(50)', 'N', '—', '—', '读者姓名'),
        ('gender', 'CHAR(1)', 'Y', '—', "CHECK IN ('M','F')", '性别'),
        ('phone', 'VARCHAR(20)', 'Y', '—', '—', '联系电话'),
        ('reg_date', 'DATE', 'Y', '—', '—', '注册日期'),
        ('status', 'VARCHAR(10)', 'N', '—', "DEFAULT '正常', CHECK IN (正常,停借,注销)", '账户状态'),
        ('type_id', 'INT', 'N', 'FK', '→ reader_type.type_id', '读者类型，决定额度'),
    ],
    'book': [
        ('isbn', 'VARCHAR(20)', 'N', 'PK', '—', 'ISBN 天然主键'),
        ('title', 'VARCHAR(100)', 'N', '—', '—', '书名'),
        ('author', 'VARCHAR(50)', 'Y', '—', '—', '作者'),
        ('publisher', 'VARCHAR(50)', 'Y', '—', '—', '出版社'),
        ('publish_year', 'YEAR', 'Y', '—', 'CHECK 1901~2155', '出版年份'),
        ('price', 'DECIMAL(8,2)', 'Y', '—', 'CHECK >= 0', '定价（元）'),
        ('category_id', 'VARCHAR(10)', 'N', 'FK', '→ category.category_id', '分类号'),
    ],
    'book_copy': [
        ('barcode', 'VARCHAR(20)', 'N', 'PK', '—', '馆藏副本条形码'),
        ('isbn', 'VARCHAR(20)', 'N', 'FK', '→ book.isbn', '所属书目（R08 分离设计）'),
        ('in_date', 'DATE', 'Y', '—', '—', '入馆日期'),
        ('status', 'VARCHAR(10)', 'N', '—', "DEFAULT '在馆', CHECK IN (在馆,借出,预约保留)", '副本状态 R07'),
    ],
    'borrow_record': [
        ('borrow_id', 'INT', 'N', 'PK', 'AUTO_INCREMENT', '借阅编号'),
        ('reader_id', 'INT', 'N', 'FK', '→ reader.reader_id', '借书人'),
        ('barcode', 'VARCHAR(20)', 'N', 'FK', '→ book_copy.barcode', '借出的物理副本'),
        ('borrow_date', 'DATETIME', 'N', '—', '—', '借出时间'),
        ('due_date', 'DATE', 'N', '—', 'CHECK > DATE(borrow_date)', '应还日期 = 借出 + 借期'),
        ('return_date', 'DATETIME', 'Y', '—', 'CHECK >= borrow_date', '归还时间，NULL 表示未还'),
        ('renew_count', 'INT', 'N', '—', 'DEFAULT 0, CHECK >= 0', '已续借次数'),
        ('status', 'VARCHAR(10)', 'N', '—', "DEFAULT '借出', CHECK IN (借出,已还)", '借阅状态'),
        ('librarian_id', 'VARCHAR(20)', 'N', 'FK', '→ librarian.librarian_id', '经办馆员 R09'),
    ],
    'reservation': [
        ('resv_id', 'INT', 'N', 'PK', 'AUTO_INCREMENT', '预约编号'),
        ('reader_id', 'INT', 'N', 'FK', '→ reader.reader_id', '预约人'),
        ('isbn', 'VARCHAR(20)', 'N', 'FK', '→ book.isbn', '预约书目（挂书目不挂副本）'),
        ('resv_date', 'DATETIME', 'N', '—', '—', '预约提交时间'),
        ('queue_no', 'INT', 'N', '—', 'CHECK > 0, UK(isbn,queue_no)', '同 ISBN 内排队序号'),
        ('available_date', 'DATETIME', 'Y', '—', '—', '到书通知时间'),
        ('status', 'VARCHAR(10)', 'N', '—', "DEFAULT '排队中', CHECK IN (排队中,已到书,已完成,已取消,超时)", '预约状态'),
    ],
    'fine': [
        ('fine_id', 'INT', 'N', 'PK', 'AUTO_INCREMENT', '罚款编号'),
        ('borrow_id', 'INT', 'N', 'FK/UK', '→ borrow_record.borrow_id, UNIQUE', '依附借阅，1:1 弱实体'),
        ('amount', 'DECIMAL(6,2)', 'N', '—', 'CHECK >= 0', '罚款金额 = 逾期天数×0.10'),
        ('fine_date', 'DATETIME', 'N', '—', '—', '产生时间'),
        ('pay_date', 'DATETIME', 'Y', '—', '与 status 联动 CHECK', '缴纳时间，NULL 表示未缴'),
        ('status', 'VARCHAR(10)', 'N', '—', "DEFAULT '未缴', CHECK IN (未缴,已缴)", '缴纳状态 R05'),
        ('librarian_id', 'VARCHAR(20)', 'Y', 'FK', '→ librarian.librarian_id', '登记缴费的馆员'),
    ],
}

TABLE_NOTES = {
    'reader_type': '约束：type_name 唯一；max_books/loan_days > 0；max_renew >= 0。索引：PRIMARY(type_id)、uk_reader_type_type_name。',
    'category': '索引：PRIMARY(category_id)。分类统计按 category_id 连接 book 表。',
    'librarian': '约束：role ∈ {馆员, 系统管理员}。索引：PRIMARY(librarian_id)。',
    'reader': '约束：reader_no 唯一；gender ∈ {M,F}；status ∈ {正常,停借,注销}。索引：PRIMARY、uk_reader_reader_no、idx_reader_type_id、idx_reader_status。',
    'book': '约束：publish_year ∈ 1901~2155；price >= 0。索引：PRIMARY(isbn)、idx_book_title、idx_book_author、idx_book_category_id。title/author 为模糊检索高频字段。',
    'book_copy': '约束：status ∈ {在馆,借出,预约保留}。索引：PRIMARY、idx_book_copy_isbn、idx_book_copy_status。状态变更由 C 阶段触发器/存储过程维护。',
    'borrow_record': '额外约束 chk_borrow_closed：status=借出 ⇔ return_date IS NULL，防止“已还但无归还时间”。索引：PRIMARY 及 6 个 idx_（reader_id、barcode、due_date、status、reader_id+status、librarian_id）。同一副本不可重复借出由 sp_borrow 以事务+行锁校验（见第 9 节）。',
    'reservation': '约束：uk_reservation_isbn_queue 保证同 ISBN 内排队序号不重复；status ∈ 五种预约状态。索引：PRIMARY、uk_reservation_isbn_queue、idx_reservation_reader_id、idx_reservation_isbn_status。',
    'fine': '额外约束 chk_fine_payment：(status=未缴 且 pay_date IS NULL) 或 (status=已缴 且 pay_date IS NOT NULL)，C 阶段缴纳缴费时必须同时更新两字段。索引：PRIMARY、uk_fine_borrow、idx_fine_status、idx_fine_librarian_id。',
}

TITLES = {
    'reader_type': '4.1 reader_type 读者类型表',
    'category': '4.2 category 图书分类表',
    'librarian': '4.3 librarian 管理员表',
    'reader': '4.4 reader 读者表',
    'book': '4.5 book 书目表',
    'book_copy': '4.6 book_copy 馆藏副本表',
    'borrow_record': '4.7 borrow_record 借阅记录表',
    'reservation': '4.8 reservation 预约记录表',
    'fine': '4.9 fine 罚款记录表',
}

for key in FIELDS:
    doc.add_heading(TITLES[key], level=2)
    add_table(
        ['字段名', '类型', '空', '键', '默认/约束', '含义说明'],
        FIELDS[key],
        widths=[3.2, 2.6, 0.9, 1.5, 4.3, 3.5],
        size=8.2,
    )
    para(TABLE_NOTES[key])

# ---------- 5 约束汇总 ----------
doc.add_heading('5 完整性约束汇总', level=1)
doc.add_heading('5.1 CHECK 约束（19 个）', level=2)
add_table(
    ['表', '约束名', '规则'],
    [
        ('reader_type', 'chk_reader_type_max_books / loan_days / max_renew', '可借册数>0；借期>0；续借次数>=0'),
        ('reader', 'chk_reader_gender / chk_reader_status', '性别∈{M,F}；状态∈{正常,停借,注销}'),
        ('book', 'chk_book_publish_year / chk_book_price', '年份1901~2155；定价>=0'),
        ('book_copy', 'chk_copy_status', '状态∈{在馆,借出,预约保留}'),
        ('borrow_record', 'chk_borrow_due / return / renew / status / closed', '应还>借出日；归还>=借出；续借>=0；状态∈{借出,已还}；状态与归还时间一致'),
        ('reservation', 'chk_resv_queue / chk_resv_status', '排队序号>0；状态∈{排队中,已到书,已完成,已取消,超时}'),
        ('fine', 'chk_fine_amount / status / payment', '金额>=0；状态∈{未缴,已缴}；缴状态与缴纳时间一致'),
        ('librarian', 'chk_librarian_role', '角色∈{馆员,系统管理员}'),
    ],
    widths=[2.8, 6.4, 6.8],
)

doc.add_heading('5.2 外键约束（10 个）', level=2)
add_table(
    ['外键名', '子表.字段', '父表.字段', '业务含义'],
    [
        ('fk_reader_type', 'reader.type_id', 'reader_type.type_id', '属于 N:1'),
        ('fk_book_category', 'book.category_id', 'category.category_id', '属于 N:1'),
        ('fk_copy_book', 'book_copy.isbn', 'book.isbn', '拥有 1:N'),
        ('fk_borrow_reader', 'borrow_record.reader_id', 'reader.reader_id', '发起 1:N（原 M:N）'),
        ('fk_borrow_copy', 'borrow_record.barcode', 'book_copy.barcode', '被借 1:N（原 M:N）'),
        ('fk_borrow_librarian', 'borrow_record.librarian_id', 'librarian.librarian_id', '经办 1:N（R09）'),
        ('fk_resv_reader', 'reservation.reader_id', 'reader.reader_id', '提交 1:N（原 M:N）'),
        ('fk_resv_book', 'reservation.isbn', 'book.isbn', '被预约 1:N（原 M:N）'),
        ('fk_fine_borrow', 'fine.borrow_id', 'borrow_record.borrow_id', '产生 1:1 弱实体'),
        ('fk_fine_librarian', 'fine.librarian_id', 'librarian.librarian_id', '缴费经办 1:N'),
    ],
    widths=[4.0, 4.4, 4.2, 3.4],
)
para('所有外键默认 ON DELETE RESTRICT / ON UPDATE RESTRICT：借阅、罚款属于历史审计数据，删除父记录前须先处理子记录，避免误删导致历史断链。')

doc.add_heading('5.3 唯一约束（4 个，不含主键）', level=2)
add_table(
    ['约束名', '表.字段', '用途'],
    [
        ('uk_reader_type_type_name', 'reader_type.type_name', '类型名称不重复'),
        ('uk_reader_reader_no', 'reader.reader_no', '学号/工号不重复（登录凭证）'),
        ('uk_reservation_isbn_queue', 'reservation.(isbn, queue_no)', '同书排队序号唯一、递增'),
        ('uk_fine_borrow', 'fine.borrow_id', '一笔借阅最多一条罚款，实现 1:1'),
    ],
    widths=[5.4, 5.0, 5.6],
)

# ---------- 6 索引 ----------
doc.add_heading('6 索引设计', level=1)
para('命名严格遵循 A《命名规范》：idx_<表名>_<字段>；主键与唯一键分别由 PRIMARY / uk_ 索引承担。索引按高频查询路径设计，不与业务需求无关的字段盲目建索引。')
add_table(
    ['索引名', '表.字段', '支撑的查询场景'],
    [
        ('idx_book_title / idx_book_author', 'book.title / book.author', 'FR-2-4 书名、作者模糊检索'),
        ('idx_book_category_id', 'book.category_id', 'FR-5-2 分类统计连接'),
        ('idx_reader_type_id / idx_reader_status', 'reader.type_id / reader.status', '按类型查额度、筛查停借账户'),
        ('idx_book_copy_isbn / idx_book_copy_status', 'book_copy.isbn / status', '查某书副本、在馆副本筛选'),
        ('idx_borrow_record_reader_id', 'borrow_record.reader_id', 'FR-5-4 读者借阅历史'),
        ('idx_borrow_record_barcode', 'borrow_record.barcode', '还书按条码定位未还记录'),
        ('idx_borrow_record_due_date', 'borrow_record.due_date', 'FR-5-1 / v_overdue_borrow 逾期清单'),
        ('idx_borrow_record_status', 'borrow_record.status', '在借记录筛选'),
        ('idx_borrow_record_reader_status', 'borrow_record.(reader_id,status)', 'R02 在借册数校验（组合索引）'),
        ('idx_borrow_record_librarian_id', 'borrow_record.librarian_id', '按经办馆员统计 R09'),
        ('idx_reservation_reader_id', 'reservation.reader_id', '查读者预约队列'),
        ('idx_reservation_isbn_status', 'reservation.(isbn,status)', 'R07 队首预约、到书处理（组合索引）'),
        ('idx_fine_status / idx_fine_librarian_id', 'fine.status / librarian_id', '未缴罚款累计、缴费统计'),
    ],
    widths=[5.8, 4.6, 5.6],
)
para('说明：book.isbn、reader.reader_no 分别由主键索引和唯一索引覆盖，无需重复建立 idx_ 索引。经 MySQL 实测，库内共 17 个 idx_ 索引、19 个索引列（2 个组合索引各含 2 列）。')

# ---------- 7 示例数据 ----------
doc.add_heading('7 示例数据说明', level=1)
add_table(
    ['表', '行数', '覆盖要点'],
    [
        ('reader_type', '4', 'A 定义 3 种类型 + 访问学者边界扩展（2册/15天/0次续借）；A DB02 规定 3~5 行'),
        ('category', '8', '中图法分类，含带点号分类号 I247.5'),
        ('librarian', '6', '系统管理员 1 名、馆员 5 名；密码为哈希占位串'),
        ('reader', '10', '正常/停借/注销；联系电话为 NULL 的读者'),
        ('book', '10', '含出版年份下界 1901、定价 0.00 元边界'),
        ('book_copy', '10', '在馆/借出/预约保留三态；一书多副本'),
        ('borrow_record', '10', '4 条未还（2 条逾期）、6 条已还（1 条逾期1天、1 条逾期120天）'),
        ('reservation', '8', '排队中/已到书/已完成/已取消/超时五态；同 ISBN 序号唯一'),
        ('fine', '5', '未缴/已缴；最小 0.10 元、停借阈值 12.00 元'),
    ],
    widths=[3.2, 1.6, 11.2],
)
para('与 A《数据字典》的一处实现修正：数据字典写 publish_year 范围 1900~当前年，但 MySQL YEAR 类型实际可存储范围为 1901~2155，示例数据下界取 1901，CHECK 约束同步调整，其余字段与数据字典完全一致。')
para('读者类型表行数说明：B 任务书要求“每表 5–10 条”，但 A《数据字典》DB02 明确规定读者类型表为 3~5 行，且 DS02/ER 图 E2/需求 FR-1-1 只定义了本科生、研究生、教师三种类型及额度。二者冲突时以 A 的业务规则为准，示例数据保留 4 行（三种 A 定义类型 + 一行访问学者边界扩展），不虚构第五种类型凑数；如需第 5 行，须由 A/组长确认类型名称与额度后再补。', bold=True)

# ---------- 8 验证记录 ----------
doc.add_heading('8 MySQL 执行验证记录', level=1)
doc.add_heading('8.1 验证环境与方法', level=2)
bullets([
    '验证时间：2026-12-08 首测；2026-12-20 在融入实验语句后重新全量实测；',
    '实例：本机 MySQL Server 26.10.0（utf8mb4 / utf8mb4_unicode_ci，端口 3306）；',
    '方法：以原始字节流依次执行 schema.sql 与 sample_data.sql，两条脚本均返回 RC=0、无任何错误输出；',
    '随后执行 SHOW TABLES / SHOW INDEX、行数统计、7 条业务自检查询及 5 组约束负向测试；',
    '幂等性：再次依次执行两份脚本仍 RC=0，最终库内仍为 9 张表、reader_type 4 行、fine 5 行，证明自检临时表全部自清理。',
])

doc.add_heading('8.2 正向验证结果', level=2)
add_table(
    ['检查项', '预期', '实际结果'],
    [
        ('CREATE DATABASE / 9 × CREATE TABLE / 17 × CREATE INDEX', '全部成功', '通过，SHOW TABLES 返回 9 张表'),
        ('示例数据行数（reader_type 按 A DB02 取 4 行）', '4/8/6/10/10/10/10/8/5', '与预期完全一致'),
        ('外键、CHECK、UNIQUE 生效', '非法数据被拒绝', '见 8.3，5 组负向测试全部 PASS'),
        ('逾期未还记录（截至 2026-12-08）', '2 条', '2 条（borrow_id 1、3）'),
        ('未缴罚款合计', '13.50 元', '13.50 元（12.00 + 1.50）'),
        ('停借读者', '王强', '王强（未缴罚款 12.00 元 ≥ 10 元）'),
    ],
    widths=[6.0, 4.4, 5.6],
)

doc.add_heading('8.3 约束负向测试', level=2)
add_table(
    ['测试项', '非法操作', 'MySQL 返回', '结论'],
    [
        ('CHECK', 'reader_type.max_books = 0', 'ERROR 3819 chk_reader_type_max_books violated', 'PASS'),
        ('FK', 'book.category_id = NO_SUCH', 'ERROR 1452 fk_book_category 失败', 'PASS'),
        ('UNIQUE', 'reader_type 重复 type_name=本科生', "ERROR 1062 Duplicate '本科生' for uk_reader_type_type_name", 'PASS'),
        ('UNIQUE(1:1)', 'fine 重复 borrow_id = 6', "ERROR 1062 Duplicate '6' for uk_fine_borrow", 'PASS'),
        ('CHECK', 'fine.status=已缴 且 pay_date=NULL', 'ERROR 3819 chk_fine_payment violated', 'PASS'),
    ],
    widths=[2.4, 5.2, 6.0, 2.4],
)

# ---------- 9 融入课程实验所学的语句与功能 ----------
doc.add_heading('9 融入平时实验所学的语句与功能', level=1)
para('按课程大作业新要求，系统需“融入平时实验所学的各种语句和功能”。任务 B 作为建库方，在冻结的 9 张业务表基础上，把实验一（数据库定义与操作语言）、实验二（索引和完整性语言）的知识点固化进 schema.sql 与 sample_data.sql，并留出与 C/D/E 阶段的接口边界。实验三（存储过程/触发器）、实验四（备份恢复）、实验五（安全性/事务并发）由 C 及后续阶段在 advanced.sql 等脚本中实现，B 仅提供被其依赖的表结构与约束支撑。')
doc.add_heading('9.1 实验知识点 → B 交付物落实对照', level=2)
add_table(
    ['课程实验', '知识点 / 语句', 'B 交付物中的落实位置'],
    [
        ('实验1.1 数据库定义', 'CREATE DATABASE IF NOT EXISTS / DROP DATABASE / CREATE TABLE / CREATE TABLE LIKE / ALTER TABLE ADD|DROP COLUMN / RENAME TABLE / DROP TABLE / SHOW / DESCRIBE',
         'schema.sql 建库段 + 第十节建库自检（临时表演示，执行后删除）'),
        ('实验1.2 数据更新', 'INSERT（批量/单条）、INSERT…SELECT、UPDATE、DELETE、ON DUPLICATE KEY UPDATE',
         'sample_data.sql 示例数据 + 第九节 DML 演示（临时表，执行后删除）'),
        ('实验1.3 数据查询', 'SELECT 投影/别名、WHERE、聚合 SUM/COUNT、GROUP BY、HAVING、JOIN 连接、子查询 IN、LIKE 模式匹配、ORDER BY/LIMIT、DATEDIFF',
         'sample_data.sql 第九节 7 条查询自检（只读，验证业务数字）'),
        ('实验2.1 索引', 'CREATE [UNIQUE] INDEX、复合索引、USING HASH、SHOW INDEX、DROP INDEX',
         'schema.sql 17 个 idx_ 索引 + 第十节唯一/复合/HASH 索引演示'),
        ('实验2.2 实体完整性', 'PRIMARY KEY（列级/表级）、UNIQUE 替代键、CONSTRAINT 命名约束',
         '9 张表主键 + 4 个 UK + 第十节负向测试'),
        ('实验2.3 参照完整性', 'FOREIGN KEY … REFERENCES … ON DELETE/UPDATE RESTRICT、参照动作',
         '10 个外键显式 RESTRICT + 第十节负向测试'),
        ('实验3~5（C/E 阶段）', 'CREATE VIEW / TRIGGER / PROCEDURE / FUNCTION、GRANT/REVOKE、事务与隔离级别、LOAD DATA INFILE / mysqldump',
         'B 冻结表结构作为依赖基础；由 advanced.sql / security.sql / load_data.py 实现'),
    ],
    widths=[3.0, 6.6, 6.4],
    size=8.5,
)
doc.add_heading('9.2 可重复执行的自检设计', level=2)
bullets([
    'schema.sql 第十节：SHOW/DESCRIBE 查看库表索引；临时表演示 LIKE 复制、ALTER 增删列、RENAME、DROP；唯一/复合/HASH 索引创建与 SHOW INDEX 验证，语句全部自清理，不进入冻结表；',
    'sample_data.sql 第九节：DML 演示用临时表，跑完即删，杜绝污染示例数据；7 条只读查询直接复现第 8 节业务数字（未缴 13.50 元、逾期 2 条、停借读者 1 名）；',
    '负向测试以注释形式随脚本交付，取消注释即可复现 ERROR 1062/1452/3819，证明约束真实生效；',
    '以上设计保证“平时实验所学语句”可看、可跑、可验证，同时守住 B 的表结构冻结边界，不与 C 的 advanced.sql 职责重叠。',
])

# ---------- 10 后续约定 ----------
doc.add_heading('10 后续阶段接口约定', level=1)
bullets([
    'C 阶段：高级 SQL 对象一律使用英文命名（v_overdue_borrow、v_borrow_stat、trg_*、sp_borrow/sp_return/sp_renew/sp_reserve、fn_calc_fine），引用字段以第 4 节为准；',
    '罚款计算规则 fn_calc_fine：逾期天数 × 0.10 元；生成 fine 时 status=未缴 且 pay_date 必须为 NULL，缴费时同时写 pay_date 与 status=已缴；',
    '借书校验（sp_borrow）：reader.status=正常、无超期未还、未缴罚款合计 <10 元、在借数 < reader_type.max_books、副本 status=在馆；所有步骤放入同一事务；',
    '同一副本防重复借出：表结构层不设生成列（保持与数据字典 53 字段一致），由 sp_borrow 对 book_copy 行加 FOR UPDATE 锁后校验 status；',
    '续借上限：borrow_record.renew_count 不得大于 reader_type.max_renew，跨表校验由 sp_renew 完成；',
    '预约排队：新预约 queue_no = 同一 isbn 当前 max(queue_no) + 1；取消/超时保留行不复用序号，避免唯一键冲突；',
    'D 阶段连接参数：数据库 campus_library，字符集 utf8mb4；状态字段使用中文取值，不要用英文枚举替换；',
    '表结构已冻结，C/D/E 若发现问题请先与 B 沟通，不得私自改字段。',
])

doc.core_properties.title = '校园图书借阅管理系统 表结构说明书'
doc.core_properties.author = 'B · 数据库逻辑设计与建库'
doc.save(OUT)
print('saved:', OUT)
