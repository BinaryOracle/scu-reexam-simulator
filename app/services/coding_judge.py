"""Bounded public-sample evaluation; submitted programs execute only in Docker."""
import json
import os
import selectors
import secrets
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from app.config import load_config

LANGUAGES = {'cpp11': ('main.cpp', 'g++', '-std=c++11'), 'cpp20': ('main.cpp', 'g++', '-std=c++20'),
             'c': ('main.c', 'gcc', '-std=c11'),
             'python3': ('main.py', None, None)}


class JudgeUnavailable(RuntimeError):
    """Docker or the configured compiler image is unavailable."""


def availability():
    """Check the local compiler image without pulling images or executing user code."""
    cfg = load_config()['judge']
    def result(reason, notice):
        ready = reason == 'ready'
        return {'available': ready, 'languages': list(LANGUAGES) if ready else [],
                'reason': reason, 'notice': notice}

    if not shutil.which('docker'):
        return result('docker_missing', '样例评测暂不可用：服务器尚未安装 Docker，或应用账号的 PATH 中没有 Docker。')
    try:
        daemon = subprocess.run(['docker', 'info', '--format', '{{.ServerVersion}}'],
                                capture_output=True, text=True, timeout=cfg['cleanup_timeout_seconds'])
        if daemon.returncode:
            return result('docker_unreachable', '样例评测暂不可用：应用账号无法连接 Docker，请管理员检查 Docker 服务与 socket 权限；调整用户组后需重启应用服务。')
        image = subprocess.run(['docker', 'image', 'inspect', '--format', '{{json .Config.Labels}}', cfg['image']],
                               capture_output=True, text=True, timeout=cfg['cleanup_timeout_seconds'])
        if image.returncode:
            return result('image_missing', '样例评测暂不可用：配置的评测镜像无法读取，请管理员使用相同的 SCU_CONFIG 运行 scripts/prepare_judge.sh。')
        labels = json.loads(image.stdout)
    except subprocess.TimeoutExpired:
        return result('probe_timeout', '样例评测检查超时，请管理员检查 Docker 响应、服务器负载与评测检查超时配置。')
    except OSError:
        return result('docker_unreachable', '样例评测暂不可用：无法启动 Docker 命令，请管理员检查应用运行账号与 Docker 安装。')
    except ValueError:
        return result('image_incompatible', '样例评测镜像信息无效，请管理员重新构建评测镜像。')
    supported = labels.get('scu.coding.languages') if isinstance(labels, dict) else None
    if not isinstance(supported, str) or not set(LANGUAGES).issubset(supported.split(',')):
        return result('image_incompatible', '样例评测镜像不支持所需语言，请管理员运行 scripts/prepare_judge.sh 重新构建镜像。')
    return result('ready', '公开样例评测，仅验证题面样例，不代表完整隐藏测试。')


def _run_container(cfg, mounts, command, stdin, timeout):
    """Limit output while draining pipes; force-remove our container on every exit path."""
    name = 'scu-coding-' + secrets.token_hex(16)
    args = ['docker', 'run', '--rm', '--name', name, '-i', '--network', 'none', '--read-only',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges', '--pids-limit', '32',
            '--memory', f"{cfg['memory_mb']}m", '--memory-swap', f"{cfg['memory_mb']}m",
            '--cpus', '1', '--user', '65534:65534', '--ulimit', 'nofile=64:64',
            '--ulimit', f"fsize={cfg['artifact_limit_bytes']}:{cfg['artifact_limit_bytes']}",
            '--tmpfs', f"/tmp:rw,nosuid,nodev,noexec,size={cfg['memory_mb']}m"]
    for source, destination, readonly in mounts:
        args += ['--mount', f"type=bind,src={source},dst={destination}" + (',readonly' if readonly else '')]
    args += [cfg['image'], *command]
    output = {1: bytearray(), 2: bytearray()}
    reason = ''
    process = None
    try:
        with tempfile.TemporaryFile() as input_file, selectors.DefaultSelector() as selector:
            input_file.write(stdin.encode('utf-8'))
            input_file.seek(0)
            process = subprocess.Popen(args, stdin=input_file, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            for number, pipe in ((1, process.stdout), (2, process.stderr)):
                os.set_blocking(pipe.fileno(), False)
                selector.register(pipe, selectors.EVENT_READ, number)
            deadline = time.monotonic() + timeout
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    reason = 'Time Limit Exceeded'
                    break
                for key, _ in selector.select(min(remaining, .1)):
                    chunk = os.read(key.fileobj.fileno(), 65536)
                    if not chunk:
                        selector.unregister(key.fileobj)
                        continue
                    buffer = output[key.data]
                    room = cfg['output_limit_bytes'] - len(buffer)
                    buffer.extend(chunk[:max(room, 0)])
                    if len(chunk) > room:
                        reason = 'Output Limit Exceeded'
                        break
                if reason:
                    break
            if not reason:
                try:
                    process.wait(timeout=max(.01, deadline-time.monotonic()))
                except subprocess.TimeoutExpired:
                    reason = 'Time Limit Exceeded'
    except OSError as error:
        raise JudgeUnavailable('无法启动或读取容器评测，请检查 Docker 服务后重试。') from error
    finally:
        # Killing the Docker client does not stop its container.
        try:
            cleanup = subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     timeout=cfg['cleanup_timeout_seconds'])
            if cleanup.returncode and b'No such container' not in cleanup.stderr:
                reason = 'System Error'
        except (OSError, subprocess.TimeoutExpired):
            reason = 'System Error'
        if process:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()
            process.stderr.close()
    return reason, process.returncode, *(bytes(output[key]).decode('utf-8', errors='replace') for key in (1, 2))


def evaluate(language, source, samples, *, structured=False):
    """Compile C/C++ once, then run each sample in a fresh isolated container."""
    cfg = load_config()['judge']
    if language not in LANGUAGES:
        raise ValueError('样例评测仅支持 C、C++11、C++20 和 Python3')
    if not samples:
        raise ValueError('该题尚未配置公开样例')
    ready = availability()
    if not ready['available']:
        raise JudgeUnavailable(ready['notice'])
    total, passed = len(samples), 0
    filename, compiler, standard = LANGUAGES[language]
    verdicts = []
    test_results = []
    with tempfile.TemporaryDirectory(prefix='scu-coding-') as tmp:
        root = Path(tmp)
        root.chmod(0o755)
        source_file = root / filename
        source_file.write_text(source, encoding='utf-8')
        source_file.chmod(0o644)
        artifacts = root / 'artifacts'
        artifacts.mkdir(mode=0o777)
        artifacts.chmod(0o777)
        if compiler:
            compile_cfg = {**cfg, 'memory_mb': cfg['compile_memory_mb']}
            reason, code, stdout, stderr = _run_container(compile_cfg,
                [(source_file, f'/app/{filename}', True), (artifacts, '/work', False)],
                [compiler, standard, '-O2', '-pipe', f'/app/{filename}', '-o', '/work/main'], '', cfg['compile_timeout_seconds'])
            if reason or code:
                status = 'System Error' if reason == 'System Error' or code == 125 else 'Compile Error'
                return {'status': status, 'detail': f'编译未完成，未运行测试用例（共 {total} 个）。\n{reason or stderr or stdout}',
                        'passed_cases': 0, 'total_cases': total, 'cases': []}
        overall = 'Accepted'
        for index, sample in enumerate(samples):
            command = ['/work/main'] if compiler else ['python3', '-I', '-B', '/app/main.py']
            reason, code, stdout, stderr = _run_container(cfg,
                [(artifacts, '/work', True), (source_file, f'/app/{filename}', True)],
                command, sample['input'], cfg['timeout_seconds'])
            status = reason or ('System Error' if code == 125 else 'Runtime Error' if code else
                               'Accepted' if _matches(stdout, sample['output'], structured) else 'Wrong Answer')
            if status == 'Accepted':
                passed += 1
            elif overall == 'Accepted':
                overall = status
            verdicts.append(f'样例 #{index+1}：{status}' + (f'\n{stderr[:2000]}' if stderr else ''))
            test_results.append({'input': sample['input'], 'expected_output': sample['output'],
                                 'actual_output': _actual(stdout, structured)[:cfg['output_limit_bytes']], 'status': status})
            if status == 'System Error':
                break
        return {'status': overall, 'detail': f'通过公开样例数：{passed} / {total}\n' + '\n'.join(verdicts),
                'passed_cases': passed, 'total_cases': total, 'cases': test_results}


def _actual(stdout, structured):
    return stdout.rsplit('\n__SCU_RESULT__', 1)[-1].strip() if structured else stdout


def _matches(stdout, expected, structured):
    if not structured:
        return stdout.split() == expected.split()
    if '\n__SCU_RESULT__' not in stdout:
        return False
    try:
        actual, wanted = json.loads(_actual(stdout, True)), json.loads(expected)
    except (ValueError, RecursionError):
        return False
    return _json_equal(actual, wanted)


def _json_equal(actual, expected):
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    if isinstance(actual, (int, float)) and isinstance(expected, (int, float)):
        import math
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-6)
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(_json_equal(a, b) for a, b in zip(actual, expected))
    return type(actual) is type(expected) and actual == expected
