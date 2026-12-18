# Copyright (c) 2026 Takahiro Nagafuchi
# Licensed under the MIT License. See LICENSE.

DOCUMENTATION = r"""
---
module: scep_config
short_description: Configure automatic TLS certificate enrollment and renewal with SCEP
description:
  - Enables and configures the PDU's built-in Simple Certificate Enrollment Protocol (SCEP) client.
  - On supported PX3/PX4 devices with Xerus firmware 4.4.0 or later, the PDU can renew its TLS certificate
    automatically.
  - Enabling SCEP starts a new initial enrollment and resets any existing SCEP setup.
  - Use state=absent to discard SCEP settings and return to manual certificate management.
version_added: "1.4.0"
author:
  - Takahiro Nagafuchi (@tak)
options:
  host:
    description: PDU hostname or IP address.
    required: true
    type: str
  username:
    description: Authentication username.
    required: true
    type: str
  password:
    description: Authentication password.
    required: true
    type: str
  validate_certs:
    description: Validate the PDU TLS certificate when connecting.
    type: bool
    default: true
  state:
    description: Whether native SCEP enrollment should be configured or discarded.
    type: str
    choices: [present, absent]
    default: present
  url:
    description: SCEP server URL.
    type: str
  ca_cert_fingerprint:
    description: Fingerprint of the trusted SCEP CA certificate, in the format expected by the PDU.
    type: str
  renew_days_before_expiry:
    description:
      - Start automatic renewal when the active certificate has fewer than this many days remaining.
      - Must be greater than zero.
    type: int
  pending_wait_time_seconds:
    description: Seconds between polling requests while the CA has a certificate request pending; zero is allowed.
    type: int
  pending_retries:
    description: Number of polling requests while the CA has a certificate request pending; zero is allowed.
    type: int
  skip_verification_of_issued_cert_chain:
    description:
      - Do not verify that the issued certificate chain reaches the configured SCEP CA certificate.
      - Keep false unless there is a specific PKI requirement.
    type: bool
  challenge:
    description: Shared secret used by the CA to authenticate the initial enrollment. It is not re-sent during renewal.
    type: str
  common_name:
    description: Certificate subject common name. Required for initial enrollment.
    type: str
  country:
    description: Certificate subject country code.
    type: str
  state_or_province:
    description: Certificate subject state or province.
    type: str
  locality:
    description: Certificate subject locality or city.
    type: str
  organization:
    description: Certificate subject organization.
    type: str
  organizational_unit:
    description: Certificate subject organizational unit.
    type: str
  names:
    description:
      - DNS names and/or IP addresses to request in the certificate.
      - If omitted or empty, the common name is used as the sole name.
    type: list
    elements: str
  rsa_key_length:
    description:
      - RSA key length for the initial certificate request (2048 or 3072 bits).
      - Defaults to 2048 when first enabling SCEP.
    type: int
    choices: [2048, 3072]
"""

EXAMPLES = r"""
- name: Enable PDU-managed certificate renewal through SCEP
  taklabo.raritan_xerus.scep_config:
    host: "{{ inventory_hostname }}"
    username: "{{ pdu_username }}"
    password: "{{ pdu_password }}"
    validate_certs: true
    state: present
    url: https://scep.example.net/certsrv/mscep/mscep.dll
    ca_cert_fingerprint: "{{ scep_ca_fingerprint }}"
    renew_days_before_expiry: 30
    pending_wait_time_seconds: 30
    pending_retries: 10
    challenge: "{{ scep_challenge }}"
    common_name: "{{ inventory_hostname }}"
    names:
      - "{{ inventory_hostname }}"
    country: JP
    organization: Example Corp

- name: Stop SCEP and return to manual certificate management
  taklabo.raritan_xerus.scep_config:
    host: "{{ inventory_hostname }}"
    username: "{{ pdu_username }}"
    password: "{{ pdu_password }}"
    state: absent
"""

RETURN = r"""# """

import os
import sys

try:
    from ansible.module_utils.basic import AnsibleModule
    from ansible_collections.taklabo.raritan_xerus.plugins.module_utils.raritan_client import get_agent
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../module_utils'))
    from raritan_client import get_agent

from raritan.rpc import cert

SCEP_TARGET = '/scep'

_SETTING_OPTIONS = {
    'url': 'url',
    'ca_cert_fingerprint': 'caCertFingerprint',
    'renew_days_before_expiry': 'renewDaysBeforeExpiry',
    'pending_wait_time_seconds': 'pendingWaitTimeSeconds',
    'pending_retries': 'pendingRetries',
    'skip_verification_of_issued_cert_chain': 'skipVerificationOfIssuedCertChain',
}

_SUBJECT_OPTIONS = {
    'country': 'country',
    'state_or_province': 'stateOrProvince',
    'locality': 'locality',
    'organization': 'organization',
    'organizational_unit': 'organizationalUnit',
    'common_name': 'commonName',
}

_INITIAL_OPTIONS = (*_SUBJECT_OPTIONS, 'names', 'rsa_key_length')
_IDENTITY_CHANGE_ERROR = (
    'Initial SCEP identity cannot be changed while SCEP is enabled; '
    'discard and configure SCEP again to change it.'
)


def _fail(module, msg):
    module.fail_json(msg=msg)


def _build_settings(scep_api, params, current=None):
    values = {}
    defaults = {
        'url': '',
        'ca_cert_fingerprint': '',
        'renew_days_before_expiry': 0,
        'pending_wait_time_seconds': 0,
        'pending_retries': 0,
        'skip_verification_of_issued_cert_chain': False,
    }
    for option, attribute in _SETTING_OPTIONS.items():
        requested = params.get(option)
        if requested is not None:
            values[attribute] = requested
        elif current is not None:
            values[attribute] = getattr(current, attribute)
        else:
            values[attribute] = defaults[option]
    return scep_api.ScepSettings(**values)


def _validate_initial_options(module, params):
    required = ('url', 'ca_cert_fingerprint', 'renew_days_before_expiry', 'challenge', 'common_name')
    missing = [
        name for name in required
        if params.get(name) is None or (
            isinstance(params.get(name), str) and not params[name].strip()
        )
    ]
    if missing:
        _fail(module, f"Initial SCEP enrollment requires non-empty values for: {', '.join(missing)}")
        return False
    return True


def _build_enrollment_data(scep_api, params):
    subject = cert.ServerSSLCert.CommonAttributes(
        **{attribute: params.get(option) or '' for option, attribute in _SUBJECT_OPTIONS.items()}
    )
    key_info = cert.ServerSSLCert.KeyInfo(
        type=cert.ServerSSLCert.KeyType.KEY_TYPE_RSA,
        rsaKeyLength=params.get('rsa_key_length') or 2048,
    )
    cert_info = cert.ServerSSLCert.ReqInfo(
        subject=subject,
        names=params.get('names') or [],
        keyInfo=key_info,
    )
    return scep_api.EnrollmentData(challenge=params['challenge'], certInfo=cert_info)


def _check_initial_identity(module, scep_mgr, params):
    if not any(params.get(option) is not None for option in _INITIAL_OPTIONS):
        return True
    try:
        configured = scep_mgr.getInitialEnrollmentData().certInfo
    except Exception as e:
        _fail(module, f'Failed to read the initial SCEP enrollment identity: {e}')
        return False

    for option, attribute in _SUBJECT_OPTIONS.items():
        desired = params.get(option)
        if desired is not None and getattr(configured.subject, attribute) != desired:
            _fail(module, _IDENTITY_CHANGE_ERROR)
            return False

    desired_names = params.get('names')
    if desired_names is not None and set(configured.names) != set(desired_names):
        _fail(module, _IDENTITY_CHANGE_ERROR)
        return False

    desired_key_length = params.get('rsa_key_length')
    if desired_key_length is not None and configured.keyInfo.rsaKeyLength != desired_key_length:
        _fail(module, _IDENTITY_CHANGE_ERROR)
        return False
    return True


def run_module(module):
    p = module.params
    scep_api = getattr(cert, 'Scep', None)
    if scep_api is None:
        _fail(
            module,
            'SCEP requires Raritan SDK 4.4.1.53217 or later and an SDK build compatible with the PDU firmware.',
        )
        return

    try:
        agent = get_agent(
            host=p['host'],
            username=p['username'],
            password=p['password'],
            validate_certs=p.get('validate_certs', True),
        )
    except Exception as e:
        _fail(module, str(e))
        return

    scep_mgr = scep_api(SCEP_TARGET, agent)
    try:
        status = scep_mgr.getStatus()
    except Exception as e:
        _fail(
            module,
            'Failed to get SCEP status. Native SCEP requires compatible PX3/PX4 firmware '
            f'(Xerus 4.4.0 or later): {e}',
        )
        return

    if p.get('state', 'present') == 'absent':
        changed = bool(status.enabled)
        if changed and not module.check_mode:
            try:
                scep_mgr.discardScep()
            except Exception as e:
                _fail(module, f'Failed to discard SCEP configuration: {e}')
                return
        module.exit_json(changed=changed)
        return

    if not status.enabled:
        if not _validate_initial_options(module, p):
            return
        settings = _build_settings(scep_api, p)
        enrollment_data = _build_enrollment_data(scep_api, p)
        if not module.check_mode:
            try:
                rc = scep_mgr.enableScep(enrollment_data, settings)
            except Exception:
                _fail(
                    module,
                    'Failed to enable SCEP; error details are suppressed because the request '
                    'contains the initial challenge secret.',
                )
                return
            if rc != scep_api.NO_ERROR:
                _fail(module, f'enableScep failed with error code: {rc}')
                return
        module.exit_json(changed=True)
        return

    if not _check_initial_identity(module, scep_mgr, p):
        return

    try:
        current = scep_mgr.getSettings()
    except Exception as e:
        _fail(module, f'Failed to get SCEP settings: {e}')
        return

    settings = _build_settings(scep_api, p, current=current)
    changed = any(
        getattr(current, attribute) != getattr(settings, attribute)
        for attribute in _SETTING_OPTIONS.values()
    )
    if changed and not module.check_mode:
        try:
            rc = scep_mgr.setSettings(settings)
        except Exception as e:
            _fail(module, f'Failed to set SCEP settings: {e}')
            return
        if rc != scep_api.NO_ERROR:
            _fail(module, f'setSettings failed with error code: {rc}')
            return

    module.exit_json(changed=changed)


def main():
    module = AnsibleModule(
        argument_spec=dict(
            host=dict(type='str', required=True),
            username=dict(type='str', required=True),
            password=dict(type='str', required=True, no_log=True),
            validate_certs=dict(type='bool', default=True),
            state=dict(type='str', choices=['present', 'absent'], default='present'),
            url=dict(type='str'),
            ca_cert_fingerprint=dict(type='str'),
            renew_days_before_expiry=dict(type='int', min=1),
            pending_wait_time_seconds=dict(type='int', min=0),
            pending_retries=dict(type='int', min=0),
            skip_verification_of_issued_cert_chain=dict(type='bool'),
            challenge=dict(type='str', no_log=True),
            common_name=dict(type='str'),
            country=dict(type='str'),
            state_or_province=dict(type='str'),
            locality=dict(type='str'),
            organization=dict(type='str'),
            organizational_unit=dict(type='str'),
            names=dict(type='list', elements='str'),
            rsa_key_length=dict(type='int', choices=[2048, 3072]),
        ),
        supports_check_mode=True,
    )
    run_module(module)


if __name__ == '__main__':
    main()
