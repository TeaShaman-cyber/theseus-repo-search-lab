"""Read counters only from the isolated hosted PostgreSQL service container."""
import os
import re
import subprocess
import time


def parse_netdev(text):
    interfaces = {}
    for line in text.splitlines():
        if ':' not in line:
            continue
        name, fields = line.split(':', 1)
        values = [int(x) for x in fields.split()]
        if len(values) != 16 or min(values) < 0 or name.strip() in interfaces:
            raise ValueError('invalid network counters')
        interfaces[name.strip()] = (values[0], values[8])
    if set(interfaces) != {'lo','eth0'}:
        raise ValueError('unexpected fixture interfaces')
    return {'loopback_tx_bytes':interfaces['lo'][1], 'external_rx_bytes':interfaces['eth0'][0], 'external_tx_bytes':interfaces['eth0'][1]}


def delta(before, after):
    if set(before) != set(after) or any(after[k] < v for k,v in before.items()):
        raise ValueError('network counters changed identity or reset')
    return {k:after[k]-v for k,v in before.items()}


def snapshot():
    if (os.getenv('GITHUB_ACTIONS'), os.getenv('RUNNER_ENVIRONMENT')) != ('true','github-hosted'):
        raise ValueError('hosted fixture required')
    container = os.environ['FIXTURE_POSTGRES_CONTAINER']
    if not re.fullmatch(r'[0-9a-f]{64}', container):
        raise ValueError('invalid fixture container ID')
    return parse_netdev(subprocess.check_output(['docker','exec',container,'cat','/proc/net/dev'], text=True, timeout=10))


def measure(operation):
    before = snapshot()
    start = time.monotonic()
    result = operation()
    elapsed = time.monotonic()-start
    return result, {**delta(before,snapshot()), 'elapsed_seconds':round(elapsed,6)}
