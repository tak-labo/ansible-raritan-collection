DOCUMENTATION = r"""
---
module: role
short_description: Manage Raritan PDU user roles
description:
  - Creates, updates, and deletes custom roles on a Raritan PDU.
  - Privileges are compared as a set of (name, arguments), so their order does not matter.
  - System roles that the PDU marks as locked (for example C(Admin)) cannot be changed or deleted.
  - Assign roles to users with the C(roles) option of M(taklabo.raritan_xerus.user_account).
version_added: "1.2.0"
author:
  - Takahiro Nagafuchi (@tak)
options:
  host:
    description: PDU hostname or IP address.
    required: true
    type: str
  username:
    description: Authentication username (PDU admin).
    required: true
    type: str
  password:
    description: Authentication password (PDU admin).
    required: true
    type: str
    no_log: true
  validate_certs:
    description: Validate TLS certificate.
    type: bool
    default: true
  name:
    description: Role name.
    required: true
    type: str
  state:
    description: Desired state of the role.
    type: str
    choices: [present, absent]
    default: present
  description:
    description: Role description. When omitted, the current description is kept.
    type: str
  privileges:
    description: >
      Privileges of the role, written like the PDU CLI: C(viewEverything), or
      C(name:argument) for privileges that take arguments, such as C(switchOutlet:all) or
      C(switchOutlet:3). Entries with the same name are merged into one privilege with all
      their arguments. Names are checked against the PDU's privilege list. Required when
      the role is created; when omitted for an existing role, its privileges are kept.
    type: list
    elements: str
"""

EXAMPLES = r"""
- name: Read-only role for monitoring
  taklabo.raritan_xerus.role:
    host: 192.168.1.100
    username: admin
    password: secret
    validate_certs: false
    name: monitor
    privileges: [viewEverything]

- name: Operator for outlets 1 and 2 only
  taklabo.raritan_xerus.role:
    host: 192.168.1.100
    username: admin
    password: secret
    validate_certs: false
    name: outlet12
    description: Switch outlets 1-2
    privileges: [viewEverything, switchOutlet:1, switchOutlet:2]

- name: Delete a role
  taklabo.raritan_xerus.role:
    host: 192.168.1.100
    username: admin
    password: secret
    validate_certs: false
    name: outlet12
    state: absent
"""

RETURN = r"""
diff:
  description: Role before and after the change, shown with C(--diff). Privileges are sorted; arguments are written as C(name:arg).
  returned: always
  type: dict
"""

import sys
import os

try:
    from ansible.module_utils.basic import AnsibleModule
    from ansible_collections.taklabo.raritan_xerus.plugins.module_utils.raritan_client import get_agent, RaritanClientError
except ImportError:
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../module_utils'))
    from raritan_client import get_agent, RaritanClientError

from raritan.rpc import usermgmt

ROLE_MANAGER_TARGET = '/auth/role'
ROLE_TARGET_TEMPLATE = '/auth/role/{}'


def _parse_privileges(items):
    """['switchOutlet:1', 'switchOutlet:2', 'viewLog'] -> {'switchOutlet': ['1', '2'], 'viewLog': []}"""
    merged = {}
    for item in items:
        name, _, arg = item.partition(':')
        args = merged.setdefault(name.strip(), [])
        if arg.strip():
            args.append(arg.strip())
    return {name: sorted(set(args)) for name, args in merged.items()}


def _current_privileges(info):
    return {p.name: sorted(set(p.args or [])) for p in info.privileges}


def _snapshot(description, privileges):
    """Diff representation: role details with sorted privileges ('name' or 'name:arg')."""
    items = []
    for priv, args in sorted(privileges.items()):
        items.extend(['{}:{}'.format(priv, a) for a in args] if args else [priv])
    return {'description': description, 'privileges': sorted(items)}


def _diff(name, before, after):
    return {'before': dict(before or {}, name=name) if before is not None else {},
            'after': dict(after or {}, name=name) if after is not None else {}}


def _build_privileges(desired):
    return [usermgmt.Role.Privilege(name=name, args=args) for name, args in sorted(desired.items())]


def run_module(module):
    p = module.params
    name = p['name']
    state = p.get('state', 'present')

    try:
        agent = get_agent(
            host=p['host'],
            username=p['username'],
            password=p['password'],
            validate_certs=p.get('validate_certs', True),
        )
        mgr = usermgmt.RoleManager(ROLE_MANAGER_TARGET, agent)
        existing = next((r for r in mgr.getAllRoles() if r.name == name), None)
    except Exception as e:
        module.fail_json(msg='Failed to read roles: {}'.format(e))
        return

    if state == 'absent':
        if existing is None:
            module.exit_json(changed=False)
            return
        if existing.info.locked:
            module.fail_json(msg='Role {!r} is locked by the PDU and cannot be deleted.'.format(name))
            return
        if not module.check_mode:
            rc = mgr.deleteRole(name)
            if rc != 0:
                module.fail_json(msg='Failed to delete role {!r}: error code {}'.format(name, rc))
                return
        module.exit_json(changed=True, diff=_diff(
            name, _snapshot(existing.info.description, _current_privileges(existing.info)), None))
        return

    desired = None
    if p.get('privileges') is not None:
        desired = _parse_privileges(p['privileges'])
        try:
            known = {d.name for d in mgr.getAllPrivileges()}
        except Exception as e:
            module.fail_json(msg='Failed to read privileges: {}'.format(e))
            return
        unknown = sorted(n for n in desired if n not in known)
        if unknown:
            module.fail_json(msg='Unknown privilege(s) {}; available: {}'.format(
                ', '.join(unknown), ', '.join(sorted(known))))
            return

    if existing is None:
        if desired is None:
            module.fail_json(msg='privileges is required when creating role {!r}.'.format(name))
            return
        if not module.check_mode:
            info = usermgmt.Role.Info(description=p.get('description') or '', locked=False,
                                      privileges=_build_privileges(desired))
            rc = mgr.createRoleFull(name, info)
            if rc != 0:
                module.fail_json(msg='Failed to create role {!r}: error code {}'.format(name, rc))
                return
        module.exit_json(changed=True, diff=_diff(
            name, None, _snapshot(p.get('description') or '', desired)))
        return

    info = existing.info
    before = _snapshot(info.description, _current_privileges(info))
    new_description = p.get('description')
    description_changed = new_description is not None and info.description != new_description
    privileges_changed = desired is not None and _current_privileges(info) != desired
    changed = description_changed or privileges_changed

    if changed and info.locked:
        module.fail_json(msg='Role {!r} is locked by the PDU and cannot be changed.'.format(name))
        return
    if description_changed:
        info.description = new_description
    if privileges_changed:
        info.privileges = _build_privileges(desired)

    if changed and not module.check_mode:
        try:
            rc = usermgmt.Role(ROLE_TARGET_TEMPLATE.format(name), agent).updateFull(info)
        except Exception as e:
            module.fail_json(msg='Failed to update role {!r}: {}'.format(name, e))
            return
        if rc != 0:
            module.fail_json(msg='Failed to update role {!r}: error code {}'.format(name, rc))
            return

    after = _snapshot(info.description, desired if privileges_changed else _current_privileges(info))
    module.exit_json(changed=changed, diff=_diff(name, before, after))


def main():
    module = AnsibleModule(
        argument_spec=dict(
            host=dict(type='str', required=True),
            username=dict(type='str', required=True),
            password=dict(type='str', required=True, no_log=True),
            validate_certs=dict(type='bool', default=True),
            name=dict(type='str', required=True),
            state=dict(type='str', default='present', choices=['present', 'absent']),
            description=dict(type='str'),
            privileges=dict(type='list', elements='str'),
        ),
        supports_check_mode=True,
    )
    run_module(module)


if __name__ == '__main__':
    main()
