#!/usr/bin/env python3
"""Run unmodified pinned updater with bounded, non-secret diagnostics."""
import importlib.util
import os
import pathlib
import re
import subprocess
import sys

assert os.geteuid() == 0 and os.getenv('RUNNER_ENVIRONMENT') == 'github-hosted'
source = pathlib.Path(sys.argv.pop(1)).resolve()
spec = importlib.util.spec_from_file_location('tp_gate_update', source)
update = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = update
spec.loader.exec_module(update)
original = update.run_command
# Never echo raw stderr, env, args, service logs, credentials or URLs.
patterns = {
    'permission-denied': r'permission denied|operation not permitted|access denied',
    'socket-not-created': r'did not create its socket|cannot connect to the docker daemon',
    'unhealthy': r'unhealthy|health check failed|healthcheck failed',
    'container-exited': r'container .* exited|dependency failed to start',
    'bind-mount': r'invalid mount|error mounting|mount source path does not exist',
    'not-found': r'no such file|not found',
    'catalog-verification': r'catalog.*(signature|invalid|expired|verif)|trust root',
    'exec-error': r'exec format error|executable file not found',
    'port-in-use': r'address already in use|port is already allocated',
    'docker-api': r'client version.*too old|minimum supported api version|unsupported api version',
}
def classification(raw):
    if isinstance(raw, bytes): raw=raw.decode(errors='replace')
    return sorted(k for k,v in patterns.items() if re.search(v, raw, re.I))
def stage(args):
    if args[0]=='docker':
        if len(args)>2 and args[1]=='compose':
            return 'docker-compose-'+args[2] if args[2] in ('up','exec','config','ps') else 'docker-compose-other'
        return 'docker-'+args[1] if args[1] in ('info','image','load','pull','tag','inspect') else 'docker-other'
    if len(args)>1 and args[0] == sys.executable:
        basename = pathlib.Path(args[1]).name
        if basename == 'agent_host.py': return 'plugin-agent-' + ('up' if 'up' in args[2:] else 'other')
        if basename == 'prepare.py':
            return 'native-prepare-' + ('verify' if '--verify' in args else 'bootstrap' if '--bootstrap' in args else 'config')
    return 'installer-other'
def observe(args, root, *, data=None, extra_env=None):
    try:
        return original(args, root, data=data, extra_env=extra_env)
    except update.UpdateError:
        print('DIAGNOSTIC updater failure stage='+stage(args), file=sys.stderr, flush=True)
        raise
# Interpose subprocess.run solely to observe failures (no changed output/exit codes).
real_run = subprocess.run
def observe_child(args, *rest, **kwargs):
    result = real_run(args, *rest, **kwargs)
    if getattr(result,'returncode',0) and isinstance(args,list):
        tags = classification(getattr(result,'stderr',None) or b'') + classification(getattr(result,'stdout',None) or b'')
        print('DIAGNOSTIC child stage='+stage(args)+' exit='+str(result.returncode)+' categories='+(','.join(sorted(set(tags))) or 'unclassified'), file=sys.stderr,flush=True)
    return result
subprocess.run = observe_child
update.run_command = observe
sys.exit(update.main())
