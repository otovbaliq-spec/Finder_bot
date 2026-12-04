"""Userbot ish vaqti jadvali (to'xtatish / ishga tushirish oralig'i)."""
from datetime import datetime, time as dtime


def parse_hhmm(value, default: dtime) -> dtime:
    """'HH:MM' matnini time ga aylantiradi, xato bo'lsa default qaytaradi."""
    try:
        hours, minutes = str(value).strip().split(":")
        hours, minutes = int(hours), int(minutes)
        if 0 <= hours <= 23 and 0 <= minutes <= 59:
            return dtime(hours, minutes)
    except (ValueError, AttributeError):
        pass
    return default


def is_active(now: dtime, stop: dtime, start: dtime) -> bool:
    """
    Userbot hozir ishlashi kerakmi?
    [stop, start) oralig'ida u to'xtatilgan bo'ladi (yarim tundan o'tishi ham mumkin).
    """
    if stop == start:
        return True
    if stop < start:
        return not (stop <= now < start)
    return not (now >= stop or now < start)


def schedule_allows(enabled: str, stop_str: str, start_str: str, now: datetime) -> bool:
    if enabled != "true":
        return True
    stop = parse_hhmm(stop_str, dtime(0, 0))
    start = parse_hhmm(start_str, dtime(2, 0))
    return is_active(now.time(), stop, start)
