"""What matters: today until the switch time, then tomorrow; packing from the timetable, tests, a free day."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.orgaia.heads_up import heads_up, target_day, valid_switch

from .fake_service import SPACE, FakeService
from .test_init import setup_group
from .test_plans_shopping import entity, refresh


def test_switch_time() -> None:
    assert target_day("2026-11-17", 16 * 60 + 59, "17:00") == "2026-11-17"
    assert target_day("2026-11-17", 17 * 60, "17:00") == "2026-11-18"
    assert target_day("2026-11-17", 0, "17:00") == "2026-11-17"
    assert valid_switch("19:30:00") == "19:30"
    assert valid_switch("25:00") == "17:00" and valid_switch(None) == "17:00"


async def move(hass: HomeAssistant, freezer, when: str) -> None:
    freezer.move_to(when)
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


async def test_heads_up(hass: HomeAssistant, service: FakeService, freezer) -> None:
    # 17 November 2026 is a Tuesday, noon.
    entry = await setup_group(hass, service, freezer)
    service.write(
        "list",
        "tt",
        {
            "name": "Stundenplan Ben",
            "type": "timetable",
            "order": 3,
            "ttFor": "ben",
            "subj.ma": {"name": "Mathe"},
            "subj.sp": {"name": "Sport", "things": ["Sportzeug"]},
            "les.2.1": "ma",
            "les.3.1": "sp",
            "les.3.2": "ma",
            "les.4.1": "ma",
            "les.5.1": "sp",
            "exam.x1": {"subjectId": "ma", "date": "2026-11-18", "note": "Brüche"},
            "ex.2026-11-19": {"free": True, "note": "Studientag"},
        },
    )
    await refresh(hass, entry)
    sensor = entity(hass, "sensor", f"{SPACE}_heads_up")

    # Noon: today. The parents' evening tonight and the tax that is due.
    state = hass.states.get(sensor)
    assert state.attributes["when"] == "today" and state.attributes["day"] == "2026-11-17"
    kinds = [x["kind"] for x in state.attributes["items"]]
    assert "appointment" in kinds and "due" in kinds and "bring" not in kinds
    assert state.state == str(len(kinds))

    # From 17:00 on: tomorrow, with the sports kit and the test.
    await move(hass, freezer, "2026-11-17T17:00:00+01:00")
    state = hass.states.get(sensor)
    assert state.attributes["when"] == "tomorrow" and state.attributes["day"] == "2026-11-18"
    bring = [x for x in state.attributes["items"] if x["kind"] == "bring"]
    assert bring == [
        {
            "kind": "bring",
            "icon": "mdi:bag-personal-outline",
            "text": "Ben needs Sportzeug",
            "person": "Ben",
            "persons": ["Ben"],
            "things": ["Sportzeug"],
        }
    ]
    exam = next(x for x in state.attributes["items"] if x["kind"] == "exam")
    assert exam["text"] == "Ben has a Mathe test" and exam["note"] == "Brüche"
    assert state.attributes["text"].startswith("Tomorrow: Ben needs Sportzeug")

    # The next morning the same is still there, now for today.
    await move(hass, freezer, "2026-11-18T07:00:00+01:00")
    state = hass.states.get(sensor)
    assert state.attributes["when"] == "today" and state.attributes["day"] == "2026-11-18"
    assert any(x["kind"] == "bring" for x in state.attributes["items"])

    # That evening: Thursday is free.
    await move(hass, freezer, "2026-11-18T18:00:00+01:00")
    state = hass.states.get(sensor)
    school = [x for x in state.attributes["items"] if x["kind"] == "school"]
    assert school == [
        {
            "kind": "school",
            "icon": "mdi:school-outline",
            "text": "Ben has no school",
            "person": "Ben",
            "persons": ["Ben"],
            "note": "Studientag",
        }
    ]

    # A later switch time and only what has to come along, chosen in the settings.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "settings"})
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"heads_up_switch": "19:30:00", "heads_up_kinds": ["bring"]}
    )
    await hass.async_block_till_done()
    assert entry.options["heads_up_switch"] == "19:30" and entry.options["heads_up_kinds"] == ["bring"]
    await move(hass, freezer, "2026-11-19T18:00:00+01:00")
    state = hass.states.get(entity(hass, "sensor", f"{SPACE}_heads_up"))
    assert state.attributes["when"] == "today" and state.attributes["items"] == []
    await move(hass, freezer, "2026-11-19T19:30:00+01:00")
    state = hass.states.get(entity(hass, "sensor", f"{SPACE}_heads_up"))
    assert [x["kind"] for x in state.attributes["items"]] == ["bring"]


async def test_heads_up_of_a_person_and_holidays(hass: HomeAssistant, service: FakeService, freezer) -> None:
    entry = await setup_group(hass, service, freezer)
    service.write(
        "list",
        "tt",
        {
            "name": "Stundenplan Ben",
            "type": "timetable",
            "order": 3,
            "ttFor": "ben",
            "subj.sp": {"name": "Sport", "things": ["Sportzeug"]},
            "les.3.1": "sp",
            "les.4.1": "sp",
            "les.5.1": "sp",
        },
    )
    service.write("meta", "space", {"schoolOff.h1": {"name": "Herbstferien", "from": "2026-11-19", "to": "2026-11-27"}})
    await refresh(hass, entry)
    view = entry.runtime_data.data

    # Only Anna's: Ben's timetable is not hers.
    anna = heads_up(view, "2026-11-17", 18 * 60, person="anna", language="de")
    assert all(x["kind"] != "bring" for x in anna["items"])
    ben = heads_up(view, "2026-11-17", 18 * 60, person="ben", language="de")
    assert ben["items"][0]["text"] == "Ben braucht Sportzeug" and ben["text"].startswith("Morgen: ")

    # The first day of the holidays is said once, the second not again.
    first = heads_up(view, "2026-11-18", 18 * 60, language="de")
    assert [x["text"] for x in first["items"] if x["kind"] == "school"] == ["Ben hat Ferien (Herbstferien)"]
    second = heads_up(view, "2026-11-19", 18 * 60, language="de")
    assert not [x for x in second["items"] if x["kind"] == "school"]
