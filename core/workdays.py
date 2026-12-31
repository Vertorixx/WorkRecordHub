"""工作日计算：周末与法定节假日规避、按任务周期推算截止日期。

规则约定（「工作日数」duration）:
  - 创建当天不算工作日，从下一个工作日开始数 N 个工作日，该日即截止日期
  - 例：周五创建、duration=1 → 下周一截止；周一创建、duration=1 → 周二截止
  - 周六/周日与法定节假日不计入工作日，自动顺延
"""
from datetime import date, timedelta

# ---------------------------------------------------------------------------
# 法定节假日（国务院公布的休假日，不含调休上班日——周末顺延已覆盖调休上班的情况）
# 数据来源：2026 / 2027 年节假日安排；后续可按官方公告追加
# ---------------------------------------------------------------------------
HOLIDAYS = {
    # ---- 2026 ----
    # 元旦
    "2026-01-01",
    # 春节（除夕至初七）
    "2026-02-16", "2026-02-17", "2026-02-18", "2026-02-19",
    "2026-02-20", "2026-02-21", "2026-02-22", "2026-02-23",
    # 清明节
    "2026-04-04", "2026-04-05", "2026-04-06",
    # 劳动节
    "2026-05-01", "2026-05-02", "2026-05-03",
    # 端午节
    "2026-06-19", "2026-06-20", "2026-06-21",
    # 中秋节
    "2026-09-25", "2026-09-26", "2026-09-27",
    # 国庆节
    "2026-10-01", "2026-10-02", "2026-10-03", "2026-10-04",
    "2026-10-05", "2026-10-06", "2026-10-07",
    # ---- 2027 ----
    # 元旦
    "2027-01-01", "2027-01-02", "2027-01-03",
    # 春节
    "2027-02-05", "2027-02-06", "2027-02-07", "2027-02-08",
    "2027-02-09", "2027-02-10", "2027-02-11",
    # 清明节
    "2027-04-03", "2027-04-04", "2027-04-05",
    # 劳动节
    "2027-05-01", "2027-05-02", "2027-05-03",
    # 端午节
    "2027-06-09", "2027-06-10", "2027-06-11",
    # 中秋节
    "2027-09-15", "2027-09-16", "2027-09-17",
    # 国庆节
    "2027-10-01", "2027-10-02", "2027-10-03", "2027-10-04",
    "2027-10-05", "2027-10-06", "2027-10-07",
}


def is_workday(day: date) -> bool:
    """是否工作日：周一至周五，且不在法定节假日内。"""
    if day.weekday() >= 5:
        return False
    return day.isoformat() not in HOLIDAYS


def _next_workday(day: date) -> date:
    """返回 day 之后的第一个工作日（不含 day 当天）。"""
    current = day
    while True:
        current += timedelta(days=1)
        if is_workday(current):
            return current


def deadline_from_duration(start: date, duration: int) -> str:
    """按工作日数推算截止日期（ISO 字符串）。

    从 start 之后的第 1 个工作日开始数，数到第 duration 个工作日即截止。
    duration <= 0 时返回空字符串（不自动推算）。
    """
    if duration <= 0:
        return ""
    current = _next_workday(start)
    for _ in range(duration - 1):
        current = _next_workday(current)
    return current.isoformat()


def remaining_workdays(deadline_str: str, today: date = None):
    """计算从 today 到截止日之间还剩几个工作日。

    - 截止日当天算 1 个工作日（最后一天仍在有效期内）
    - 已过期返回 0（最小为 0，不出现负数）
    - 无有效截止日期返回 None
    """
    if not deadline_str:
        return None
    try:
        y, m, d = [int(x) for x in deadline_str.split("-")]
        dl = date(y, m, d)
    except (ValueError, IndexError):
        return None
    today = today or date.today()
    if dl < today:
        return 0
    count = 0
    current = today
    while current <= dl:
        if is_workday(current):
            count += 1
        current += timedelta(days=1)
    return max(count, 0)
