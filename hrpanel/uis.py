from datetime import datetime, timedelta, timezone

import requests
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from models import UisDailyUsage, UisSnapshot, db

UIS_ACCESS_ROLES = {
    "Пользовательские": ("КЦ", "Входящие", "Пользователь", "Контроль Качества", "Координатор", "Инженеры", "HR"),
    "Системные": ("Руководитель", "Оператор", "Маркетолог", "Бухгалтер", "Аналитик качества", "Администратор"),
}

DAILY_LIMIT = 10
LOCAL_TIME = timezone(timedelta(hours=5))


def reserve_request():
    day = datetime.now(LOCAL_TIME).date()
    table = UisDailyUsage.__table__
    insert = pg_insert if db.engine.dialect.name == "postgresql" else sqlite_insert
    statement = insert(table).values(day=day, requests=1).on_conflict_do_update(
        index_elements=[table.c.day],
        set_={"requests": table.c.requests + 1},
        where=table.c.requests < DAILY_LIMIT,
    ).returning(table.c.requests)
    used = db.session.execute(statement).scalar_one_or_none()
    db.session.commit()
    return used


class DailyLimitReached(Exception):
    pass


def remaining_requests():
    usage = db.session.get(UisDailyUsage, datetime.now(LOCAL_TIME).date())
    return DAILY_LIMIT - usage.requests if usage else DAILY_LIMIT


def call_uis(token, method, params):
    if reserve_request() is None:
        raise DailyLimitReached
    response = requests.post(
        "https://dataapi.uiscom.ru/v2.0",
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": {"access_token": token, **params}},
        timeout=(4, 8), allow_redirects=False,
    )
    if response.status_code != 200:
        raise ValueError("UIS HTTP error")
    return response.json()["result"]


def employee_profile(employee):
    return {
        "id": employee["id"], "name": employee.get("full_name"),
        "login": employee.get("login") or (employee.get("operator") or {}).get("operator_login"),
        "email": employee.get("email"),
        "extension": (employee.get("extension") or {}).get("extension_phone_number"),
        "groups": [group["group_name"] for group in employee.get("groups") or [] if group.get("group_name")],
        "phones": [phone["phone_number"] for phone in employee.get("phone_numbers") or [] if phone.get("phone_number")],
    }


def refresh_directory(token):
    profiles = []
    limit = 10000
    while True:
        result = call_uis(token, "get.employees", {
            "limit": limit, "offset": len(profiles),
            "sort": [{"field": "full_name", "order": "asc"}, {"field": "login", "order": "asc"}],
            "fields": ["id", "login", "full_name", "email", "extension", "groups", "phone_numbers", "operator"],
        })
        page = result["data"]
        if not isinstance(page, list):
            raise ValueError("Invalid UIS directory")
        profiles.extend(employee_profile(employee) for employee in page)
        total = (result.get("metadata") or {}).get("total_items")
        complete = len(profiles) >= total if isinstance(total, int) else len(page) < limit
        if complete:
            break
        if not page:
            raise ValueError("Incomplete UIS directory")

    table = UisSnapshot.__table__
    insert = pg_insert if db.engine.dialect.name == "postgresql" else sqlite_insert
    snapshot = insert(table).values(id=1, profiles=profiles, updated_at=datetime.now(timezone.utc).replace(tzinfo=None))
    db.session.execute(snapshot.on_conflict_do_update(
        index_elements=[table.c.id],
        set_={"profiles": snapshot.excluded.profiles, "updated_at": snapshot.excluded.updated_at},
    ))
    db.session.commit()


def find_profile(profiles, identifier):
    if isinstance(identifier, int):
        matches = [profile for profile in profiles if profile["id"] == identifier]
    else:
        matches = [profile for profile in profiles if (profile["login"] or "").casefold() == identifier.casefold()]
    return matches[0] if len(matches) == 1 else None
