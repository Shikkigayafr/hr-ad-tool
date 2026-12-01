from datetime import timezone
import re
from functools import wraps
from threading import Lock

import requests
from cryptography.fernet import InvalidToken
from flask import Blueprint, current_app, jsonify, render_template, request
from sqlalchemy.exc import IntegrityError

from hrpanel.blueprints.employees import delete_employee
from hrpanel.employee_passwords import decrypt_issued_password
from hrpanel.security import api_roles_required, page_login_required
from hrpanel.services import DEPARTMENTS
from hrpanel.uis import DAILY_LIMIT, LOCAL_TIME, UIS_ACCESS_ROLES, DailyLimitReached, call_uis, find_profile, refresh_directory, remaining_requests
from models import Employee, UisSnapshot, db
from secret_utils import read_secret

bp = Blueprint("pages", __name__)
_uis_mutation_lock = Lock()


@bp.route("/")
def index():
    return render_template("index.html")


@bp.route("/create")
@page_login_required()
def page_create():
    return render_template("create.html", departments=DEPARTMENTS)


@bp.route("/import")
@page_login_required()
def page_import():
    return render_template("import.html")


@bp.route("/employees")
@page_login_required()
def page_employees():
    return render_template("employees.html")


@bp.route("/profile")
@page_login_required()
def page_profile():
    return render_template("profile.html")


@bp.route("/logs")
@page_login_required()
def page_logs():
    return render_template("logs.html")


@bp.route("/users")
@page_login_required("admin")
def page_users():
    return render_template("users.html", departments=DEPARTMENTS)


@bp.get("/employee-data")
@page_login_required("admin")
def page_employee_data():
    employees = Employee.query.with_entities(
        Employee.id, Employee.full_name, Employee.login, Employee.department, Employee.is_active,
        Employee.issued_password.is_not(None).label("has_password"),
    ).order_by(Employee.full_name, Employee.id).all()
    return render_template("employee_data.html", employees=employees)


def serialize_uis_operation(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not _uis_mutation_lock.acquire(blocking=False):
            return jsonify(message="Другая операция UIS ещё выполняется"), 409
        try:
            return view(*args, **kwargs)
        finally:
            _uis_mutation_lock.release()
    return wrapped


@bp.get("/integrations")
@page_login_required("admin")
def page_integrations():
    employees = Employee.query.with_entities(
        Employee.id, Employee.full_name, Employee.login, Employee.department, Employee.is_active,
        Employee.uis_employee_id, Employee.uis_requested_role,
    ).order_by(Employee.full_name, Employee.id).all()
    snapshot = db.session.get(UisSnapshot, 1)
    profiles = snapshot.profiles if snapshot else []
    linked = {employee.id for employee in employees if find_profile(profiles, employee.uis_employee_id or employee.login)}
    updated = snapshot.updated_at.replace(tzinfo=timezone.utc).astimezone(LOCAL_TIME) if snapshot else None
    return render_template(
        "integrations.html", employees=employees, linked=linked, uis_roles=UIS_ACCESS_ROLES,
        uis_updated=updated, uis_remaining=remaining_requests(), uis_limit=DAILY_LIMIT,
    )


@bp.post("/api/integrations/uis/<int:employee_id>")
@api_roles_required("admin")
@serialize_uis_operation
def api_uis_employee(employee_id):
    employee = db.session.get(Employee, employee_id)
    if employee is None:
        return jsonify(message="Сотрудник не найден"), 404
    login = employee.login
    linked_id = employee.uis_employee_id
    data = request.get_json()
    if "uis_requested_role" in data:
        role = data["uis_requested_role"]
        if role != "" and not any(role in roles for roles in UIS_ACCESS_ROLES.values()):
            return jsonify(message="Выберите роль из списка"), 400
        employee.uis_requested_role = role or None
        db.session.commit()
        return jsonify(role=employee.uis_requested_role, message="Роль сохранена в панели. Назначьте её в UIS.")
    supplied_login = data.get("uis_login")
    if supplied_login is not None and (
        not isinstance(supplied_login, str) or not 1 <= len(supplied_login.strip()) <= 254
    ):
        return jsonify(message="Укажите логин сотрудника в UIS"), 400
    identifier = supplied_login.strip() if supplied_login is not None else linked_id or login
    snapshot = db.session.get(UisSnapshot, 1)
    remaining = remaining_requests()
    if snapshot is None:
        return jsonify(message="Сначала обновите список UIS кнопкой справа вверху", remaining=remaining), 409
    profile = find_profile(snapshot.profiles, identifier)
    if profile and Employee.query.filter(
        Employee.uis_employee_id == profile["id"], Employee.id != employee_id
    ).first():
        return jsonify(message="Эта учётная запись UIS уже привязана к другому сотруднику", remaining=remaining), 409
    if profile:
        employee.uis_employee_id = profile["id"]
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(message="Эта учётная запись UIS уже привязана к другому сотруднику", remaining=remaining), 409
    return jsonify(profile=profile, remaining=remaining, linked=employee.uis_employee_id is not None), 200, {"Cache-Control": "no-store"}


@bp.post("/api/integrations/uis/refresh")
@api_roles_required("admin")
@serialize_uis_operation
def api_uis_refresh():
    try:
        token = read_secret("UIS_API_TOKEN")
    except (OSError, ValueError):
        token = None
    if not token:
        return jsonify(message="Ключ UIS не настроен"), 503

    try:
        refresh_directory(token)
    except DailyLimitReached:
        return jsonify(message="Лимит UIS исчерпан до полуночи по Екатеринбургу", remaining=0), 429
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return jsonify(message="UIS не обновил список. Сохранённая версия осталась доступной.",
                       remaining=remaining_requests()), 502
    return jsonify(remaining=remaining_requests())

@bp.post("/api/integrations/uis/<int:employee_id>/manage")
@api_roles_required("admin")
@serialize_uis_operation
def api_uis_manage(employee_id):
    return manage_uis_employee(employee_id, request.get_json())


def manage_uis_employee(employee_id, data):
    employee = db.session.get(Employee, employee_id)
    if employee is None:
        return jsonify(message="Сотрудник не найден"), 404
    try:
        token = read_secret("UIS_API_TOKEN")
    except (OSError, ValueError):
        token = None
    if not token:
        return jsonify(message="Ключ UIS не настроен"), 503
    action = data.get("action")
    snapshot = db.session.get(UisSnapshot, 1)
    if snapshot is None:
        return jsonify(message="Сначала обновите список UIS"), 409
    linked_id = employee.uis_employee_id
    try:
        if action == "create":
            return create_uis_employee(token, employee, snapshot)
        if not linked_id:
            return jsonify(message="Сначала привяжите сотрудника к UIS"), 409
        if action in ("delete", "delete_preview"):
            return delete_uis_and_ad(token, employee, snapshot, data)
        if action in ("sip_create", "sip_link"):
            return manage_sip(token, linked_id, action, data)
        return jsonify(message="Неизвестное действие"), 400
    except DailyLimitReached:
        return jsonify(message="Лимит UIS исчерпан. Уже выполненные шаги сохранены.", remaining=0), 429
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        return jsonify(message="UIS не подтвердил операцию. Перед повтором обновите список и проверьте результат.",
                       remaining=remaining_requests()), 502


def create_uis_employee(token, employee, snapshot):
    if not employee.is_active or employee.uis_employee_id or find_profile(snapshot.profiles, employee.login):
        return jsonify(message="Создание доступно только для активного сотрудника без привязки"), 409
    try:
        password = decrypt_issued_password(employee.issued_password) if employee.issued_password else None
    except InvalidToken:
        password = None
    if not password or len(password) < 8:
        return jsonify(message="В панели нет сохранённого пароля AD, подходящего для UIS"), 409
    name = employee.full_name.split(maxsplit=2)
    fields = dict(zip(("last_name", "first_name", "patronymic"), name))
    result = call_uis(token, "create.employees", {
        **fields, "operator": {
            "operator_login": employee.login, "operator_password": password,
            "operator_display_name": employee.full_name,
        },
    })
    uis_id = result["id"]
    if type(uis_id) is not int:
        raise ValueError("Invalid UIS employee ID")
    employee.uis_employee_id = uis_id
    snapshot.profiles = [*snapshot.profiles, {
        "id": uis_id, "name": employee.full_name, "login": employee.login,
        "email": None, "extension": None, "groups": [], "phones": [],
    }]
    db.session.commit()
    return jsonify(message="Сотрудник создан и привязан в UIS", remaining=remaining_requests())


def manage_sip(token, employee_id, action, data):
    number = data.get("virtual_number")
    if not isinstance(number, str) or not re.fullmatch(r"7[0-9]{10}", number):
        return jsonify(message="Укажите виртуальный номер UIS в формате 7XXXXXXXXXX"), 400
    params = {"employee_id": employee_id, "virtual_phone_number": number}
    if action == "sip_create":
        result = call_uis(token, "create.sip_lines", params)
        return jsonify(
            message="SIP-линия создана. Сохраните реквизиты сейчас.",
            sip={key: result.get(key) for key in ("phone_number", "password", "server")},
            remaining=remaining_requests(),
        ), 200, {"Cache-Control": "no-store"}
    line_id = data.get("sip_id")
    if type(line_id) is not int or line_id < 1:
        return jsonify(message="Укажите ID SIP-линии"), 400
    lines = call_uis(token, "get.sip_lines", {
        "limit": 2, "filter": {"field": "id", "operator": "=", "value": line_id},
        "fields": ["id", "employee_id"],
    })["data"]
    if len(lines) != 1 or lines[0]["id"] != line_id or lines[0]["employee_id"] not in (None, employee_id):
        return jsonify(message="Линия не найдена или закреплена за другим сотрудником",
                       remaining=remaining_requests()), 409
    call_uis(token, "update.sip_lines", {"id": line_id, **params})
    return jsonify(message="SIP-линия привязана", remaining=remaining_requests())


def delete_uis_and_ad(token, employee, snapshot, data):
    preview = data["action"] == "delete_preview"
    if employee.is_active:
        return jsonify(message="Перед окончательным удалением отключите сотрудника в панели"), 409
    if not preview and data.get("confirm_login") != employee.login:
        return jsonify(message="Введите точный логин AD для подтверждения удаления"), 400
    if not current_app.config["AD_SYNC_CHANGES"]:
        return jsonify(message="Удаление в AD отключено в конфигурации панели"), 409
    if not preview and not isinstance(data.get("plan"), dict):
        return jsonify(message="Сначала откройте предпросмотр удаления"), 400
    remaining = remaining_requests()
    if remaining < (1 if preview else (3 if data.get("plan", {}).get("uis_id") else 1)):
        return jsonify(message="Лимита UIS не хватает. Он обновится в полночь по Екатеринбургу.",
                       remaining=remaining), 429
    employee_id = employee.id
    uis_id = employee.uis_employee_id
    employees = call_uis(token, "get.employees", {
        "limit": 2, "filter": {"field": "id", "operator": "=", "value": uis_id}, "fields": ["id"],
    })["data"]
    lines = []
    if employees:
        if len(employees) != 1 or employees[0]["id"] != uis_id:
            raise ValueError("Unexpected UIS employee")
        lines = call_uis(token, "get.sip_lines", {
            "limit": 100, "filter": {"field": "employee_id", "operator": "=", "value": uis_id},
            "fields": ["id", "employee_id", "phone_number"],
        })["data"]
        if len(lines) >= 100 or any(line["employee_id"] != uis_id for line in lines):
            raise ValueError("Incomplete or unexpected SIP lines")
    plan = {"uis_id": uis_id if employees else None, "sip_ids": sorted(line["id"] for line in lines)}
    remaining = remaining_requests()
    writes = len(lines) + bool(employees)
    if preview:
        return jsonify(
            plan=plan, sip_lines=lines, login=employee.login, remaining=remaining,
            required=writes + (2 if employees else 1),
        )
    if data.get("plan") != plan:
        return jsonify(message="Состав удаления изменился или не подтверждён. Откройте предпросмотр заново.",
                       remaining=remaining), 409
    if remaining < writes:
        return jsonify(message="Лимита UIS не хватает для удаления сотрудника и его SIP-линий.",
                       remaining=remaining), 429
    for line in lines:
        call_uis(token, "delete.sip_lines", {"id": line["id"]})
    if employees:
        call_uis(token, "delete.employees", {"id": uis_id})
    snapshot.profiles = [profile for profile in snapshot.profiles if profile["id"] != uis_id]
    db.session.commit()
    return delete_employee(employee_id)
