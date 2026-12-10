"""可貼入 Jupyter 的 SAS 數值格式 → Greenplum SQL CASE 範例。"""


def _literal(label):
    # 避免在提交給驅動程式的 SQL 中放入百分號。
    return " || chr(37) || ".join(
        "'" + part.replace("'", "''") + "'" for part in label.split("%")
    )


def _case(rules, fallback):
    return "case " + " ".join(
        f"when {condition} then {_literal(label)}" for condition, label in rules
    ) + f" else {fallback} end"


def util(col):
    rules = [(f"{col} <= 0.1", "01) <=10%")]
    rules += [
        (f"{col} <= {i / 10:.1f}", f"{i:02d}) {(i-1)*10}%<-{i*10}%")
        for i in range(2, 11)
    ]
    rules.append((f"{col} > 1", "11) >100%"))
    return _case(rules, _literal("12) N/A"))


def limitf(col):
    rules = [(f"{col} is null or {col} = 0", "01) =0"),
             (f"{col} < 0", "00) Below 0")]
    bands = [(20000, "1-20K"), (40000, "21K-40K"), (60000, "41K-60K"),
             (80000, "61K-80K"), (100000, "81K-100K"), (125000, "101K-125K"),
             (150000, "126K-150K"), (200000, "151K<-200K"),
             (300000, "201K-300K"), (400000, "301K-400K")]
    rules += [(f"{col} <= {hi}", f"{i:02d}) {label}")
              for i, (hi, label) in enumerate(bands, 2)]
    rules.append((f"{col} > 400000", "12) 401K+"))
    return _case(rules, _literal("13) N/A"))


def mob(col):
    bands = [(1, 3), (4, 6), (7, 9), (10, 12), (13, 24),
             (25, 36), (37, 48), (49, 60)]
    rules = [(f"{col} between {lo} and {hi}", f"{i:02d}) {lo}-{hi}")
             for i, (lo, hi) in enumerate(bands, 1)]
    rules.append((f"{col} >= 61", "09) 60+"))
    return _case(rules, f"coalesce(cast(({col}) as text), '.')")
