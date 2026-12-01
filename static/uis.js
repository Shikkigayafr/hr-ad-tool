const uisDialog = document.getElementById('uis-dialog');
const uisTitle = document.getElementById('uis-dialog-title');
const uisMessage = document.getElementById('uis-message');
const uisProfile = document.getElementById('uis-profile');
const uisQuota = document.getElementById('uis-quota');
const uisLink = document.getElementById('uis-link');
const uisLogin = document.getElementById('uis-login');
const uisCreate = document.getElementById('uis-create');
const uisSip = document.getElementById('uis-sip');
const uisDelete = document.getElementById('uis-delete');
const uisDeleteStatus = document.getElementById('uis-delete-status');
let uisPending = false;
let uisButton;
const uisRoleForm = document.getElementById('uis-role-form');
const uisRoleSelect = document.getElementById('uis-role');
const uisRoleStatus = document.getElementById('uis-role-status');

uisRoleForm.addEventListener('submit', async event => {
    event.preventDefault();
    if (uisPending || !uisButton) return;
    uisPending = true;
    const button = uisButton;
    const submit = event.submitter;
    submit.disabled = true;
    try {
        const response = await fetch(button.dataset.uisUrl, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({uis_requested_role: uisRoleSelect.value})
        });
        const data = await response.json();
        if (response.ok) button.dataset.uisRequestedRole = data.role || '';
        uisRoleStatus.textContent = data.message || 'Не удалось сохранить выбор';
    } catch {
        uisRoleStatus.textContent = 'Не удалось сохранить выбор';
    } finally {
        submit.disabled = false;
        uisPending = false;
    }
});

uisLink.addEventListener('submit', event => {
    event.preventDefault();
    const login = uisLogin.value.trim();
    if (login && uisButton) loadUisProfile(uisButton, login);
});

document.querySelectorAll('[data-uis-url]').forEach(button => {
    button.addEventListener('click', () => {
        if (uisPending) return;
        uisButton = button;
        uisLink.reset();
        uisRoleSelect.value = button.dataset.uisRequestedRole;
        uisRoleStatus.textContent = 'Выбранную роль назначает администратор в личном кабинете UIS.';
        uisTitle.textContent = button.dataset.employeeName;
        uisDialog.showModal();
        loadUisProfile(button);
    });
});

async function loadUisProfile(button, login) {
    if (uisPending) return;
    uisPending = true;
    uisLink.hidden = true;
    uisCreate.hidden = true;
    uisSip.hidden = true;
    uisDelete.hidden = true;
    deleteConfirm.hidden = true;
    uisDeleteStatus.hidden = true;
    uisMessage.textContent = 'Загружаю данные UIS…';
    uisProfile.replaceChildren();
    uisQuota.textContent = '';

    try {
        const response = await fetch(button.dataset.uisUrl, {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify(login ? {uis_login: login} : {})
        });
        const data = await response.json();
        if (Number.isInteger(data.remaining)) {
            const pageQuota = document.getElementById('uis-page-quota');
            pageQuota.textContent = data.remaining + ' из ' + pageQuota.dataset.limit + ' запросов';
            uisQuota.textContent = 'Сегодня осталось запросов: ' + data.remaining + ' из ' + pageQuota.dataset.limit;
        }
        if (!response.ok) {
            uisLink.hidden = !login || response.status === 429;
            uisMessage.textContent = data.message || 'Не удалось загрузить данные UIS';
            return;
        }
        const profile = data.profile;
        const active = button.dataset.employeeActive === 'true';
        uisCreate.hidden = Boolean(profile) || data.linked || !active;
        uisSip.hidden = !profile || !active;
        uisDelete.hidden = !data.linked;
        uisDelete.disabled = !active && data.remaining < 1;
        uisDelete.textContent = active ? 'Отключить перед удалением' : 'Предпросмотр удаления';
        uisDeleteStatus.hidden = !data.linked;
        uisDeleteStatus.textContent = active
            ? 'Сначала отключите учётку AD. Окончательное удаление подтверждается отдельно.'
            : uisDelete.disabled ? 'На сегодня запросы UIS закончились. Лимит обновится в полночь по Екатеринбургу.' : '';
        button.dataset.linked = String(Boolean(profile));
        button.closest('tr').dataset.uisState = profile ? 'linked' : (data.linked ? 'review' : 'unlinked');
        applyUisFilter();
        button.setAttribute('aria-label', `UIS: ${profile ? 'привязан' : 'нет привязки'}. ${button.dataset.employeeName}`);
        uisMessage.textContent = profile ? 'Привязан к UIS' : 'В UIS нет сотрудника с таким логином';
        if (!profile) {
            uisLink.hidden = false;
            return;
        }
        for (const [label, value] of Object.entries({
            'ФИО в UIS': profile.name,
            'Логин UIS': profile.login,
            'Email': profile.email,
            'Внутренний номер': profile.extension,
            'Группы': profile.groups.join(', '),
            'Телефоны': profile.phones.join(', ')
        })) {
            const term = document.createElement('dt');
            const detail = document.createElement('dd');
            term.textContent = label;
            detail.textContent = value || '—';
            uisProfile.append(term, detail);
        }
    } catch {
        uisMessage.textContent = 'Не удалось загрузить данные UIS';
    } finally {
        uisPending = false;
    }
}

const uisRefresh = document.getElementById('uis-refresh');
const uisRefreshStatus = document.getElementById('uis-refresh-status');
uisRefresh.addEventListener('click', async () => {
    uisRefresh.disabled = true;
    uisRefreshStatus.hidden = false;
    uisRefreshStatus.textContent = 'Обновляю список UIS…';
    try {
        const response = await fetch(uisRefresh.dataset.url, {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'
        });
        const data = await response.json();
        if (response.ok) {
            window.location.reload();
            return;
        }
        if (Number.isInteger(data.remaining)) {
            const pageQuota = document.getElementById('uis-page-quota');
            pageQuota.textContent = data.remaining + ' из ' + pageQuota.dataset.limit + ' запросов';
        }
        uisRefreshStatus.textContent = data.message || 'Не удалось обновить список UIS';
    } catch {
        uisRefreshStatus.textContent = 'Не удалось обновить список UIS';
    } finally {
        uisRefresh.disabled = false;
    }
});

uisCreate.addEventListener('click', () => {
    if (confirm('Создать сотрудника в UIS с логином AD и последним сохранённым паролем?')) {
        manageUis({action: 'create'});
    }
});

uisSip.addEventListener('submit', event => {
    event.preventDefault();
    const action = event.submitter?.value || 'sip_create';
    const sipId = Number(document.getElementById('uis-sip-id').value);
    if (action === 'sip_link' && (!Number.isSafeInteger(sipId) || sipId < 1)) {
        uisMessage.textContent = 'Укажите ID SIP-линии';
        return;
    }
    manageUis({action, sip_id: sipId, virtual_number: document.getElementById('uis-virtual-number').value});
});

uisDelete.addEventListener('click', () => {
    if (uisButton.dataset.employeeActive === 'true') {
        if (confirm('Отключить учётку AD выбранного сотрудника? Это первый шаг перед удалением.')) {
            manageUis({action: 'disable'});
        }
        return;
    }
    manageUis({action: 'delete_preview'});
});

const deleteConfirm = document.getElementById('uis-delete-confirm');
const deleteLogin = document.getElementById('uis-delete-login');
const deletePlan = document.getElementById('uis-delete-plan');
let pendingDeletePlan;
deleteConfirm.addEventListener('submit', event => {
    event.preventDefault();
    if (deleteLogin.value !== uisButton.dataset.adLogin) {
        uisMessage.textContent = 'Введите точный логин AD';
        return;
    }
    deleteConfirm.hidden = true;
    manageUis({action: 'delete', confirm_login: deleteLogin.value, plan: pendingDeletePlan});
});

const uisFilters = document.querySelectorAll('[data-uis-filter]');
let selectedUisState = '';
const uisSearch = document.getElementById('uis-search');
const uisFilterEmpty = document.getElementById('uis-filter-empty');
const uisRows = document.querySelectorAll('[data-uis-state]');
uisFilters.forEach(button => {
    button.addEventListener('click', () => {
        selectedUisState = button.dataset.uisFilter;
        applyUisFilter();
    });
});
uisSearch.addEventListener('input', applyUisFilter);

function applyUisFilter() {
    const query = uisSearch.value.trim().toLowerCase();
    let visible = 0;
    const totals = {'': uisRows.length, linked: 0, unlinked: 0, review: 0};
    uisRows.forEach(row => {
        const fields = Array.from(row.cells).slice(0, 3).map(cell => cell.textContent.toLowerCase());
        const state = row.dataset.uisState;
        totals[state] += 1;
        const matchesStatus = !selectedUisState || state === selectedUisState;
        const matchesSearch = fields.some(field => field.includes(query));
        row.hidden = !(matchesStatus && matchesSearch);
        if (!row.hidden) visible += 1;
    });
    uisFilterEmpty.hidden = !uisRows.length || visible > 0;
    uisFilters.forEach(button => {
        const state = button.dataset.uisFilter;
        button.setAttribute('aria-pressed', String(state === selectedUisState));
        button.querySelector('[data-uis-count]').textContent = totals[state];
    });
}
applyUisFilter();

uisDialog.addEventListener('close', () => {
    uisProfile.replaceChildren();
    uisSip.reset();
});

async function manageUis(payload) {
    if (uisPending || !uisButton) return;
    uisPending = true;
    uisProfile.replaceChildren();
    uisMessage.textContent = 'Выполняю операцию…';
    try {
        const disabling = payload.action === 'disable';
        const response = await fetch(disabling ? uisButton.dataset.disableUrl : uisButton.dataset.uisManage, {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)
        });
        const data = await response.json();
        uisMessage.textContent = data.message || 'Не удалось выполнить операцию';
        if (Number.isInteger(data.remaining)) {
            const pageQuota = document.getElementById('uis-page-quota');
            pageQuota.textContent = data.remaining + ' из ' + pageQuota.dataset.limit + ' запросов';
            uisQuota.textContent = 'Сегодня осталось запросов: ' + data.remaining + ' из ' + pageQuota.dataset.limit;
        }
        if (!response.ok) return;
        if (payload.action === 'delete_preview') {
            pendingDeletePlan = data.plan;
            deleteConfirm.reset();
            deleteConfirm.hidden = false;
            deleteConfirm.querySelector('button').disabled = data.remaining < data.required;
            const lines = data.sip_lines.map(line => line.phone_number || ('ID ' + line.id)).join(', ');
            deletePlan.textContent = 'AD и панель — ' + data.login + '; UIS — ' +
                (data.plan.uis_id ?? 'запись уже отсутствует') + '; SIP — ' +
                (lines || 'нет линий') + '. Для удаления с повторной проверкой нужно запросов: ' +
                data.required + ', доступно: ' + data.remaining + '.';
            uisMessage.textContent = '';
        } else if (payload.action === 'delete' || disabling) {
            window.location.reload();
        } else if (payload.action === 'create') {
            uisButton.dataset.linked = 'true';
            uisButton.closest('tr').dataset.uisState = 'linked';
            applyUisFilter();
            uisButton.setAttribute('aria-label', `UIS: привязан. ${uisButton.dataset.employeeName}`);
            uisLink.hidden = true;
            uisCreate.hidden = true;
            uisSip.hidden = false;
        } else if (data.sip && uisDialog.open) {
            for (const [label, value] of Object.entries({
                'SIP-логин': data.sip.phone_number, 'SIP-пароль': data.sip.password, 'Сервер': data.sip.server
            })) {
                const term = document.createElement('dt');
                const detail = document.createElement('dd');
                term.textContent = label;
                detail.textContent = value || '—';
                uisProfile.append(term, detail);
            }
        }
    } catch {
        uisMessage.textContent = 'Не удалось проверить результат операции. Перед повтором обновите список.';
    } finally {
        uisPending = false;
    }
}
