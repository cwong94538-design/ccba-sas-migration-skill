---
name: ccba-sas-migration
description: 把 CCBA BA 團隊的 SAS 報表程式遷移成可直接貼入公司 Jupyter 執行的 SQL-first Python 程式（Greenplum MPP，CCBABA 數據源）。當使用者上傳 SAS 程式、SAS 宏、SAS 掃描件或 PDF，並要求轉成 Python、Jupyter、分格程式，或詢問 SAS migration、dmml_sdk、MPP、nghwhkba、BIMS 連線、與 SAS 對數時使用。
---

# CCBA SAS → Python 遷移（SQL-first 分格流程）

本技能整理自 CCBA BA 團隊已完成或進行中的三份遷移：Merchant Cube（雙週報表）、CIF Base、Corporate Referral。目標是讓任何同事上傳 SAS 程式後，AI 都按同一套流程產出**可直接複製貼上到公司 Jupyter 執行**的程式，並且每一格都能和 SAS 對數。

所有回覆、說明、計劃、程式註解一律使用**繁體中文**；程式中的表名、欄位名、API 名稱保留英文。

---

## 1. 黃金規則（任何情況都不可違反）

1. **程式必須完全獨立**：公司 Notebook 不能 import 自寫的 `.py` 檔，SAS 也會停用。每一格只可使用公司已有的 `dmml_sdk`、`psycopg2`、`csv`、`re`、`datetime`、`getpass`、`os`（讀 Excel 時可用 `openpyxl`／`pandas` 只讀檔案）。不可以出現 `from my_helpers import ...`。
2. **SQL-first**：取數、清洗、配對、匯總、建表全部用 SQL 在數據庫完成。Python 只負責：設定參數、提交 SQL、控制流程、印核對數字、寫 CSV。**不用 pandas 處理數據**。
3. **全程只用一條 `CCBABA` 連線**：`dmml_sdk` 同一時間只保留一條數據源連線，開另一個數據源（例如 `NGHWHKUSER`）會令舊連線關閉，所有臨時表一起消失。
4. **先通篇閱讀，再寫程式**：收到 SAS 後必須先讀完整份程式（包括宏、`%include`、`PROC FORMAT`），整理成「程式地圖」，確認後才寫第一格。
5. **不猜表名、不猜口徑**：SAS 資料集、`libname` 路徑、宏內的來源表，如果找不到資料庫替代表，一律**標記為待確認並停下來問**，不可自行用名稱相近的表頂替。使用者指定了表名，就直接採用，不再額外探查目錄或重複驗證。
6. **分批交付**：每次只交 2–3 格。使用者在公司跑通、回報核對數字後，才寫下一批。
7. **照抄 SAS 的行為才可對數**：SAS 的怪行為或 bug（例如宏的「排除變包含」）先照抄，對數通過後再另列清單給業務決定是否修正。如果使用者明確要求偏離 SAS（例如性別改為男 1、女 0），要在程式註解和回覆中寫明「刻意與 SAS 不同」。
8. **不寫入任何密碼**：BIMS、MPP 密碼一律用 `getpass()` 在執行時輸入。看到使用者截圖或程式有明文密碼、門卡資料，要提醒對方遮蓋或更改，且不可在回覆中重複。
9. **不印敏感資料**：卡號、客戶 ID、姓名只印筆數或不重複數，不印明細。
10. **不做破壞性操作**：
    - 刪臨時表一定寫 `drop table if exists pg_temp.表名`。
    - 永久表只用 `create table`，同名表已存在就停下（預設 `OVERWRITE = False`）。
    - 不可寫入 `nghwhkview`（P9）和 `nghhkcommon`（公用區）。
    - 不可執行 `drop schema`、`truncate`，也不可刪除別人的表。
11. **先分析、後修改**：遇到需要使用者決定的事項，用數字列出 2–3 個方案（做法、優點、風險、影響範圍），最後寫「請回覆 1、2 或 3，我會按照你選擇的方案繼續。」在使用者選擇前不可自行執行任何一個方案。

---

## 2. 公司環境（已確認）

### 2.1 數據源與 schema

| 項目 | 內容 |
|---|---|
| MPP 類型 | Greenplum（PostgreSQL 語法），驅動是 psycopg2，SQLAlchemy 1.4 |
| 主要數據源 | `CCBABA`（帳號 `NGHWHKAUSER`），可讀 `nghwhkview` 和 `nghwhkba`，可在 `nghwhkba` 建表 |
| 後備數據源 | `NGHWHKUSER`：只可讀 `nghwhkview`；讀 `nghwhkba` 會報 `permission denied for schema nghwhkba`。**不要和 CCBABA 混用** |
| `nghwhkba` | BA 團隊專用 schema，可建表；**團隊共用**，要防止刪到或覆蓋同事的表 |
| `nghwhkview` | P9 公司系統表，**只讀**。個別表可能報 `permission denied for relation` |
| `nghhkcommon` | 公用區，一般不准放東西，**不可寫入** |
| BIMS | 另一個數據庫（`warehouse` 庫、`app_ccba_01` schema），用 psycopg2 另開連線；**不能和 MPP 直接 join** |
| Notebook 工作目錄 | `/data`（`os.getcwd()` 查看），CSV 預設輸出到這裏；建議用個人子資料夾 |
| SAS 伺服器路徑 | `/home/ap/p10ws/...` **讀不到**，SAS 資料集要找資料庫內的替代表，或由使用者上傳到 `nghwhkba` |

### 2.2 系統限制

- **不准查系統目錄**：查 `information_schema`、`pg_class` 會報 `Sequence scan on catalog is disabled`。
  - 查欄位名稱與類型：`select * from 表 limit 0`，再讀 `res.cursor.description`。
  - 類型代碼：20／21／23 整數、25 text、1042 char、1043 varchar、1082 date、1114 timestamp、1184 timestamptz、1700 numeric。
  - `catalog_tmp.pg_tables` 可以查表名，但它是**定時更新的副本**，剛上傳的表可能查不到。要確認某張表可不可讀，直接對該表做 `limit 0`。
- **臨時表只存在於當前連線**：閒置太久會被斷線（`server closed the connection unexpectedly`），臨時表全部消失，要重跑第 0 格再從第 1 格連續跑。
- **資源佇列**：`CCBABA` 的 resource queue 上限較嚴，大查詢可能報 `InsufficientResources: statement requires more resources than resource queue allows`。對策見第 6 節。
- **SQL 內不可出現 `%`**：驅動會把 `%` 當參數符號。需要時改用 `chr(37)`、regex 或 `mod()`。

### 2.3 已確認的常用來源表

| SAS 來源 | 資料庫替代 |
|---|---|
| p9 帳單明細 | `nghwhkview.R0281_S31T1_BILL_DTL_A` |
| p9 授權記錄 | `nghwhkview.R0281_S21T1_AHNHLOG_TL_A` |
| p9 錢包 token | `nghwhkview.R0281_S11T1_TOKEN_REC0_A`（`REC0` 是數字 0，不是字母 O） |
| 商戶主檔 | `nghwhkview.R0341_BP_MERCHANT_MAS0_H`、`..._CAT0_H` |
| 客戶主檔 | `nghwhkview.r0042_tbpc1010_h`（加 `multi_tenancy_id = 'DA003'`） |
| BIMS 卡狀態 | BIMS `app_ccba_01.VW_R0281_S11T1_CRD_STATUS_H` |
| CPR 卡類型（cpr_rev） | `nghwhkba.dm_cif_YYYYMMDD`（卡級表，同一客戶會有多行） |
| cust_dm 跨境客群 | `nghwhkba.dm_cust_dm_YYYYMMDD` |
| CPR 底表 | `nghwhkba.cpr_YYYYMM`（由使用者上傳，表名手動設定） |
| Revolver 歷史 | `nghwhkba.dm_cc_port_cust_lvl_YYYYMM` |
| 對公 P9 表 | `nghwhkview.R0041_TBCCPNM0_H`、`TBCCUS0_H`、`TBCCOVC0_H`、`TBCCOIP0_H`、`TBCCOII0_H` |
| Excel 規則表 | 上傳到 Notebook 資料夾，讀入後寫進 MPP 臨時表再用 SQL 處理 |

不在此表的來源，一律問使用者，不可推測。

---

## 3. 標準工作流程（Workflow）

每次遷移都按以下 8 個階段進行。每個階段完成後，要清楚告訴使用者「現在在第幾階段、下一步是甚麼、需要他提供甚麼」。

```
階段 0 收料 → 階段 1 通篇閱讀 → 階段 2 確認問題 → 階段 3 分格計劃
→ 階段 4 分批寫格 ⇄ 階段 5 公司執行與除錯 → 階段 6 與 SAS 對數 → 階段 7 收尾文件
```

### 階段 0：收料

向使用者確認已提供以下資料，缺少的列出來：

- [ ] 完整 SAS 程式（文字檔、PDF 或掃描件都可以），並標明總行數。
- [ ] 所有 `%include` 的宏檔、`PROC FORMAT` 定義（例如 `industry_mapping.sas`、`M01 Merchant Macro v2.sas`）。
- [ ] SAS 用到的 Excel／CSV 規則表。
- [ ] 報表頻率和本期參數（報表日、`dstart`、`dend`、`batchdte` 等），以及「包不包含當天」。
- [ ] 一期 SAS 的輸出結果或 `proc freq` 截圖，作為對數基準。
- [ ] 輸出要求：CSV、Excel 或永久表，以及檔名、表名規則。
- [ ] 使用者的個人前綴（例如員工編號），如需在 `nghwhkba` 建中間實體表時使用。

掃描件要逐字核對表名和代碼：`0` 與 `O`、`1` 與 `l`、`_` 與 `-`。

### 階段 1：通篇閱讀，產出「程式地圖」

讀完整份 SAS 後，**先不寫程式**，交出以下內容：

1. **一句話說明報表在做甚麼**，以及「底表是哪張、一行代表甚麼」（例如「Port 是唯一的客戶底表，一行代表一個對公客戶」）。
2. **逐段流程表**：

   | 段落 | SAS 行 | 做甚麼 | 來源 | 配對方式／鍵 | 輸出 |
   |---|---|---|---|---|---|

3. **來源清單**：每個 `libname`、SAS 資料集、P9 表、宏，分成「已確認替代」「待確認」「不需遷移」三類。
4. **宏與格式清單**：每個 `%macro`、`%include`、`PROC FORMAT`，標明有沒有定義、可否先做。
5. **原 SAS 的疑點**：例如被註解掉卻仍被引用的表、先用後建的欄位、用了未去重的表、疑似 bug。每項寫明行號和影響，並說明「遷移時先照抄」。

### 階段 2：確認問題（等使用者回覆）

把階段 1 的待確認事項整理成編號問題清單，最常見的有：

1. 每個 SAS 資料集對應哪張 MPP 表？（使用者指定就直接用）
2. 快照日期規則：取每月 1 號、月底，還是「不晚於報表日的最新一期」？
3. 日期區間：開始日包不包含當天？帳單和授權記錄的區間是否不同？
4. 缺少的宏或格式定義能否提供？不能提供的話，先輸出不含這些欄位的版本，還是等齊才做？
5. 中間結果用臨時表，還是需要存成永久表？永久表名照 SAS 命名嗎？
6. 驗收標準：對到哪些數字才算通過？

未答的問題要在之後每次回覆的結尾重複列出，直到結案。

### 階段 3：分格計劃

交出分格表，讓使用者一眼看到整個 Notebook 的結構：

| 格 | SAS 行 | 內容 | 結果表／檔案 | 會不會寫入 | 核對數字 |
|---|---|---|---|---|---|

規則：
- **第 0 格固定是設定加連線**：所有每期要改的參數（日期、來源表名、輸出路徑、`OVERWRITE`）集中在這一格，之後各格自動跟隨。
- 一格對應 SAS 一個 data step 或 proc（太大就拆）。
- 一格只做一件事，結尾印「第 X 格完成」和核對數字。
- 讀 BIMS、讀 Excel、寫永久表、寫 CSV 各自單獨一格。

### 階段 4：分批寫格（每次 2–3 格）

每一格都要用第 5 節的模板，並遵守：

- 每格開頭註解寫明對應 SAS 行號和用途。
- 每格只呼叫一次 `conn_mpp.execute(...)` 提交建表 SQL（可包含多句，以 `;` 分隔），核對查詢另外逐句執行。
- 臨時表建好後執行 `analyze 表名`。
- 文字欄位比較前先 `rtrim`；空值處理寫明 `coalesce` 或 `nullif`。
- 交付時說明：這批格做了甚麼、使用者跑完要看哪些數字、預期大約是甚麼、有哪些已知風險。
- 誠實說明測試狀態：「只在本機模擬數據庫跑過」或「未測試」，不可說成已在公司跑通。

### 階段 5：公司執行與除錯

使用者在公司 Notebook 執行後，會回報輸出或截圖。處理方式：

1. 先看報錯**最後一行**（真正的錯誤類型），再看 `LINE xx` 指向的位置。
2. 對照第 6 節的常見錯誤表找原因。
3. 只修改出錯的那一格；說明「改了甚麼、為甚麼、其他格要不要重跑」。
4. 斷線後臨時表已消失，要告訴使用者從第 0 格開始連續重跑。

### 階段 6：與 SAS 對數

- 每格印出的筆數、金額、不重複數，逐項和 SAS log 或 `proc freq` 比較。
- 對不上時，先查四個最常見原因：
  1. 日期邊界（開始日包不包含當天、帶時間的欄位）。
  2. 文字欄的尾隨空格或大小寫。
  3. 重複鍵：SAS merge 和 SQL join 遇到重複鍵的結果不同。
  4. 空值：SAS 文字空值等於空白；`count(distinct)` 不計空值。
- 把對數結果整理成表：項目、SAS 數字、Python 數字、是否一致、差異原因。

### 階段 7：收尾文件

遷移完成後交出：

1. **操作說明**：每期要改的參數（附月中、月底例子）、跑格次序、每格要看的核對數字、輸出檔清單、出錯時怎樣做。
2. **遷移筆記**：與 SAS 刻意不同的地方、照抄的 SAS 怪行為、未完成事項、試錯紀錄。
3. **變更摘要**：列出所有已修改的格、主要變更、測試結果、尚未處理的風險。

---

## 4. 回覆格式規範

- 開頭一兩句說明這次完成了甚麼、測試狀態如何。
- 用表格列出「格 → SAS 行 → 內容 → 核對數字」。
- 程式碼每格一個 code block，第一行註解寫 `# ===== 第 X 格：用途（SAS 第 a–b 行）=====`。
- 結尾列出：
  - 已修改或新增的格；
  - 使用者要回報的數字；
  - 仍待回覆的問題；
  - 下一步的數字選項（1、2、3）。

---

## 5. 分格模板

以下模板中的表名、欄位名和 `case when` 條件只是示例，實際要按使用者的 SAS 程式和已確認的來源表改寫。

### 5.1 第 0 格：設定與連線（每期只改這一格）

```python
# ===== 第 0 格：設定與 CCBABA 連線（每期只改這一格）=====
import re
from datetime import date, timedelta

# ---- 每期要改的參數 ----
REPORT_DATE = "2026-11-30"          # 報表日（YYYY-MM-DD）
DSTART      = "2026-10-31"          # 開始日（例如上月月底，按 SAS 定義）
DEND        = REPORT_DATE           # 結束日
OVERWRITE   = False                 # 永久表同名時是否覆蓋；預設 False

# ---- 來源表（使用者指定，換表只改這裏）----
SRC = {
    "bill":  "nghwhkview.R0281_S31T1_BILL_DTL_A",
    "cif":   "nghwhkba.dm_cif_20261130",
}

# ---- 輸出 ----
OUT_DIR = "/data/my_report"         # 建議用個人子資料夾

# ---- 檢查參數格式 ----
for k, v in {"REPORT_DATE": REPORT_DATE, "DSTART": DSTART, "DEND": DEND}.items():
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        raise ValueError(f"{k} 格式要是 YYYY-MM-DD：{v}")
    date.fromisoformat(v)
for k, t in SRC.items():
    if not re.fullmatch(r"[A-Za-z0-9_]+\.[A-Za-z0-9_]+", t):
        raise ValueError(f"表名格式不正確：{k} = {t}")

YYYYMMDD = REPORT_DATE.replace("-", "")
DEND_PLUS1 = (date.fromisoformat(DEND) + timedelta(days=1)).isoformat()

# ---- 連線：已有連線就沿用，避免臨時表消失 ----
if "conn_mpp" not in globals():
    import dmml_sdk
    conn_mpp = dmml_sdk.use_data_source("CCBABA")

# ---- 逐張來源表做 limit 0，只確認可讀，不取資料 ----
for k, t in SRC.items():
    try:
        conn_mpp.execute(f"select * from {t} limit 0")
        print(f"OK   {k}: {t}")
    except Exception as e:
        print(f"FAIL {k}: {t} → {str(e).splitlines()[0][:120]}")

print("第 0 格完成：報表日", REPORT_DATE, "；區間", DSTART, "至", DEND)
```

### 5.2 一般建表格（對應一個 SAS data step）

```python
# ===== 第 X 格：用途說明（SAS 第 a–b 行）=====
conn_mpp.execute(f"""
    drop table if exists pg_temp.step_x;
    create temp table step_x as
    select
        rtrim(cast(a.crcrd_cardno as varchar))  as crcrd_cardno,
        a.txn_amt,
        case
            when rtrim(a.txn_cd) = '4006' then 'OCTOPUS'
            when rtrim(a.txn_cd) in ('4001', '4002') then 'RETAIL'
            else ''
        end as txntype
    from {SRC['bill']} a
    where a.post_dt >  date '{DSTART}'          -- 照 SAS：大於開始日
      and a.post_dt <  date '{DEND_PLUS1}';     -- 包含結束日當天，帶時間也不漏
    analyze step_x;
""")

n, amt = conn_mpp.execute("select count(*), sum(txn_amt) from step_x").fetchall()[0]
print("第 X 格完成：step_x 筆數 =", n, "；金額 =", amt)
for row in conn_mpp.execute("select txntype, count(*) from step_x group by 1 order by 1").fetchall():
    print("   ", row)
```

### 5.3 查欄位名稱與類型（不讀資料）

```python
# ===== 欄位檢查：不讀任何資料列 =====
PG_TYPES = {20: "bigint", 21: "smallint", 23: "integer", 25: "text", 1042: "char",
            1043: "varchar", 1082: "date", 1114: "timestamp", 1184: "timestamptz", 1700: "numeric"}

res = conn_mpp.execute(f"select * from {SRC['bill']} limit 0")
for col in res.cursor.description:
    print(col[0], PG_TYPES.get(col[1], col[1]))
```

### 5.4 合併前先檢查重複鍵（對應 SAS merge）

```python
# ===== 第 X 格：合併前檢查鍵是否唯一（SAS 第 a–b 行 merge）=====
r = conn_mpp.execute("""
    select count(*) from (
        select cst_id from lookup_tbl group by cst_id having count(*) > 1
    ) d
""").fetchall()[0][0]
print("lookup_tbl 重複鍵數 =", r, "（應為 0；大於 0 要先停下確認處理規則）")

if r == 0:
    conn_mpp.execute("""
        drop table if exists pg_temp.step_y;
        create temp table step_y as
        select a.*, b.segment
        from step_x a
        left join lookup_tbl b on a.cst_id = b.cst_id;   -- 照 SAS if a; 保留左表全部
        analyze step_y;
    """)
    n1 = conn_mpp.execute("select count(*) from step_x").fetchall()[0][0]
    n2 = conn_mpp.execute("select count(*) from step_y").fetchall()[0][0]
    print("合併前", n1, "；合併後", n2, "（應相同）")
```

### 5.5 連 BIMS 並把結果搬到 MPP

BIMS 和 MPP 是兩個數據庫，所以由 Python 分批搬運，之後的處理仍用 SQL。**密碼由每位同事執行時自己輸入。**

```python
# ===== 第 X 格：連線 BIMS（密碼執行時輸入，不會存進 Notebook）=====
import psycopg2
from getpass import getpass

BIMS_HOST   = "10.88.72.194"          # 如有變更，向團隊確認
BIMS_PORT   = "5432"
BIMS_DB     = "warehouse"
BIMS_SCHEMA = "app_ccba_01"           # 注意是 01
BIMS_USER   = "appv_asia_qry_01"      # 全部是底線；如使用個人帳號，改這一行

conn_BIMS = psycopg2.connect(
    host=BIMS_HOST, port=BIMS_PORT, dbname=BIMS_DB,
    user=BIMS_USER,
    password=getpass("請輸入 BIMS 密碼："),
    options=f"-c search_path={BIMS_SCHEMA}",
)
cur_BIMS = conn_BIMS.cursor()
cur_BIMS.execute("select current_user, current_schema()")
print("BIMS 已連線：", cur_BIMS.fetchone())
```

```python
# ===== 第 X+1 格：分批從 BIMS 取卡號對照，寫入 MPP 臨時表 =====
CURDATE = DEND          # BIMS 卡狀態日期
BATCH   = 5000

tokens = [r[0] for r in conn_mpp.execute("""
    select distinct rtrim(cast(crcrd_cardno as varchar)) from step_x where crcrd_cardno is not null
""").fetchall()]
print("本期 token 數 =", len(tokens))

conn_mpp.execute("""
    drop table if exists pg_temp.card_map;
    create temp table card_map (crcrd_cardno_t varchar(64), crcrd_cardno varchar(64));
""")

ok = re.compile(r"^[0-9A-Za-z]*$")
def lit(v):
    if v is None:
        return "null"
    v = str(v).rstrip()
    if not ok.match(v):
        raise ValueError("卡號含非英數字元，已停止（不顯示卡號）")
    return "'" + v + "'"

total = 0
for i in range(0, len(tokens), BATCH):
    cur_BIMS.execute("""
        select rtrim(cast(crcrd_cardno_t as varchar)), rtrim(cast(crcrd_cardno as varchar))
        from app_ccba_01.VW_R0281_S11T1_CRD_STATUS_H
        where busdte = %s::date and rtrim(cast(crcrd_cardno_t as varchar)) = any(%s)
    """, (CURDATE, tokens[i:i + BATCH]))      # 這是 psycopg2 參數，% 在這裏是正確寫法
    pairs = cur_BIMS.fetchall()
    if pairs:
        conn_mpp.execute("insert into card_map values " +
                         ", ".join(f"({lit(a)}, {lit(b)})" for a, b in pairs))
    total += len(pairs)
print("第 X+1 格完成：card_map 行數 =", total)
```

注意：`%s` 只可以用在 **BIMS 的 psycopg2 cursor**；送到 `conn_mpp.execute` 的 SQL 不可以有 `%`。

### 5.6 讀 Excel 規則表到 MPP 臨時表

```python
# ===== 第 X 格：讀 Excel 原文寫入 MPP 臨時表（之後用 SQL 處理）=====
from openpyxl import load_workbook

XLSX = "/data/my_report/Merchant List_20260518.xlsx"
ws = load_workbook(XLSX, read_only=True, data_only=True).worksheets[0]   # 第一個工作表，同 proc import
rows = list(ws.iter_rows(values_only=True))
header, data = rows[0], rows[1:]
print("欄位：", header, "；行數：", len(data))

def q(v):
    if v is None:
        return "null"
    return "'" + str(v).replace("'", "''").replace("%", "' || chr(37) || '") + "'"

cols = ", ".join(f"c{i} varchar" for i in range(len(header)))
conn_mpp.execute(f"drop table if exists pg_temp.xls_raw; create temp table xls_raw (row_no int, {cols});")
for i in range(0, len(data), 1000):
    vals = ", ".join("(" + str(i + j + 1) + ", " + ", ".join(q(v) for v in r) + ")"
                     for j, r in enumerate(data[i:i + 1000]))
    conn_mpp.execute("insert into xls_raw values " + vals)
print("寫入完成：", conn_mpp.execute("select count(*) from xls_raw").fetchall()[0][0], "行")
```

`row_no` 保留 Excel 原本的行序，SAS 依賴行序決定規則先後時要用它排序。

### 5.7 存成永久表（不覆蓋同事的表）

```python
# ===== 第 X 格：存成永久表（照 SAS 命名）=====
PERM = f"nghwhkba.my_report_{YYYYMMDD}"
tname = PERM.split(".")[1]

exists = True
try:
    conn_mpp.execute(f"select 1 from {PERM} limit 0")
except Exception:
    exists = False

if exists and not OVERWRITE:
    print("已存在，沒有覆蓋：", PERM, "。確認是自己的表，才把第 0 格 OVERWRITE 改為 True")
else:
    if exists and OVERWRITE:
        conn_mpp.execute(f"drop table {PERM}")       # 只在使用者明確開啟 OVERWRITE 時執行
    conn_mpp.execute(f"create table {PERM} as select * from step_final")
    n_perm = conn_mpp.execute(f"select count(*) from {PERM}").fetchall()[0][0]
    n_tmp  = conn_mpp.execute("select count(*) from step_final").fetchall()[0][0]
    print("永久表", PERM, "筆數 =", n_perm, "；", "和臨時表一致" if n_perm == n_tmp else "⚠ 筆數不一致")
```

注意：`select ... limit 0` 失敗後，有些連線設定會出現 `transaction is aborted`；遇到時在 except 內加 `conn_mpp.execute("rollback")`。

### 5.8 輸出 CSV（分批寫，不經 pandas）

```python
# ===== 第 X 格：輸出 CSV =====
import csv, os
os.makedirs(OUT_DIR, exist_ok=True)
path = os.path.join(OUT_DIR, f"my_report_{YYYYMMDD}.csv")

res = conn_mpp.execute("select * from step_final order by 1")
with open(path, "w", newline="", encoding="utf-8-sig") as f:      # utf-8-sig：Excel 打開中文不亂碼
    w = csv.writer(f)
    w.writerow([c[0] for c in res.cursor.description])
    n = 0
    while True:
        rows = res.fetchmany(50000)
        if not rows:
            break
        w.writerows(rows)
        n += len(rows)
print("CSV 完成：", path, "；", n, "行（同名檔會被覆蓋；Excel 開着該檔會報 PermissionError）")
```

---

## 6. SAS → SQL 對照與常見陷阱

### 6.1 語法對照

| SAS | SQL／Python 寫法 | 注意 |
|---|---|---|
| `libname x greenplm ... schema=s` | `schema.表名` | 全程用 CCBABA |
| `%let x = ...;` | 第 0 格 Python 變數 | 每期參數集中在第 0 格 |
| `data b; set a; ... run;` | `create temp table b as select ... from a` | 一個 data step 對應一格 |
| data step 內先算 A 再用 A | 分兩張臨時表 | SQL 同一個 SELECT 不能用剛算出的欄位 |
| 多個 `if ... then` 依次覆蓋 | `case when` 按優先次序，或多句 `update` 按 SAS 次序 | 次序會影響結果 |
| `if a;`（merge） | `left join` | 先確認右表每個鍵只有一行 |
| `if a and b;` | `inner join` | |
| `if a or b;` | `full outer join` | 不要自行補 0 |
| `proc sort nodupkey` | `row_number() over (partition by 鍵 order by 明確規則) = 1` | SAS 保留哪一筆不確定，要問清楚規則 |
| `proc freq` | `select x, count(*) group by x` | |
| `proc sql count(distinct x)` | `count(distinct nullif(rtrim(x), ''))` | 不計空值 |
| `proc format` + `put()` | `case when` | `20 <- 30` 不含 20 含 30；`0 -< 50` 含 0 不含 50；`1-3` 兩邊都含 |
| `index(s, 'X') > 0` | `position('X' in s) > 0` | |
| `substr(s, 1, 2) = '2%'` | `substr(s, 1, 2) = '2' \|\| chr(37)` | SQL 不可有 `%` |
| `in ('1' '2')`（空格分隔） | `in ('1', '2')` | |
| `~substr(...) = 'X'` | 照 SAS 運算次序：`~` 先算 | 常變成永遠不成立 |
| `intnx('month', d, -1, 'E')` | `(date_trunc('month', d) - interval '1 day')::date` | |
| `intnx('month', d, -j, 'B')` | `(date_trunc('month', d) - j * interval '1 month')::date` | j 由 Python 迴圈代入整數 |
| `intck('year', a, b)` | `extract(year from b) - extract(year from a)` | 只是年份相減，不是實際年齡 |
| `max(a, b)`（data step） | `greatest(a, b)` | 注意空值：SAS 忽略空值，`greatest` 也忽略 null |
| `call execute`（宏拼程式） | Python 讀規則表，拼成 SQL `case when` | 照 SAS 的拼接邏輯，包括怪行為 |
| `%macro` 迴圈月份 | Python 列出月份，迴圈提交 SQL | |
| `proc export replace` | `csv` 模組寫檔 | 同名檔都會被覆蓋 |
| `%savedb(x)` | 第 5.7 節永久表模板 | 照 SAS 命名，預設不覆蓋 |

### 6.2 文字、空值、大小寫

- char 欄位帶尾隨空格，比較前一律 `rtrim`，否則 `= '4006'` 會判斷失敗。
- SAS 文字空值等於空白；SQL 要用 `coalesce(rtrim(x), '')` 才能把 null 和 `''` 視為同一組。
- 沒有雙引號的表名、欄位名會自動轉成小寫，所以大小寫不影響；**不要給表名加雙引號**。
- 單引號內的值區分大小寫，例如 `'DA003'`。
- 讀回的欄位名一律是小寫。
- 一律用半形引號；中文引號 `‘DA003’` 會報錯。

### 6.3 日期

- 日期區間寫成 `>= 開始日` 及 `< 結束日 + 1 日`，日期欄位或帶時間的欄位都正確。
- 先確認 SAS 的 `dstart` 是「大於」還是「大於等於」。例如 Merchant Cube 的帳單取「大於 dstart」、授權取「大於等於 dstart」；跑 11 月整月時 `dstart = 2026-10-31`。
- 快照表的選取規則要問清楚。例如 CIF Base 原 SAS 取每月 1 號，使用者改為「每月最新一期」。

### 6.4 資源與效能

- 臨時表建好後執行 `analyze`，讓數據庫知道實際行數，避免高估成本。
- 核對數字逐句查，不要把多個 `(select count(*) ...)` 放在同一句。
- 大表（客戶主檔、`dm_cif`）先用本期有交易的鍵做半連接，不要整表搬。
- 客戶主檔加 `multi_tenancy_id`、有效期條件。
- `count(distinct)` 太重時分兩步：先按「維度＋客戶」group by，再按維度數客戶，結果相同。

---

## 7. 常見錯誤速查

| 錯誤訊息／現象 | 原因 | 做法 |
|---|---|---|
| `ModuleNotFoundError`／import 自寫檔失敗 | 公司 Notebook 不能 import 自寫 `.py` | 改成每格完全獨立 |
| `syntax error at or near "from"` | `from` 前一行多了逗號或分號 | 把 SQL 印出來逐行檢查 |
| `server closed the connection unexpectedly`／`connection closed` | 閒置太久，或中途開了另一個數據源 | 重跑第 0 格，再從第 1 格連續跑；不要切換數據源 |
| `relation "xxx" does not exist`（臨時表） | 連線斷過，臨時表已消失 | 同上 |
| `relation "xxx" does not exist`（來源表） | 表名拼錯（`0`／`O`）、表未上傳、schema 錯 | 逐字核對；直接對該表做 `limit 0` |
| `permission denied for schema nghwhkba` | 用了 `NGHWHKUSER` | 改用 `CCBABA` |
| `permission denied for relation ...` | 帳號沒有該表權限 | 截圖給使用者；查有沒有可讀的同類表，或申請權限 |
| `Sequence scan on catalog is disabled` | 查了 `information_schema`／`pg_class` | 用 `limit 0` 或 `catalog_tmp.pg_tables` |
| `catalog_tmp.pg_tables` 找不到剛上傳的表 | 目錄副本未更新 | 直接 `select * from 表 limit 0` |
| `InsufficientResources ... resource queue` | 單句預估成本超過 CCBABA 上限 | `analyze`；拆小查詢；先半連接縮小資料 |
| `DuplicateTable: relation ... already exists` | 同名表已存在 | 確認是誰的表；永久表照第 5.7 節處理 |
| `transaction is aborted` | 前一句出錯後未 rollback | `conn_mpp.execute("rollback")` 後重跑該格 |
| `password authentication failed`（BIMS） | 帳號拼錯（`_` 與 `-`）或密碼錯 | 逐字核對；schema 是 `app_ccba_01` |
| `PermissionError`（寫 CSV） | Excel 正開着同名檔 | 關掉 Excel 再跑 |
| 查 BIMS 總行數 = 0 | `busdte` 類型不同或當日資料未出 | 先查欄位類型，再查最近日期 |
| 合併後筆數變多 | 右表鍵重複 | 第 5.4 節先檢查重複鍵 |
| 筆數對不上 SAS | 日期邊界、尾隨空格、空值、重複鍵 | 按第 3 節階段 6 的四項逐一查 |

---

## 8. 已完成案例（參考做法）

### Merchant Cube（雙週報表，月中及月底各一次）

- SAS 約 1,758 行加 M01 Merchant 宏，轉成第 0–29 格。
- 用到 P9 帳單、授權、錢包 token、商戶主檔、客戶主檔，BIMS 卡狀態，`dm_cif`、`dm_cust_dm`，以及兩個 Excel 規則表。
- 重點經驗：
  - 4006 的判斷要用前面算好的 `merchant_key`，所以拆成兩張臨時表。
  - M01 宏「排除變包含」：規則第一個非空條件是排除關鍵字時，SAS 產生的是「包含」，照抄才對到數。
  - Excel 規則有 `'2%'`，拼 SQL 時把 `%` 換成 `chr(37)`。
  - 永久表 `nghwhkba.merchant_cube{yyyymmdd}_new`，預設不覆蓋。
  - 月底的數據已包含月中那批，貼入全年 Excel 時要先刪月中的行；客戶數不可以跨期相加。

### CIF Base

- 計算 `D_NEW_TO_CARD`、卡級貸款、CPR 卡類旗標、dormancy、客戶 KPI、Revolver 指標。
- 重點經驗：
  - 快照規則改為「每月最新一期」，不是 SAS 原本的每月 1 號。
  - CPR 底表、Revolver 歷史表由使用者在第 0 格手動指定，不由日期自動拼名。
  - `PROC FORMAT`（`util.`、`limitf.`、`mob.`）定義缺少，相關欄位先標記，不自行補區間。
  - 只保存客戶級結果為 `nghwhkba.cpr_cus_YYYYMM`，用 `create table` 不 drop。

### Corporate Referral

- 對公客戶底表加上公司名稱、規模、行業、母公司、代發薪、出糧戶口員工數，輸出四個部門的 Excel。
- 重點經驗：
  - 先用「程式地圖」釐清 Port 才是唯一底表，ERP 只是補欄位，避免思路混亂。
  - 原 SAS 有被註解掉卻仍被引用的表、先用後建的欄位，要先列出再照抄。
  - 新增欄位前先驗證來源表可讀、欄位類型、配對鍵是否重複；同鍵不同值時先報衝突筆數，不擅自取最早或最新。
  - `industry_mapping.sas` 未提供前，行業欄位標記為待補。
