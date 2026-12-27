# 校园图书借阅管理系统 · 实体抽象与 ER 图设计

> 任务A · 小任务3  依据：《需求规格说明书.md》FR-1~~6 与 R01~~R09 规则  
> 概念结构设计采用**自底向上法**：先局部 ER，再集成全局 ER

## 1. 从需求到实体的映射

| 需求来源                       |   | 抽象出的实体/联系        | 说明              |
| -------------------------- | - | ---------------- | --------------- |
| FR-1-1/1-3 读者注册与类型额度       |   | 读者、**读者类型**      | 额度规则数据化（R01）    |
| FR-2-1/2-2/2-3 书目/副本/分类    |   | 书目、**馆藏副本**、图书分类 | 书目与副本分离（R08）    |
| FR-3-1/3-2 借书/还书           |   | 借阅记录（联系实体化）      | 读者×副本 M:N，带日期属性 |
| FR-3-4 预约                  |   | 预约记录（联系实体化）      | 读者×书目 M:N，带排队序号 |
| FR-4-1/4-2 罚款              |   | 罚款记录（**弱实体**）    | 依附借阅记录（R04）     |
| FR-3-1 经办馆员（R09）、FR-6-1 登录 |   | 管理员              | 经办留痕 + 权限分级     |

## 2. 实体及属性清单（共 9 个实体）

标注：**PK**=主键，FK=外键（逻辑设计阶段落实），斜体=可空。

### E1 读者 Reader

| 属性              | 类型                   | 说明       |
| --------------- | -------------------- | -------- |
| 读者编号 reader_id  | **PK** INT           | 代理键      |
| 学号/工号 reader_no | VARCHAR(20) UNIQUE   | 校园卡号     |
| 姓名 name         | VARCHAR(50) NOT NULL |          |
| 性别 gender       | CHAR(1) CHECK        | M/F      |
| 联系电话 phone      | VARCHAR(20)          |          |
| 注册日期 reg_date   | DATE                 |          |
| 账户状态 status     | VARCHAR(10) CHECK    | 正常/停借/注销 |
| 读者类型 type_id    | FK → 读者类型            | N:1 联系   |

### E2 读者类型 ReaderType

| 属性               | 类型                 | 说明           |
| ---------------- | ------------------ | ------------ |
| 类型编号 type_id     | **PK** INT         |              |
| 类型名称 type_name   | VARCHAR(20) UNIQUE | 本科生/研究生/教师   |
| 可借册数 max_books   | INT CHECK(>0)      | 5/10/15（R01） |
| 借期天数 loan_days   | INT CHECK(>0)      | 30/45/60     |
| 最大续借次数 max_renew | INT DEFAULT 1      |              |

### E3 书目 Book

| 属性                | 类型                    | 说明     |
| ----------------- | --------------------- | ------ |
| ISBN isbn         | **PK** VARCHAR(20)    | 天然主键   |
| 书名 title          | VARCHAR(100) NOT NULL |        |
| 作者 author         | VARCHAR(50)           |        |
| 出版社 publisher     | VARCHAR(50)           |        |
| 出版年份 publish_year | YEAR                  |        |
| 定价 price          | DECIMAL(8,2)          |        |
| 分类号 category_id   | FK → 图书分类             | N:1 联系 |

### E4 图书分类 Category

| 属性                 | 类型                   | 说明          |
| ------------------ | -------------------- | ----------- |
| 分类号 category_id    | **PK** VARCHAR(10)   | 中图法，如 TP311 |
| 分类名称 category_name | VARCHAR(50) NOT NULL |             |

### E5 馆藏副本 BookCopy

| 属性           | 类型                 | 说明                 |
| ------------ | ------------------ | ------------------ |
| 条形码 barcode  | **PK** VARCHAR(20) | 物理唯一标识             |
| ISBN isbn    | FK → 书目            | N:1 联系（一书目多副本，R08） |
| 入馆日期 in_date | DATE               |                    |
| 副本状态 status  | VARCHAR(10) CHECK  | 在馆/借出/预约保留（R07）    |

### E6 借阅记录 BorrowRecord（读者×副本 借阅联系实体化）

| 属性                 | 类型                | 说明    |
| ------------------ | ----------------- | ----- |
| 借阅编号 borrow_id     | **PK** INT        |       |
| 读者编号 reader_id     | FK → 读者           |       |
| 条形码 barcode        | FK → 副本           |       |
| 借出日期 borrow_date   | DATETIME NOT NULL | 联系属性  |
| 应还日期 due_date      | DATE NOT NULL     | 借出+借期 |
| 归还日期 *return_date* | DATETIME          | 可空=未还 |
| 续借次数 renew_count   | INT DEFAULT 0     | 联系属性  |
| 状态 status          | VARCHAR(10) CHECK | 借出/已还 |
| 经办馆员 librarian_id  | FK → 管理员          | R09   |

### E7 预约记录 Reservation（读者×书目 预约联系实体化）

| 属性                    | 类型                | 说明                 |
| --------------------- | ----------------- | ------------------ |
| 预约编号 resv_id          | **PK** INT        |                    |
| 读者编号 reader_id        | FK → 读者           |                    |
| ISBN isbn             | FK → 书目           | 注意：挂书目，非副本         |
| 预约日期 resv_date        | DATETIME          | 联系属性               |
| 排队序号 queue_no         | INT               | 联系属性，同书内递增         |
| 到书日期 *available_date* | DATETIME          | 副本归还时填写            |
| 状态 status             | VARCHAR(10) CHECK | 排队中/已到书/已完成/已取消/超时 |

### E8 罚款记录 Fine（**弱实体**，依附借阅记录）

| 属性                | 类型                | 说明             |
| ----------------- | ----------------- | -------------- |
| 罚款编号 fine_id      | **PK** INT        |                |
| 借阅编号 borrow_id    | FK → 借阅记录（标识依赖）   | 1:1 弱实体        |
| 罚款金额 amount       | DECIMAL(6,2)      | 逾期天数×0.10（R04） |
| 产生日期 fine_date    | DATETIME          |                |
| 缴纳日期 *pay_date*   | DATETIME          | 可空=未缴          |
| 状态 status         | VARCHAR(10) CHECK | 未缴/已缴（R05）     |
| 经办馆员 librarian_id | FK → 管理员          | 登记缴纳的人         |

### E9 管理员 Librarian

| 属性              | 类型                   | 说明       |
| --------------- | -------------------- | -------- |
| 工号 librarian_id | **PK** VARCHAR(20)   |          |
| 姓名 name         | VARCHAR(50) NOT NULL |          |
| 登录密码 password   | VARCHAR(100)         | 建议哈希存储   |
| 角色 role         | VARCHAR(10) CHECK    | 馆员/系统管理员 |

## 3. 联系清单（7 条核心联系）

| # | 联系名 | 实体对         | 基数      | 联系属性            | 参与约束                          |
| - | --- | ----------- | ------- | --------------- | ----------------------------- |
| 1 | 属于  | 读者 — 读者类型   | **N:1** | —               | 读者全参与（每读者必有类型）                |
| 2 | 属于  | 书目 — 图书分类   | **N:1** | —               | 书目全参与                         |
| 3 | 拥有  | 书目 — 馆藏副本   | **1:N** | —               | 副本全参与（无书目则无副本）                |
| 4 | 借阅  | 读者 — 馆藏副本   | **M:N** | 借出/应还/归还日期、续借次数 | 实体化为借阅记录                      |
| 5 | 经办  | 管理员 — 借阅记录  | **1:N** | —               | 借阅全参与（每笔必有经办人，R09）            |
| 6 | 产生  | 借阅记录 — 罚款记录 | **1:1** | —               | 罚款**弱实体**，标识依赖借阅；罚款全参与、借阅部分参与 |
| 7 | 预约  | 读者 — 书目     | **M:N** | 预约日期、排队序号       | 实体化为预约记录                      |

### 3.1 PowerDesigner 图上 9 条连线的基数标注（对照表）

> 上表是"概念层 7 条联系"；CDM 图把借阅、预约两条 M:N 实体化后拆成 4 条 1:N，所以图上共 **9 条连线**。每条连线的菱形旁都写有基数文字，与线两端的乌鸦脚符号（○=0、|=1、三叉=N）一一对应。答辩时指着图逐条念即可。

| 图上连线显示名 | 两端实体 | 图上基数文字 | 含义（念给老师听） |
|---|---|---|---|
| 属于 1:N | 读者类型 — 读者 | **1:N** | 一个读者类型下有 N 个读者；一个读者只属 1 个类型 |
| 属于 1:N | 图书分类 — 书目 | **1:N** | 一个分类下有 N 种书目；一种书目只属 1 个分类 |
| 拥有 1:N | 书目 — 馆藏副本 | **1:N** | 一种书目有 N 个物理副本；一个副本只属 1 种书目 |
| 发起 1:N (原M:N) | 读者 — 借阅记录 | **1:N** | 一个读者可发起 N 条借阅记录；一条记录只属 1 个读者 |
| 被借 1:N (原M:N) | 馆藏副本 — 借阅记录 | **1:N** | 一个副本历史上有 N 条借阅记录；一条记录只对应 1 个副本 |
| 经办 1:N | 管理员 — 借阅记录 | **1:N** | 一个管理员经办 N 笔借阅；一笔借阅只有 1 个经办人 |
| 产生 1:1 弱实体 | 借阅记录 — 罚款记录 | **1:1** | 一笔借阅最多产生 1 条罚款；罚款必须依附 1 笔借阅（弱实体） |
| 提交 1:N (原M:N) | 读者 — 预约记录 | **1:N** | 一个读者可提交 N 条预约；一条预约只属 1 个读者 |
| 被预约 1:N (原M:N) | 书目 — 预约记录 | **1:N** | 一种书目被 N 个读者预约；一条预约只针对 1 种书目 |

**为什么图上标 1:N 而不是 M:N？** 借阅（读者×副本）和预约（读者×书目）在**概念层是 M:N**，但因为我们把它实体化成了"借阅记录""预约记录"两张表（带日期、排队序号等属性），落到图上就是各端点对实体化表的 1:N。标注里保留"(原M:N)"字样，就是提醒读者这两条线合起来对应概念层的 M:N 联系——答辩时被问"你的 M:N 去哪了"，指着这四条线解释即可。

## 4. 全局 ER 图（mermaid 预览版）

> 用 mermaid.live 渲染快速预览；正式版用 PowerDesigner CDM 绘制。  
> mermaid 的 erDiagram 表达的是"联系实体化"后的结构，菱形 M:N 联系的教材画法见 6.2。

```mermaid
erDiagram
    READER_TYPE ||--o{ READER : "属于 N:1"
    CATEGORY ||--o{ BOOK : "属于 N:1"
    BOOK ||--o{ BOOK_COPY : "拥有 1:N"
    READER ||--o{ BORROW_RECORD : "发起"
    BOOK_COPY ||--o{ BORROW_RECORD : "被借 M:N实体化"
    LIBRARIAN ||--o{ BORROW_RECORD : "经办 1:N"
    BORROW_RECORD ||--o| FINE : "产生 1:1弱实体"
    READER ||--o{ RESERVATION : "提交"
    BOOK ||--o{ RESERVATION : "被预约 M:N实体化"

    READER {
        int reader_id PK
        varchar reader_no UK
        varchar name
        varchar status
    }
    READER_TYPE {
        int type_id PK
        varchar type_name
        int max_books
        int loan_days
        int max_renew
    }
    BOOK {
        varchar isbn PK
        varchar title
        varchar author
        varchar publisher
    }
    CATEGORY {
        varchar category_id PK
        varchar category_name
    }
    BOOK_COPY {
        varchar barcode PK
        varchar isbn FK
        date in_date
        varchar status
    }
    BORROW_RECORD {
        int borrow_id PK
        int reader_id FK
        varchar barcode FK
        datetime borrow_date
        date due_date
        datetime return_date
        int renew_count
        int librarian_id FK
    }
    RESERVATION {
        int resv_id PK
        int reader_id FK
        varchar isbn FK
        int queue_no
        varchar status
    }
    FINE {
        int fine_id PK
        int borrow_id FK
        decimal amount
        varchar status
    }
    LIBRARIAN {
        varchar librarian_id PK
        varchar name
        varchar role
    }
```

**渲染结果（mermaid 预览版）**：

![全局ER图-mermaid预览版](ER图_mermaid.png)

**正式版（PowerDesigner CDM）**：

![全局ER图-PowerDesigner CDM](ER图_PowerDesigner.png)

> 两张图对照看：上图是 mermaid 快速预览（表级结构），下图是 PowerDesigner 正式版。

## 5. 四个关键设计决策

### 决策 1：书目与副本为什么分两个实体？（R08）

《数据库系统概论》馆藏 5 本：它们共享书名/作者/ISBN，但**每本有独立条码和借出状态**。合并会导致"借的是哪一本"无法表达。分离后借阅联系精确到物理副本——这是 GitHub 主流项目（Book/BookInstance 模式）的标准做法。

### 决策 2：罚款记录为什么是弱实体？

罚款**依附于具体借阅事件**而存在：没有借阅就没有逾期，其标识需要借阅编号参与（UFV COMP230 项目同款设计）。PowerDesigner 中画法：Fine 实体勾选 **Dependent**，联系从 BorrowRecord 指向 Fine 并设 1:1。

### 决策 3：预约为什么挂在"书目"而不是"副本"？

读者预约时**全部副本已借出，无法预知哪本先还**——所以预约联系读者×书目（M:N），等某个副本归还时，系统才把那个具体副本置为"预约保留"。若挂在副本上，"预约《概论》这本书"将无法表达。

### 决策 4：读者类型为什么独立成实体？（R01）

借阅额度规则是**数据不是代码**：本科生 5 册/30 天、研究生 10 册/45 天——改规则只改一行数据，不改程序。这就是"业务规则数据化"。







