import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../plugins/modules'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../plugins/module_utils'))

import scep_config


def make_module(params, check_mode=False):
    module = MagicMock()
    module.params = params
    module.check_mode = check_mode
    return module


def base_params(**overrides):
    params = {
        'host': '192.168.1.1',
        'username': 'admin',
        'password': 'pw',
        'validate_certs': True,
        'state': 'present',
        'url': None,
        'ca_cert_fingerprint': None,
        'renew_days_before_expiry': None,
        'pending_wait_time_seconds': None,
        'pending_retries': None,
        'skip_verification_of_issued_cert_chain': None,
        'challenge': None,
        'common_name': None,
        'country': None,
        'state_or_province': None,
        'locality': None,
        'organization': None,
        'organizational_unit': None,
        'names': None,
        'rsa_key_length': None,
    }
    params.update(overrides)
    return params


def make_settings(**overrides):
    values = {
        'url': 'https://scep.example.net/scep',
        'caCertFingerprint': 'aa:bb:cc',
        'renewDaysBeforeExpiry': 30,
        'pendingWaitTimeSeconds': 30,
        'pendingRetries': 10,
        'skipVerificationOfIssuedCertChain': False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def make_cert_module(manager=None):
    cert_module = MagicMock()
    cert_module.Scep.NO_ERROR = 0
    cert_module.Scep.ScepSettings.side_effect = SimpleNamespace
    cert_module.Scep.EnrollmentData.side_effect = SimpleNamespace
    cert_module.ServerSSLCert.KeyType.KEY_TYPE_RSA = 'RSA'
    cert_module.ServerSSLCert.CommonAttributes.side_effect = SimpleNamespace
    cert_module.ServerSSLCert.KeyInfo.side_effect = SimpleNamespace
    cert_module.ServerSSLCert.ReqInfo.side_effect = SimpleNamespace
    cert_module.Scep.return_value = manager or MagicMock()
    return cert_module


def make_manager(enabled=True, settings=None, initial_data=None):
    manager = MagicMock()
    manager.getStatus.return_value = SimpleNamespace(enabled=enabled)
    manager.getSettings.return_value = settings or make_settings()
    if initial_data is None:
        initial_data = SimpleNamespace(
            certInfo=SimpleNamespace(
                subject=SimpleNamespace(
                    country='JP',
                    stateOrProvince='',
                    locality='',
                    organization='Example Corp',
                    organizationalUnit='',
                    commonName='pdu.example.net',
                ),
                names=['pdu.example.net'],
                keyInfo=SimpleNamespace(rsaKeyLength=2048),
            )
        )
    manager.getInitialEnrollmentData.return_value = initial_data
    manager.enableScep.return_value = 0
    manager.setSettings.return_value = 0
    return manager


class TestScepConfig:
    def test_no_change_when_settings_match(self):
        module = make_module(base_params())
        manager = make_manager()
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        manager.setSettings.assert_not_called()
        manager.enableScep.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_updates_settings_idempotently(self):
        module = make_module(base_params(renew_days_before_expiry=45))
        manager = make_manager(settings=make_settings(renewDaysBeforeExpiry=30))
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        manager.setSettings.assert_called_once()
        desired = manager.setSettings.call_args.args[0]
        assert desired.renewDaysBeforeExpiry == 45
        assert desired.url == 'https://scep.example.net/scep'
        module.exit_json.assert_called_once_with(changed=True)

    def test_check_mode_does_not_change_settings(self):
        module = make_module(base_params(url='https://new-scep.example.net/scep'), check_mode=True)
        manager = make_manager()
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        manager.setSettings.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_initial_enrollment_configures_native_renewal(self):
        module = make_module(base_params(
            url='https://scep.example.net/scep',
            ca_cert_fingerprint='aa:bb:cc',
            renew_days_before_expiry=30,
            pending_wait_time_seconds=30,
            pending_retries=10,
            challenge='initial-secret',
            common_name='pdu.example.net',
            country='JP',
            organization='Example Corp',
            names=['pdu.example.net'],
        ))
        manager = make_manager(enabled=False)
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        manager.enableScep.assert_called_once()
        enrollment_data, settings = manager.enableScep.call_args.args
        assert enrollment_data.challenge == 'initial-secret'
        assert enrollment_data.certInfo.subject.commonName == 'pdu.example.net'
        assert enrollment_data.certInfo.subject.country == 'JP'
        assert enrollment_data.certInfo.names == ['pdu.example.net']
        assert enrollment_data.certInfo.keyInfo.rsaKeyLength == 2048
        assert settings.renewDaysBeforeExpiry == 30
        module.exit_json.assert_called_once_with(changed=True)

    def test_initial_enrollment_requires_renewal_configuration(self):
        module = make_module(base_params())
        manager = make_manager(enabled=False)
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        manager.enableScep.assert_not_called()
        module.fail_json.assert_called_once()
        assert 'url' in module.fail_json.call_args.kwargs['msg']
        assert 'challenge' in module.fail_json.call_args.kwargs['msg']

    def test_initial_enrollment_check_mode_does_not_enable(self):
        module = make_module(base_params(
            url='https://scep.example.net/scep',
            ca_cert_fingerprint='aa:bb:cc',
            renew_days_before_expiry=30,
            challenge='initial-secret',
            common_name='pdu.example.net',
        ), check_mode=True)
        manager = make_manager(enabled=False)
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        manager.enableScep.assert_not_called()
        module.exit_json.assert_called_once_with(changed=True)

    def test_initial_identity_change_is_rejected_while_enabled(self):
        module = make_module(base_params(common_name='other.example.net'))
        manager = make_manager()
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        manager.setSettings.assert_not_called()
        module.fail_json.assert_called_once()
        assert 'cannot be changed' in module.fail_json.call_args.kwargs['msg']

    def test_absent_discards_scep(self):
        module = make_module(base_params(state='absent'))
        manager = make_manager(enabled=True)
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        manager.discardScep.assert_called_once_with()
        module.exit_json.assert_called_once_with(changed=True)

    def test_absent_is_idempotent(self):
        module = make_module(base_params(state='absent'))
        manager = make_manager(enabled=False)
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        manager.discardScep.assert_not_called()
        module.exit_json.assert_called_once_with(changed=False)

    def test_enable_error_code_fails_without_exposing_challenge(self):
        module = make_module(base_params(
            url='https://scep.example.net/scep',
            ca_cert_fingerprint='aa:bb:cc',
            renew_days_before_expiry=30,
            challenge='do-not-return-this',
            common_name='pdu.example.net',
        ))
        manager = make_manager(enabled=False)
        manager.enableScep.return_value = 1
        cert_module = make_cert_module(manager)
        with patch('scep_config.get_agent'), patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        message = module.fail_json.call_args.kwargs['msg']
        assert 'error code: 1' in message
        assert 'do-not-return-this' not in message

    def test_sdk_without_scep_api_fails_clearly(self):
        module = make_module(base_params())
        cert_module = SimpleNamespace()
        with patch('scep_config.cert', cert_module):
            scep_config.run_module(module)
        module.fail_json.assert_called_once()
        assert '4.4.1.53217' in module.fail_json.call_args.kwargs['msg']

    def test_connection_error(self):
        module = make_module(base_params())
        cert_module = make_cert_module()
        with patch('scep_config.cert', cert_module), patch('scep_config.get_agent', side_effect=Exception('timeout')):
            scep_config.run_module(module)
        module.fail_json.assert_called_once()
        assert 'timeout' in module.fail_json.call_args.kwargs['msg']
