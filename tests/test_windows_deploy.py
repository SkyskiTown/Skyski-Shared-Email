"""Native launcher integration tests; on POSIX these do not execute CMD or msvcrt."""
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
import urllib.error

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def project(tmp_path):
    target = tmp_path / 'project with spaces'
    shutil.copytree(ROOT, target, ignore=shutil.ignore_patterns('.venv', 'data', '.env', '__pycache__', '.pytest_cache', '.git', 'packages', 'full-regression'))
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    (target / '.env').write_text((target / '.env.example').read_text(encoding='utf-8').replace('localhost:8080', f'localhost:{port}'),encoding='utf-8')
    return target, port


def command(root, action, **kwargs):
    kwargs.setdefault('env',{**__import__('os').environ,'PYTHONIOENCODING':'utf-8'})
    args = [sys.executable, 'windows_deploy.py', action, '--no-browser']
    if action == 'setup' and 'input' in kwargs: args.append('--password-stdin')
    return subprocess.run(args, cwd=root,
                          capture_output=True, text=True, encoding='utf-8', timeout=30, **kwargs)


def test_native_lifecycle(project):
    root, port = project
    config = (root / '.env').read_bytes()
    result = command(root, 'setup', input='\npassword-test-123\npassword-test-123\n')
    assert result.returncode == 0, result.stderr
    result = command(root, 'setup', input='')
    assert result.returncode == 0 and 'retained' in result.stdout
    assert (root / '.env').read_bytes() == config
    key = (root / 'data' / 'token.key').read_bytes()
    state = root / 'data' / 'server-state.json'
    log = root / 'test.log'
    with log.open('w') as output:
        server = subprocess.Popen([sys.executable, 'windows_deploy.py', 'start', '--no-browser'], cwd=root, stdout=output, stderr=output, env={**__import__('os').environ,'PYTHONIOENCODING':'utf-8'})
        try:
            for _ in range(100):
                if server.poll() is not None: pytest.fail(log.read_text(encoding='utf-8'))
                if state.exists() and json.loads(state.read_text(encoding='utf-8')).get('status') == 'ready': break
                time.sleep(.1)
            else: pytest.fail(log.read_text(encoding='utf-8'))
            assert command(root, 'status').stdout.startswith('Active: ready')
            duplicate = command(root, 'start')
            assert duplicate.returncode != 0 and 'Another instance' in duplicate.stderr
            base = f'http://localhost:{port}'
            with urllib.request.urlopen(base, timeout=5) as r: assert r.status == 200
            request = urllib.request.Request(base+'/api/login', data=b'{"name":"admin","password":"password-test-123"}', headers={'Content-Type':'application/json','X-Inbox-Request':'1','Origin':base})
            with urllib.request.urlopen(request, timeout=5) as r:
                assert r.status == 200 and 'sid=' in r.headers['Set-Cookie']
            assert command(root, 'stop').returncode == 0
            assert server.wait(timeout=10) == 0
            assert 'not running' in command(root, 'status').stdout
            assert not state.exists()
            assert (root/'data'/'token.key').read_bytes() == key
        finally:
            if server.poll() is None:
                server.terminate(); server.wait(timeout=10)


def test_invalid_public_url(project):
    root, _ = project
    (root / '.env').write_text('PUBLIC_URL=http://192.168.1.2:8080\n')
    result = command(root, 'setup')
    assert result.returncode != 0 and 'HTTPS reverse proxy' in result.stderr


def test_redirected_password_requires_explicit_opt_in(project):
    root, _ = project
    result = subprocess.run([sys.executable, 'windows_deploy.py', 'setup', '--no-browser'], cwd=root,
                            input='\npassword-test-123\npassword-test-123\n', capture_output=True, text=True, timeout=15)
    assert result.returncode != 0 and '--password-stdin' in result.stderr
    result = command(root, 'setup', input='\npassword-test-123\nwrong-password-123\n')
    assert result.returncode != 0 and 'Passwords differ' in result.stderr
    result = command(root, 'setup', input='\npassword-test-123\n')
    assert result.returncode != 0 and 'Missing password' in result.stderr
    result = command(root, 'setup', input='\npassword-test-123\npassword-test-123\n')
    assert result.returncode == 0, result.stderr
    assert 'password-test-123' not in result.stdout + result.stderr
