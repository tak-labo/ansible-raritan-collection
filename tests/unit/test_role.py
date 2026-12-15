import os
import sys
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../plugins/modules'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../plugins/module_utils'))

import role


def assert_exit(module, changed):
    """exit_json is called once with the expected changed flag (and a diff)."""
    module.exit_json.assert_called_once()
    assert module.exit_json.call_args[1]['changed'] is changed


def make_module(params, check_mode=False):
    m = MagicMock()
    m.params = params
    m.check_mode = check_mode
    return m


def base_params(**overrides):
    p = {
        'host': '192.168.1.1', 'username': 'admin', 'password': 'pw',
        'validate_certs': True,
        'name': 'monitor',
        'description': None,
        'privileges': ['viewEverything'],
        'state': 'present',
    }
    p.update(overrides)
    return p


def make_priv(name, args=()):
    p = MagicMock()
    p.name = name
    p.args = list(args)
    return p


def make_role(role_id, name, privileges, description='', locked=False):
    r = MagicMock()
    r.id = role_id
    r.name = name
    r.info = MagicMock()
    r.info.description = description
    r.info.locked = locked
    r.info.privileges = privileges
    return r


def make_priv_desc(name):
    d = MagicMock()
    d.name = name
    return d


ADMIN = make_role(0, 'Admin', [make_priv('adminPrivilege')], 'System defined', locked=True)
OPERATOR = make_role(1, 'Operator', [make_priv('switchOutlet', ['all']), make_priv('viewLog')])
KNOWN_PRIVS = ['adminPrivilege', 'viewEverything', 'viewLog', 'switchOutlet', 'changePassword']


class TestRole:
    def _run(self, params, roles, check_mode=False):
        module = make_module(params, check_mode=check_mode)
        with patch('role.get_agent') as mga, patch('role.usermgmt') as mum:
            mga.return_value = MagicMock()
            mgr = mum.RoleManager.return_value
            mgr.getAllRoles.return_value = roles
            mgr.getAllPrivileges.return_value = [make_priv_desc(n) for n in KNOWN_PRIVS]
            mgr.createRoleFull.return_value = 0
            mgr.deleteRole.return_value = 0
            mum.Role.return_value.updateFull.return_value = 0
            # Build real-ish privilege/info objects so assertions can read them back.
            mum.Role.Privilege.side_effect = make_priv
            mum.Role.Info.side_effect = MagicMock
            role.run_module(module)
        return module, mgr, mum

    @staticmethod
    def _privs(objs):
        return sorted((p.name, tuple(p.args)) for p in objs)

    # --- present, role missing (create) ---------------------------------

    def test_create_role(self):
        module, mgr, _mum = self._run(base_params(description='read only'), [ADMIN, OPERATOR])
        mgr.createRoleFull.assert_called_once()
        name, info = mgr.createRoleFull.call_args[0]
        assert name == 'monitor'
        assert info.description == 'read only'
        assert info.locked is False
        assert self._privs(info.privileges) == [('viewEverything', ())]
        assert_exit(module, True)

    def test_create_requires_privileges(self):
        module, mgr, _unused = self._run(base_params(privileges=None), [ADMIN])
        module.fail_json.assert_called_once()
        assert 'privileges' in module.fail_json.call_args[1]['msg']
        mgr.createRoleFull.assert_not_called()

    def test_create_check_mode(self):
        module, mgr, _unused = self._run(base_params(), [ADMIN], check_mode=True)
        mgr.createRoleFull.assert_not_called()
        assert_exit(module, True)

    def test_create_fails_on_nonzero_rc(self):
        module = make_module(base_params())
        with patch('role.get_agent'), patch('role.usermgmt') as mum:
            mgr = mum.RoleManager.return_value
            mgr.getAllRoles.return_value = [ADMIN]
            mgr.getAllPrivileges.return_value = [make_priv_desc(n) for n in KNOWN_PRIVS]
            mgr.createRoleFull.return_value = 2
            role.run_module(module)
        module.fail_json.assert_called_once()

    # --- privilege syntax --------------------------------------------------

    def test_privilege_args_are_grouped_by_name(self):
        _module, mgr, _unused = self._run(
            base_params(privileges=['viewLog', 'switchOutlet:1', 'switchOutlet:2']), [ADMIN])
        _unused, info = mgr.createRoleFull.call_args[0]
        assert self._privs(info.privileges) == [('switchOutlet', ('1', '2')), ('viewLog', ())]

    def test_unknown_privilege_fails_with_available_names(self):
        module, mgr, _unused = self._run(base_params(privileges=['viewEverthing']), [ADMIN])
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]['msg']
        assert 'viewEverthing' in msg and 'viewEverything' in msg
        mgr.createRoleFull.assert_not_called()

    # --- present, role exists (update) -------------------------------------

    def test_no_change_when_privileges_match_in_any_order(self):
        existing = make_role(2, 'monitor', [make_priv('viewLog'), make_priv('switchOutlet', ['2', '1'])])
        module, _mgr, mum = self._run(
            base_params(privileges=['switchOutlet:1', 'switchOutlet:2', 'viewLog']), [ADMIN, existing])
        mum.Role.return_value.updateFull.assert_not_called()
        assert_exit(module, False)

    def test_update_privileges(self):
        existing = make_role(2, 'monitor', [make_priv('viewLog')])
        module, _mgr, mum = self._run(base_params(privileges=['viewEverything']), [ADMIN, existing])
        assert mum.Role.call_args[0][0] == '/auth/role/monitor'
        mum.Role.return_value.updateFull.assert_called_once_with(existing.info)
        assert self._privs(existing.info.privileges) == [('viewEverything', ())]
        assert_exit(module, True)

    def test_update_description_only(self):
        existing = make_role(2, 'monitor', [make_priv('viewEverything')], description='')
        module, _unused, mum = self._run(base_params(privileges=None, description='Zabbix'), [ADMIN, existing])
        assert existing.info.description == 'Zabbix'
        mum.Role.return_value.updateFull.assert_called_once()
        assert_exit(module, True)

    def test_omitted_options_leave_role_alone(self):
        existing = make_role(2, 'monitor', [make_priv('viewLog')], description='x')
        module, _unused, mum = self._run(base_params(privileges=None, description=None), [ADMIN, existing])
        mum.Role.return_value.updateFull.assert_not_called()
        assert_exit(module, False)

    def test_update_check_mode(self):
        existing = make_role(2, 'monitor', [make_priv('viewLog')])
        module, _unused, mum = self._run(base_params(), [ADMIN, existing], check_mode=True)
        mum.Role.return_value.updateFull.assert_not_called()
        assert_exit(module, True)

    def test_locked_role_cannot_be_changed(self):
        module, _unused, mum = self._run(base_params(name='Admin', privileges=['viewEverything']), [ADMIN])
        module.fail_json.assert_called_once()
        assert 'locked' in module.fail_json.call_args[1]['msg']
        mum.Role.return_value.updateFull.assert_not_called()

    def test_locked_role_unchanged_is_ok(self):
        module, _unused, _unused = self._run(base_params(name='Admin', privileges=['adminPrivilege']), [ADMIN])
        assert_exit(module, False)

    # --- absent --------------------------------------------------------------

    def test_absent_deletes(self):
        existing = make_role(2, 'monitor', [make_priv('viewEverything')])
        module, mgr, _unused = self._run(base_params(state='absent', privileges=None), [ADMIN, existing])
        mgr.deleteRole.assert_called_once_with('monitor')
        assert_exit(module, True)

    def test_absent_missing_is_noop(self):
        module, mgr, _unused = self._run(base_params(state='absent', privileges=None), [ADMIN])
        mgr.deleteRole.assert_not_called()
        assert_exit(module, False)

    def test_absent_check_mode(self):
        existing = make_role(2, 'monitor', [make_priv('viewEverything')])
        module, mgr, _unused = self._run(
            base_params(state='absent', privileges=None), [ADMIN, existing], check_mode=True)
        mgr.deleteRole.assert_not_called()
        assert_exit(module, True)

    def test_absent_locked_fails(self):
        module, mgr, _unused = self._run(base_params(name='Admin', state='absent', privileges=None), [ADMIN])
        module.fail_json.assert_called_once()
        mgr.deleteRole.assert_not_called()

    # --- plumbing ------------------------------------------------------------

    def test_role_manager_target_path(self):
        _unused, _unused, mum = self._run(base_params(), [ADMIN])
        assert mum.RoleManager.call_args[0][0] == '/auth/role'

    def test_fail_on_connection_error(self):
        module = make_module(base_params())
        with patch('role.get_agent') as mga, patch('role.usermgmt'):
            mga.side_effect = Exception('connection refused')
            role.run_module(module)
        module.fail_json.assert_called_once()


class TestRoleDiff(TestRole):
    """--diff output: name, description and sorted privileges (arguments as name:arg)."""

    def _diff(self, params, roles, check_mode=True):
        module, _unused, _unused = self._run(params, roles, check_mode=check_mode)
        return module.exit_json.call_args[1]['diff']

    def test_create_diff(self):
        d = self._diff(base_params(privileges=['viewLog', 'switchOutlet:2', 'switchOutlet:1'],
                                   description='ro'), [ADMIN])
        assert d['before'] == {}
        assert d['after'] == {'name': 'monitor', 'description': 'ro',
                              'privileges': ['switchOutlet:1', 'switchOutlet:2', 'viewLog']}

    def test_update_diff_shows_before_and_after(self):
        existing = make_role(2, 'monitor', [make_priv('viewLog'), make_priv('switchOutlet', ['2'])], 'old')
        d = self._diff(base_params(privileges=['viewEverything'], description='new'), [ADMIN, existing])
        assert d['before'] == {'name': 'monitor', 'description': 'old',
                               'privileges': ['switchOutlet:2', 'viewLog']}
        assert d['after'] == {'name': 'monitor', 'description': 'new', 'privileges': ['viewEverything']}

    def test_unchanged_diff_is_equal(self):
        existing = make_role(2, 'monitor', [make_priv('viewEverything')], 'x')
        d = self._diff(base_params(), [ADMIN, existing])
        assert d['before'] == d['after']

    def test_absent_diff(self):
        existing = make_role(2, 'monitor', [make_priv('viewLog')], 'x')
        d = self._diff(base_params(state='absent'), [ADMIN, existing])
        assert d['before']['privileges'] == ['viewLog']
        assert d['after'] == {}
