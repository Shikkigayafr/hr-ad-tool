from cryptography.fernet import Fernet

from conftest import PASSWORD, employee_payload
from models import Employee, db


def test_admin_sees_only_confirmed_issued_password(app, as_user, monkeypatch):
    monkeypatch.setitem(app.extensions, 'employee_password_cipher', Fernet(Fernet.generate_key()))
    admin = as_user('admin')
    hr = as_user('hr_a')
    payload = employee_payload()
    assert admin.post('/api/create', json=payload).status_code == 200
    employee = Employee.query.one()
    assert employee.issued_password and PASSWORD not in employee.issued_password
    url = f'/api/employee/{employee.id}/reveal-password'
    page = admin.get('/employee-data')
    assert page.status_code == 200
    assert employee.login in page.text and PASSWORD not in page.text and employee.issued_password not in page.text
    assert hr.get('/employee-data').status_code == 302
    assert hr.post(url, json={'admin_password': PASSWORD}).status_code == 403
    assert admin.post(url, json={'admin_password': 'wrong'}).status_code == 403
    revealed = admin.post(url, json={'admin_password': PASSWORD})
    assert revealed.json == {'ok': True, 'password': PASSWORD}
    assert revealed.headers['Cache-Control'] == 'no-store'

    reset = admin.post(f'/api/employee/{employee.id}/reset-password', json={})
    assert reset.status_code == 200
    assert admin.post(url, json={'admin_password': PASSWORD}).json['password'] == reset.json['password']


def test_existing_employee_without_saved_password_remains_listed(as_user):
    admin = as_user('admin')
    employee = Employee(full_name='Ранее созданный сотрудник', login='legacy', department='Офис', role='Sbis_Main')
    db.session.add(employee)
    db.session.commit()
    page = admin.get('/employee-data')
    assert 'legacy' in page.text and 'Не сохранён' in page.text
    assert admin.post(f'/api/employee/{employee.id}/reveal-password', json={'admin_password': PASSWORD}).status_code == 404


def test_integrations_lists_local_employees_for_admin_only(client, as_user):
    admin = as_user('admin')
    hr = as_user('hr_a')
    assert 'Сотрудников пока нет' in admin.get('/integrations').text
    employee = Employee(full_name='Тестовый сотрудник', login='integration-local',
                        department='Офис', role='Sbis_Main', is_active=False)
    db.session.add(employee)
    db.session.commit()

    page = admin.get('/integrations')
    assert page.status_code == 200
    assert 'href="/integrations" aria-current="page"' in page.text
    assert 'integration-local' in page.text and 'Отключён' in page.text
    assert 'UIS: нет привязки' in page.text
    assert client.get('/integrations').status_code == 302
    assert hr.get('/integrations').status_code == 302
    assert 'href="/integrations"' not in hr.get('/').text


def test_uis_refresh_shares_quota_and_cards_use_snapshot(as_user, monkeypatch):
    from unittest.mock import Mock
    from hrpanel import uis

    monkeypatch.setenv('UIS_API_TOKEN', 'test-only-token')
    response = Mock(status_code=200)
    response.json.return_value = {'result': {'data': [{'id': 123, 'login': 'other-login'}]}}
    remote = Mock(return_value=response)
    monkeypatch.setattr(uis.requests, 'post', remote)
    first = Employee(full_name='First', login='ad-first', department='Office', role='Sbis_Main')
    second = Employee(full_name='Second', login='ad-second', department='Office', role='Sbis_Main')
    db.session.add_all([first, second])
    db.session.commit()
    admin = as_user('admin')
    second_session = as_user('admin')
    refresh = '/api/integrations/uis/refresh'
    card = f'/api/integrations/uis/{first.id}'
    assert as_user('hr_a').post(refresh, json={}).status_code == 403
    assert admin.post(refresh, json={}, no_csrf=True).status_code == 403
    assert admin.post(card, json={}).status_code == 409
    assert remote.call_count == 0

    assert admin.post(refresh, json={}).json['remaining'] == 9
    response.status_code = 503
    assert admin.post(refresh, json={}).status_code == 502
    response.status_code = 200
    assert admin.post(card, json={'uis_login': 'other-login'}).json['profile']['id'] == 123
    assert second_session.post(card, json={}).json['remaining'] == 8
    assert 'data-linked="true"' in admin.get('/integrations').text
    assert remote.call_count == 2
    assert admin.post(f'/api/integrations/uis/{second.id}', json={'uis_login': 'other-login'}).status_code == 409

    for expected in reversed(range(8)):
        assert second_session.post(refresh, json={}).json['remaining'] == expected
    assert admin.post(refresh, json={}).status_code == 429
    assert admin.post(card, json={}).json['profile']['id'] == 123
    assert remote.call_count == 10


def test_uis_create_and_delete_are_explicit_and_ordered(app, as_user, monkeypatch):
    from datetime import datetime, timezone
    from unittest.mock import Mock

    from hrpanel.blueprints import pages
    from models import UisSnapshot

    monkeypatch.setenv('UIS_API_TOKEN', 'test-only-token')
    monkeypatch.setitem(app.config, 'AD_SYNC_CHANGES', True)
    monkeypatch.setitem(app.extensions, 'employee_password_cipher', Fernet(Fernet.generate_key()))
    from hrpanel.employee_passwords import encrypt_issued_password
    employee = Employee(full_name='Test Employee', login='test-ad', department='Office', role='Sbis_Main',
                        issued_password=encrypt_issued_password(PASSWORD))
    db.session.add_all([employee, UisSnapshot(id=1, profiles=[], updated_at=datetime.now(timezone.utc))])
    db.session.commit()
    remote = Mock(side_effect=[{'id': 10}, {'data': [{'id': 10}]},
                               {'data': [{'id': 20, 'employee_id': 10}]},
                               {'data': [{'id': 10}]}, {'data': [{'id': 20, 'employee_id': 10}]}, {}, {}])
    delete_ad = Mock(return_value=({'ok': True}, 200))
    monkeypatch.setattr(pages, 'call_uis', remote)
    monkeypatch.setattr(pages, 'delete_employee', delete_ad)
    admin = as_user('admin')
    route = f'/api/integrations/uis/{employee.id}/manage'
    assert admin.post(route, json={'action': 'create'}).status_code == 200
    assert employee.uis_employee_id == 10
    operator = remote.call_args.args[2]['operator']
    assert operator['operator_login'] == employee.login and operator['operator_password'] == PASSWORD
    assert admin.post(route, json={'action': 'delete', 'confirm_login': employee.login}).status_code == 409
    employee.is_active = False
    db.session.commit()
    assert admin.post(route, json={'action': 'delete', 'confirm_login': 'wrong'}).status_code == 400
    assert remote.call_count == 1
    preview = admin.post(route, json={'action': 'delete_preview'})
    assert preview.status_code == 200
    assert preview.json['required'] == 4
    assert preview.json['plan'] == {'uis_id': 10, 'sip_ids': [20]}
    delete_ad.assert_not_called()
    assert admin.post(route, json={
        'action': 'delete', 'confirm_login': employee.login, 'plan': preview.json['plan'],
    }).status_code == 200
    assert [call.args[1] for call in remote.call_args_list] == [
        'create.employees', 'get.employees', 'get.sip_lines',
        'get.employees', 'get.sip_lines', 'delete.sip_lines', 'delete.employees',
    ]
    delete_ad.assert_called_once_with(employee.id)


def test_uis_access_role_selection_is_local_and_admin_only(as_user, monkeypatch):
    from hrpanel.blueprints import pages

    def unexpected_request(*args, **kwargs):
        raise AssertionError('Role selection must not call UIS')

    monkeypatch.setattr(pages, 'call_uis', unexpected_request)
    employee = Employee(full_name='Role test', login='role-test', department='Office', role='Sbis_Main')
    db.session.add(employee)
    db.session.commit()
    admin = as_user('admin')
    route = f'/api/integrations/uis/{employee.id}'
    assert as_user('hr_a').post(route, json={'uis_requested_role': 'КЦ'}).status_code == 403
    assert admin.post(route, json={'uis_requested_role': 'Invalid'}).status_code == 400
    assert admin.post(route, json={'uis_requested_role': 'КЦ'}).json['role'] == 'КЦ'
    assert 'data-uis-requested-role="КЦ"' in admin.get('/integrations').text
    assert admin.post(route, json={'uis_requested_role': ''}).json['role'] is None
