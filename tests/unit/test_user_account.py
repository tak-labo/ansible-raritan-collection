import os
import sys
from typing import ClassVar
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../plugins/modules'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../plugins/module_utils'))

import user_account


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
        'target_user': 'admin',
        'state': 'present',
        'new_password': 'NewPassw0rd!',
        'snmp_v3_enabled': True,
        'sec_level': 'auth_priv',
        'auth_protocol': 'sha256',
        'priv_protocol': 'aes128',
        'use_password_as_auth_passphrase': True,
        'auth_passphrase': None,
        'use_auth_passphrase_as_priv_passphrase': True,
        'priv_passphrase': None,
    }
    p.update(overrides)
    return p


def make_snmp_settings(enabled=False, sec_level=None, auth_proto=None,
                       priv_proto=None, use_pw_as_auth=True, use_auth_as_priv=True):
    s = MagicMock()
    s.enabled = enabled
    s.secLevel = sec_level or 'AUTH_PRIV'
    s.authProtocol = auth_proto or 'SHA1'
    s.privProtocol = priv_proto or 'AES128'
    s.usePasswordAsAuthPassphrase = use_pw_as_auth
    s.useAuthPassphraseAsPrivPassphrase = use_auth_as_priv
    s.authPassphrase = ''
    s.privPassphrase = ''
    return s


def make_user_info(snmp_settings=None):
    info = MagicMock()
    info.snmpV3Settings = snmp_settings or make_snmp_settings()
    info.enabled = True
    return info


class TestUserAccount:
    def _setup(self, mock_get_agent, mock_usermgmt, info=None,
               existing_users=None):
        mock_get_agent.return_value = MagicMock()

        mock_mgr = MagicMock()
        mock_usermgmt.UserManager.return_value = mock_mgr
        mock_mgr.getAccountNames.return_value = existing_users if existing_users is not None else ['admin']
        mock_mgr.deleteAccount.return_value = 0
        mock_mgr.createAccountFull.return_value = 0

        mock_user = MagicMock()
        mock_usermgmt.User.return_value = mock_user
        mock_user.getInfo.return_value = info or make_user_info()
        mock_user.updateAccountFull.return_value = 0

        mock_usermgmt.UserInfo.return_value = make_user_info()

        mock_usermgmt.SnmpV3SecLevel.NO_AUTH_NO_PRIV = 'NO_AUTH_NO_PRIV'
        mock_usermgmt.SnmpV3SecLevel.AUTH_NO_PRIV = 'AUTH_NO_PRIV'
        mock_usermgmt.SnmpV3SecLevel.AUTH_PRIV = 'AUTH_PRIV'
        mock_usermgmt.SnmpV3AuthProto.MD5 = 'MD5'
        mock_usermgmt.SnmpV3AuthProto.SHA1 = 'SHA1'
        mock_usermgmt.SnmpV3AuthProto.SHA224 = 'SHA224'
        mock_usermgmt.SnmpV3AuthProto.SHA256 = 'SHA256'
        mock_usermgmt.SnmpV3AuthProto.SHA384 = 'SHA384'
        mock_usermgmt.SnmpV3AuthProto.SHA512 = 'SHA512'
        mock_usermgmt.SnmpV3PrivProto.DES = 'DES'
        mock_usermgmt.SnmpV3PrivProto.AES128 = 'AES128'
        mock_usermgmt.SnmpV3PrivProto.AES192 = 'AES192'
        mock_usermgmt.SnmpV3PrivProto.AES256 = 'AES256'
        mock_usermgmt.SnmpV3PrivProto.AES192_3DES = 'AES192_3DES'
        mock_usermgmt.SnmpV3PrivProto.AES256_3DES = 'AES256_3DES'

        return mock_mgr, mock_user

    # ------------------------------------------------------------------
    # state: present — user exists (update path)
    # ------------------------------------------------------------------

    def test_enable_snmpv3(self):
        info = make_user_info(make_snmp_settings(enabled=False))
        module = make_module(base_params(snmp_v3_enabled=True))
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            _mgr, user = self._setup(mga, mum, info)
            user_account.run_module(module)
        user.updateAccountFull.assert_called_once_with('NewPassw0rd!', info)
        assert_exit(module, True)

    def test_no_change_when_matches(self):
        s = make_snmp_settings(
            enabled=True, sec_level='AUTH_PRIV',
            auth_proto='SHA256', priv_proto='AES128',
            use_pw_as_auth=True, use_auth_as_priv=True,
        )
        info = make_user_info(s)
        module = make_module(base_params())
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum, \
                patch.dict(user_account.SEC_LEVEL_MAP, {'auth_priv': 'AUTH_PRIV'}), \
                patch.dict(user_account.AUTH_PROTO_MAP, {'sha256': 'SHA256'}), \
                patch.dict(user_account.PRIV_PROTO_MAP, {'aes128': 'AES128'}):
            _mgr, user = self._setup(mga, mum, info)
            user_account.run_module(module)
        user.updateAccountFull.assert_not_called()
        assert_exit(module, False)

    def test_change_auth_protocol(self):
        s = make_snmp_settings(enabled=True, sec_level='AUTH_PRIV',
                               auth_proto='SHA256', priv_proto='AES128')
        info = make_user_info(s)
        module = make_module(base_params(auth_protocol='sha512'))
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum, \
                patch.dict(user_account.SEC_LEVEL_MAP, {'auth_priv': 'AUTH_PRIV'}), \
                patch.dict(user_account.AUTH_PROTO_MAP, {'sha512': 'SHA512'}), \
                patch.dict(user_account.PRIV_PROTO_MAP, {'aes128': 'AES128'}):
            _mgr, user = self._setup(mga, mum, info)
            user_account.run_module(module)
        user.updateAccountFull.assert_called_once()
        assert_exit(module, True)

    def test_passphrase_always_triggers_change(self):
        s = make_snmp_settings(enabled=True, use_pw_as_auth=False)
        info = make_user_info(s)
        module = make_module(base_params(
            use_password_as_auth_passphrase=False,
            auth_passphrase='mysecret',
        ))
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum, \
                patch.dict(user_account.SEC_LEVEL_MAP, {'auth_priv': 'AUTH_PRIV'}), \
                patch.dict(user_account.AUTH_PROTO_MAP, {'sha256': 'SHA256'}), \
                patch.dict(user_account.PRIV_PROTO_MAP, {'aes128': 'AES128'}):
            _mgr, user = self._setup(mga, mum, info)
            user_account.run_module(module)
        user.updateAccountFull.assert_called_once()
        assert_exit(module, True)

    def test_check_mode_does_not_call_update(self):
        info = make_user_info(make_snmp_settings(enabled=False))
        module = make_module(base_params(), check_mode=True)
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            _mgr, user = self._setup(mga, mum, info)
            user_account.run_module(module)
        user.updateAccountFull.assert_not_called()
        assert_exit(module, True)

    def test_user_target_path(self):
        info = make_user_info(make_snmp_settings(enabled=False))
        module = make_module(base_params(target_user='testuser'))
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            _mgr, _user = self._setup(mga, mum, info, existing_users=['testuser'])
            user_account.run_module(module)
        mum.User.assert_called_once_with('/auth/user/testuser', mga.return_value)

    def test_fail_on_getinfo_error(self):
        module = make_module(base_params())
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            _mgr, user = self._setup(mga, mum)
            user.getInfo.side_effect = Exception('not found')
            user_account.run_module(module)
        module.fail_json.assert_called_once()
        assert 'admin' in module.fail_json.call_args[1]['msg']

    def test_fail_on_connection_error(self):
        module = make_module(base_params())
        with patch('user_account.get_agent', side_effect=Exception('timeout')):
            user_account.run_module(module)
        module.fail_json.assert_called_once()
        assert 'timeout' in module.fail_json.call_args[1]['msg']

    # ------------------------------------------------------------------
    # state: present — user does not exist (create path)
    # ------------------------------------------------------------------

    def test_create_user_when_not_exists(self):
        module = make_module(base_params(target_user='newuser'))
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            mgr, user = self._setup(mga, mum, existing_users=[])
            user_account.run_module(module)
        # Two-step creation: createAccountFull(temp_pw) then updateAccountFull(new_pw)
        mgr.createAccountFull.assert_called_once()
        user.updateAccountFull.assert_called_once()
        assert_exit(module, True)

    def test_create_fails_without_new_password(self):
        module = make_module(base_params(target_user='newuser', new_password=None))
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            self._setup(mga, mum, existing_users=[])
            user_account.run_module(module)
        module.fail_json.assert_called_once()
        assert 'new_password' in module.fail_json.call_args[1]['msg']

    def test_create_check_mode_does_not_call_create(self):
        module = make_module(base_params(target_user='newuser'), check_mode=True)
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            mgr, _user = self._setup(mga, mum, existing_users=[])
            user_account.run_module(module)
        mgr.createAccountFull.assert_not_called()
        assert_exit(module, True)

    # ------------------------------------------------------------------
    # state: absent
    # ------------------------------------------------------------------

    def test_absent_deletes_existing_user(self):
        module = make_module(base_params(state='absent', target_user='admin'))
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            mgr, _user = self._setup(mga, mum, existing_users=['admin'])
            user_account.run_module(module)
        mgr.deleteAccount.assert_called_once_with('admin')
        assert_exit(module, True)

    def test_absent_no_change_when_user_missing(self):
        module = make_module(base_params(state='absent', target_user='ghost'))
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            mgr, _user = self._setup(mga, mum, existing_users=['admin'])
            user_account.run_module(module)
        mgr.deleteAccount.assert_not_called()
        assert_exit(module, False)

    def test_absent_check_mode_does_not_delete(self):
        module = make_module(base_params(state='absent', target_user='admin'), check_mode=True)
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum:
            mgr, _user = self._setup(mga, mum, existing_users=['admin'])
            user_account.run_module(module)
        mgr.deleteAccount.assert_not_called()
        assert_exit(module, True)


# ----------------------------------------------------------------------
# roles
# ----------------------------------------------------------------------

def make_role(role_id, name):
    r = MagicMock()
    r.id = role_id
    r.name = name
    return r


class TestUserAccountRoles:
    _setup = TestUserAccount._setup
    ROLES: ClassVar[list] = [make_role(0, 'Admin'), make_role(1, 'Operator'), make_role(2, 'monitor')]

    def _setup_roles(self, mock_get_agent, mock_usermgmt, info, existing_users=None):
        mgr, user = self._setup(mock_get_agent, mock_usermgmt, info, existing_users)
        mock_usermgmt.RoleManager.return_value.getAllRoles.return_value = self.ROLES
        return mgr, user

    @staticmethod
    def _info_matching_snmp(role_ids):
        # SNMPv3 already in the desired state, so only roles can cause a change.
        s = make_snmp_settings(enabled=True, sec_level='AUTH_PRIV', auth_proto='SHA256',
                               priv_proto='AES128', use_pw_as_auth=True, use_auth_as_priv=True)
        info = make_user_info(s)
        info.roleIds = list(role_ids)
        return info

    def _run(self, params, info, check_mode=False, existing_users=None):
        module = make_module(params, check_mode=check_mode)
        with patch('user_account.get_agent') as mga, \
                patch('user_account.usermgmt') as mum, \
                patch.dict(user_account.SEC_LEVEL_MAP, {'auth_priv': 'AUTH_PRIV'}), \
                patch.dict(user_account.AUTH_PROTO_MAP, {'sha256': 'SHA256'}), \
                patch.dict(user_account.PRIV_PROTO_MAP, {'aes128': 'AES128'}):
            mgr, user = self._setup_roles(mga, mum, info, existing_users)
            user_account.run_module(module)
        return module, mgr, user, mum

    def test_roles_assigned_by_name(self):
        info = self._info_matching_snmp([1])
        module, _unused, user, _unused = self._run(base_params(roles=['monitor']), info)
        assert info.roleIds == [2]
        user.updateAccountFull.assert_called_once_with('NewPassw0rd!', info)
        assert_exit(module, True)

    def test_roles_no_change_when_same_set(self):
        info = self._info_matching_snmp([2, 1])
        module, _unused, user, _unused = self._run(base_params(roles=['Operator', 'monitor']), info)
        user.updateAccountFull.assert_not_called()
        assert_exit(module, False)

    def test_roles_omitted_leaves_role_ids_alone(self):
        info = self._info_matching_snmp([1])
        module, _unused, _user, mum = self._run(base_params(), info)
        assert info.roleIds == [1]
        mum.RoleManager.assert_not_called()
        assert_exit(module, False)

    def test_unknown_role_fails_with_available_names(self):
        info = self._info_matching_snmp([1])
        module, _unused, user, _unused = self._run(base_params(roles=['nosuchrole']), info)
        module.fail_json.assert_called_once()
        msg = module.fail_json.call_args[1]['msg']
        assert 'nosuchrole' in msg and 'monitor' in msg
        user.updateAccountFull.assert_not_called()

    def test_role_manager_target_path(self):
        info = self._info_matching_snmp([1])
        _unused, _unused, _unused, mum = self._run(base_params(roles=['monitor']), info)
        assert mum.RoleManager.call_args[0][0] == '/auth/role'

    def test_roles_change_needs_new_password(self):
        info = self._info_matching_snmp([1])
        module, _unused, user, _unused = self._run(base_params(roles=['monitor'], new_password=None), info)
        module.fail_json.assert_called_once()
        assert 'new_password' in module.fail_json.call_args[1]['msg']
        user.updateAccountFull.assert_not_called()

    def test_roles_check_mode_reports_change_without_update(self):
        info = self._info_matching_snmp([1])
        module, _unused, user, _unused = self._run(base_params(roles=['monitor']), info, check_mode=True)
        user.updateAccountFull.assert_not_called()
        assert_exit(module, True)

    def test_create_user_with_roles(self):
        info = self._info_matching_snmp([])
        module, mgr, user, _unused = self._run(base_params(target_user='newuser', roles=['monitor']),
                                               info, existing_users=[])
        mgr.createAccountFull.assert_called_once()
        assert info.roleIds == [2]
        user.updateAccountFull.assert_called_once_with('NewPassw0rd!', info)
        assert_exit(module, True)


class TestUserAccountCheckModeRoles(TestUserAccountRoles):
    """#32: a role created by an earlier task is not there in check mode."""

    def test_unknown_role_in_check_mode_warns_and_reports_change(self):
        info = self._info_matching_snmp([1])
        module, _unused, user, _unused = self._run(base_params(roles=['pending-role']), info, check_mode=True)
        module.fail_json.assert_not_called()
        module.warn.assert_called_once()
        assert 'pending-role' in module.warn.call_args[0][0]
        user.updateAccountFull.assert_not_called()
        assert_exit(module, True)

    def test_unknown_role_outside_check_mode_still_fails(self):
        info = self._info_matching_snmp([1])
        module, _unused, user, _unused = self._run(base_params(roles=['pending-role']), info)
        module.fail_json.assert_called_once()
        module.warn.assert_not_called()
        user.updateAccountFull.assert_not_called()

    def test_unknown_role_in_check_mode_creating_user(self):
        info = self._info_matching_snmp([])
        module, mgr, _unused, _unused = self._run(base_params(target_user='newuser', roles=['pending-role']),
                                                  info, check_mode=True, existing_users=[])
        module.fail_json.assert_not_called()
        mgr.createAccountFull.assert_not_called()
        assert_exit(module, True)
        assert module.exit_json.call_args[1]['diff']['after']['roles'] == ['pending-role']


class TestUserAccountDiff(TestUserAccountRoles):
    def _diff(self, params, info, **kw):
        module, _unused, _unused, _unused = self._run(params, info, **kw)
        return module.exit_json.call_args[1]['diff']

    def test_update_diff_has_roles_by_name(self):
        info = self._info_matching_snmp([1])
        d = self._diff(base_params(roles=['monitor']), info, check_mode=True)
        assert d['before']['roles'] == ['Operator']
        assert d['after']['roles'] == ['monitor']
        assert d['before']['name'] == d['after']['name'] == 'admin'

    def test_unchanged_diff_is_equal(self):
        info = self._info_matching_snmp([2])
        d = self._diff(base_params(roles=['monitor']), info)
        assert d['before'] == d['after']

    def test_snmp_change_shows_in_diff_and_roles_omitted(self):
        info = self._info_matching_snmp([1])
        info.snmpV3Settings.authProtocol = 'MD5'
        d = self._diff(base_params(), info, check_mode=True)
        assert d['before']['auth_protocol'] == 'MD5'
        assert d['after']['auth_protocol'] == 'SHA256'
        assert 'roles' not in d['before']

    def test_diff_never_contains_secrets(self):
        info = self._info_matching_snmp([1])
        d = self._diff(base_params(auth_passphrase='SECRETAUTH', priv_passphrase='SECRETPRIV'),
                       info, check_mode=True)
        text = repr(d)
        for secret in ('SECRETAUTH', 'SECRETPRIV', 'NewPassw0rd!'):
            assert secret not in text

    def test_create_diff(self):
        info = self._info_matching_snmp([])
        d = self._diff(base_params(target_user='newuser', roles=['monitor']), info,
                       existing_users=[])
        assert d['before'] == {'name': 'newuser', 'roles': []}
        assert d['after']['roles'] == ['monitor']

    def test_absent_diff(self):
        info = self._info_matching_snmp([1])
        d = self._diff(base_params(state='absent', roles=None), info)
        assert d['after'] == {}
        assert d['before']['name'] == 'admin'


class TestUserAccountEnabled(TestUserAccountRoles):
    def test_create_defaults_to_enabled(self):
        info = self._info_matching_snmp([])
        info.enabled = False
        module, _unused, user, _unused = self._run(base_params(target_user='newuser'), info, existing_users=[])
        assert info.enabled is True
        user.updateAccountFull.assert_called_once_with('NewPassw0rd!', info)
        assert module.exit_json.call_args[1]['diff']['after']['enabled'] is True

    def test_create_enabled_false(self):
        info = self._info_matching_snmp([])
        info.enabled = False
        module, _unused, _unused, _unused = self._run(base_params(target_user='newuser', enabled=False), info,
                                                      existing_users=[])
        assert info.enabled is False
        assert module.exit_json.call_args[1]['diff']['after']['enabled'] is False

    def test_create_check_mode_diff_shows_enabled(self):
        info = self._info_matching_snmp([])
        module, mgr, _unused, _mum = self._run(base_params(target_user='newuser'), info,
                                               check_mode=True, existing_users=[])
        mgr.createAccountFull.assert_not_called()
        assert module.exit_json.call_args[1]['diff']['after']['enabled'] is True

    def test_existing_user_unchanged_when_omitted(self):
        info = self._info_matching_snmp([1])
        info.enabled = False
        module, _unused, user, _unused = self._run(base_params(), info)
        assert info.enabled is False
        user.updateAccountFull.assert_not_called()
        assert_exit(module, False)

    def test_existing_user_enable_is_a_change(self):
        info = self._info_matching_snmp([1])
        info.enabled = False
        module, _unused, user, _unused = self._run(base_params(enabled=True), info)
        assert info.enabled is True
        user.updateAccountFull.assert_called_once_with('NewPassw0rd!', info)
        d = module.exit_json.call_args[1]['diff']
        assert d['before']['enabled'] is False and d['after']['enabled'] is True

    def test_existing_user_already_matching_is_idempotent(self):
        info = self._info_matching_snmp([1])
        module, _unused, user, _unused = self._run(base_params(enabled=True), info)
        user.updateAccountFull.assert_not_called()
        assert_exit(module, False)

    def test_existing_user_disable(self):
        info = self._info_matching_snmp([1])
        module, _unused, _user, _unused = self._run(base_params(enabled=False), info)
        assert info.enabled is False
        assert_exit(module, True)
