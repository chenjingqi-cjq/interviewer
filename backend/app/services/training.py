"""训练计划的到期判定：7 天计划按生成日期逐日解锁，而不是当天全部可打卡。"""

from __future__ import annotations

# created_at 是 'YYYY-MM-DDTHH:MM:SS' 本地时间，day_index 从 1 开始。
# 取日期前缀按 'YYYY-MM-DD' 字典序比较：与「生成日 + 偏移 <= 今天」等价，
# 且不受列类型隐式转换和时区设置影响。
DUE_CLAUSE = (
    "LEFT(created_at, 10) <= "
    "DATE_FORMAT(CURDATE() - INTERVAL (day_index - 1) DAY, '%Y-%m-%d')"
)
