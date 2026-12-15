"""报告使用的证券代码格式与板块标签。保持原报告口径，不在这里筛选证券。"""

TRADABLE_BOARDS: frozenset[str] = frozenset({"沪主板", "深主板", "深主板(原中小板)"})


def normalize_ts_code(ts_code: str) -> str:
    """兼容带前缀及后缀的代码。"""
    s = ts_code.strip().upper()
    if "." in s:
        return s
    if len(s) >= 8 and s[:2] in ("SZ", "SH", "BJ"):
        mkt, num = s[:2], s[2:]
        return f"{num}.{mkt}"
    return s


def classify_board(ts_code: str) -> str:
    """只标注板块。回测样本和实盘展示分别消费该标签。"""
    code, _, suffix = str(ts_code).partition(".")
    if suffix == "BJ" or code.startswith(("43", "83", "87", "88", "92")):
        return "北交所"
    if suffix == "SH":
        if code.startswith(("688", "689")):
            return "科创板"
        if code.startswith("900"):
            return "沪B股"
        return "沪主板"
    if suffix == "SZ":
        if code.startswith(("300", "301")):
            return "创业板"
        if code.startswith(("002", "003", "004")):
            return "深主板(原中小板)"
        if code.startswith("200"):
            return "深B股"
        return "深主板"
    return "未知"
