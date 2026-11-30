"""What matters on the next day that counts: in the evening tomorrow, until then today.

A family looks at the wall display in the evening ("tomorrow Ben needs his sports kit") and again in the
morning ("today Ben needs his sports kit"). From midnight until the switch time this is today; from the
switch time on, tomorrow. The switch time is a setting of the group (17:00 unless chosen otherwise).

Free of Home Assistant, so it is easy to test.
"""

from __future__ import annotations

from typing import Any

from .protocol.people import upcoming_occasions, with_occasion
from .protocol.plans import (
    holiday_on,
    school_day,
    school_day_of,
    school_off_for,
    things_on_day,
    timetable_holds,
)
from .protocol.recur import add_days, to_min
from .protocol.view import SpaceView
from .report import day_report

# What can show up, in this order. The settings can leave some out.
KINDS = ["bring", "exam", "school", "appointment", "drive", "due", "birthday"]
DEFAULT_SWITCH = "17:00"

ICONS = {
    "bring": "mdi:bag-personal-outline",
    "exam": "mdi:pencil-outline",
    "school": "mdi:school-outline",
    "appointment": "mdi:calendar-clock",
    "drive": "mdi:car-clock",
    "due": "mdi:checkbox-marked-circle-outline",
    "birthday": "mdi:cake-variant-outline",
}

TEXT = {
    "de": {
        "today": "Heute",
        "tomorrow": "Morgen",
        "bring": "{who} braucht {things}",
        "bring_nobody": "Mitnehmen: {things}",
        "exam": "{who} schreibt {subject}",
        "free": "{who} hat schulfrei",
        "holiday": "{who} hat Ferien",
        "holiday_named": "{who} hat Ferien ({name})",
        "back": "{who} hat wieder Schule, ab {start}",
        "changed": "{who} hat anders Schule: {start}–{end}",
        "note": "{who}: {note}",
        "drive": "Für {title} fährt noch niemand",
        "nothing": "nichts Besonderes",
        "and": "und",
        "count": ("Punkt", "Punkte"),
    },
    "en": {
        "today": "Today",
        "tomorrow": "Tomorrow",
        "bring": "{who} needs {things}",
        "bring_nobody": "Bring: {things}",
        "exam": "{who} has a {subject} test",
        "free": "{who} has no school",
        "holiday": "{who} is on holiday",
        "holiday_named": "{who} is on holiday ({name})",
        "back": "{who} is back at school, from {start}",
        "changed": "{who} has school at other times: {start}–{end}",
        "note": "{who}: {note}",
        "drive": "Nobody drives for {title} yet",
        "nothing": "nothing special",
        "and": "and",
        "count": ("item", "items"),
    },
}


def texts(language: str | None) -> dict[str, Any]:
    return TEXT.get((language or "de").split("-")[0].lower(), TEXT["en"])


def _join(parts: list[str], word: str) -> str:
    if len(parts) < 2:
        return "".join(parts)
    return ", ".join(parts[:-1]) + f" {word} " + parts[-1]


def valid_switch(value: Any) -> str:
    """``HH:MM`` from a setting (a time selector gives ``HH:MM:SS``), or the default."""
    if isinstance(value, str) and len(value) >= 5 and value[2] == ":" and value[:2].isdigit() and value[3:5].isdigit():
        if int(value[:2]) < 24 and int(value[3:5]) < 60:
            return value[:5]
    return DEFAULT_SWITCH


def target_day(today: str, minute: int, switch: str) -> str:
    """Today until the switch time, tomorrow from then until midnight."""
    return add_days(today, 1) if minute >= to_min(valid_switch(switch)) else today


def _item(kind: str, text: str, **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"kind": kind, "icon": ICONS[kind], "text": text}
    out.update({k: v for k, v in extra.items() if v not in (None, [], "")})
    return out


def _school(view: SpaceView, day: str, person: str | None, t: dict[str, Any]) -> list[dict[str, Any]]:
    """Per timetable: what has to come along, tests, and a day that is not as usual."""
    out: list[dict[str, Any]] = []
    for lst in view.lists:
        if lst["type"] != "timetable" or not lst.get("timetable"):
            continue
        tt = lst["timetable"]
        who_id = tt.get("personId")
        if person is not None and who_id != person:
            continue
        p = view.person_by_id.get(who_id or "")
        if p and p["removed"]:
            continue
        who = p["name"] if p else lst["name"]
        persons = [who] if p else []
        off = school_off_for(view, tt)
        s = school_day(lst, off, day)
        before = school_day(lst, off, add_days(day, -1))
        if s["status"] == "school":
            things = [x["name"] for x in things_on_day(tt, day).values()]
            if things:
                out.append(
                    _item(
                        "bring",
                        t["bring"].format(who=who, things=_join(things, t["and"])),
                        person=who if p else None,
                        persons=persons,
                        things=things,
                    )
                )
            for e in s.get("exams") or []:
                out.append(
                    _item(
                        "exam",
                        t["exam"].format(who=who, subject=e["subject"]),
                        person=who if p else None,
                        persons=persons,
                        subject=e["subject"],
                        note=e.get("note"),
                    )
                )
            ex = school_day_of(tt, day) or {}
            if ex.get("from") or ex.get("to"):
                out.append(
                    _item(
                        "school",
                        t["changed"].format(who=who, start=s["start"], end=s["end"]),
                        person=who if p else None,
                        persons=persons,
                        time=s["start"],
                        note=s.get("note"),
                    )
                )
            elif before["status"] == "holiday":
                # The first school day after the holidays is easy to forget.
                out.append(
                    _item(
                        "school",
                        t["back"].format(who=who, start=s["start"]),
                        person=who if p else None,
                        persons=persons,
                        time=s["start"],
                    )
                )
        elif s["status"] == "holiday":
            # Only the first day of the holidays: three weeks of "holidays" every evening would be noise.
            if before["status"] != "holiday":
                name = s.get("holiday")
                text = t["holiday_named"].format(who=who, name=name) if name else t["holiday"].format(who=who)
                out.append(_item("school", text, person=who if p else None, persons=persons))
        elif s["status"] == "free":
            # A school day that was cancelled in the app (a single day free), not a weekend.
            ex = school_day_of(tt, day) or {}
            if ex.get("free") and timetable_holds(tt, day) and not holiday_on(off, day):
                out.append(
                    _item(
                        "school",
                        t["free"].format(who=who),
                        person=who if p else None,
                        persons=persons,
                        note=ex.get("note"),
                    )
                )
    return out


def heads_up(
    view: SpaceView,
    today: str,
    minute: int,
    switch: str = DEFAULT_SWITCH,
    language: str | None = None,
    person: str | None = None,
    kinds: list[str] | None = None,
) -> dict[str, Any]:
    """The day that counts now and what matters on it, as plain data."""
    t = texts(language)
    day = target_day(today, minute, switch)
    wanted = [k for k in KINDS if not kinds or k in kinds]
    report = day_report(view, day, today, minute, person)
    items: list[dict[str, Any]] = []
    school = _school(view, day, person, t)
    for kind in ("bring", "exam", "school"):
        if kind in wanted:
            items += [x for x in school if x["kind"] == kind]
    if "appointment" in wanted:
        for a in report["appointments"]:
            text = a["title"] if a["all_day"] else f"{a['start']} {a['title']}"
            items.append(
                _item(
                    "appointment",
                    text,
                    time=a["start"],
                    title=a["title"],
                    persons=a["persons"],
                    location=a.get("location"),
                )
            )
    if "drive" in wanted:
        for a in report["appointments"]:
            if a.get("drive_missing"):
                items.append(_item("drive", t["drive"].format(title=a["title"]), time=a["start"], title=a["title"]))
    if "due" in wanted:
        for d in report["due"]:
            if not d["done"]:
                items.append(_item("due", d["title"], time=d["time"], persons=d["persons"]))
    if "birthday" in wanted and person is None:
        for o in upcoming_occasions(view, day, 1):
            items.append(_item("birthday", with_occasion(o["item"], o["date"])["title"], years=o["years"]))
    when = "today" if day == today else "tomorrow"
    return {
        "day": day,
        "when": when,
        "switch": valid_switch(switch),
        "items": items,
        "text": f"{t[when]}: " + ("; ".join(x["text"] for x in items) if items else t["nothing"]),
    }


def count_text(n: int, language: str | None) -> str:
    words = texts(language)["count"]
    return f"{n} {words[0] if n == 1 else words[1]}"
