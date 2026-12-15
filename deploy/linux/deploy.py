"""Install the checked-out Git revision on a single Ubuntu host. See BUILD.md."""
import argparse
import contextlib
import fcntl
import getpass
import json
import os
from pathlib import Path
import platform
import pwd
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import tomllib
from urllib.error import URLError
from urllib.request import urlopen

SOURCE = Path(__file__).resolve().parents[2]
BASE = Path('/srv/scu')
CURRENT = BASE / 'current'
DATA = BASE / 'data'
CONF = Path('/etc/scu/config.toml')
UNIT = Path('/etc/systemd/system/scu.service')


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def revision():
    """Refuse to mix an uncommitted installer or application with another release."""
    cmd = ('git', '-c', f'safe.directory={SOURCE}', '-C', SOURCE)
    run(*cmd, 'diff', '--quiet', 'HEAD', '--')
    return subprocess.check_output([*cmd, 'rev-parse', '--verify', 'HEAD'], text=True).strip()


def export_release(directory, commit):
    with tempfile.TemporaryFile() as archive:
        run('git', '-c', f'safe.directory={SOURCE}', '-C', SOURCE, 'archive', commit, '--',
            'app', 'browser-extension', 'config', 'config.example.toml', 'deploy',
            'judge', 'requirements.txt', 'scripts', stdout=archive)
        archive.seek(0)
        with tarfile.open(fileobj=archive) as bundle:
            bundle.extractall(directory, filter='data')
    (directory / '.deployed-revision').write_text(commit + '\n')


def settings(template, data):
    """Keep all mutable files outside the replaceable application tree."""
    text = template.read_text().replace('"data/', f'"{data}/')
    for section in ('package_interests', 'rebate_requests'):
        recipient = tomllib.loads(text)[section]['notification_email']
        text = text.replace(f'notification_email = "{recipient}"', 'notification_email = "admin@example.invalid"')
    text = text.replace('auto_refresh = true', 'auto_refresh = false')
    parsed = tomllib.loads(text)
    if parsed['app']['database'] != str(data / 'app.db'):
        raise RuntimeError('检查 config.example.toml 中的数据库路径')
    return text


def verify_config(config, data, fresh):
    raw = tomllib.loads(config.read_text())
    db = Path(raw['app']['database'])
    key = Path(raw.get('security', {}).get('password_key_file', db.with_name('password-view.key')))
    if not db.is_absolute() or not key.is_absolute() or not db.resolve().is_relative_to(data.resolve()):
        raise RuntimeError('数据库必须在独立 data 目录内，数据库与密钥须使用绝对路径')
    if fresh:
        if db.exists() or key.exists():
            raise RuntimeError('发现已有数据库或密钥，请按 BUILD.md 恢复完整配置后升级')
    elif not db.is_file() or db.stat().st_size == 0 or not key.is_file():
        raise RuntimeError('现有数据库或配套密钥缺失，已终止升级')
    return db, key


def snapshot(db, key, config, directory):
    """Take a consistent SQLite backup, including records still in the WAL."""
    directory.mkdir(mode=0o700, parents=True)
    shutil.copyfile(config, directory / 'config.toml')
    shutil.copyfile(key, directory / 'password-view.key')
    with contextlib.closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as source, \
            contextlib.closing(sqlite3.connect(directory / 'app.db')) as target:
        source.backup(target)
        if target.execute('PRAGMA quick_check').fetchone() != ('ok',):
            raise RuntimeError('备份校验失败')
        return target.execute('PRAGMA user_version').fetchone()[0]


def initialize():
    """Called only in the release venv as the service account."""
    from app.db import connect, initialize as migrate
    from app.services.password_vault import encrypt_password
    from app.services.security import hash_password

    password = sys.stdin.read()
    migrate()
    if password:
        with connect() as db:
            if db.execute('SELECT COUNT(*) FROM users').fetchone()[0] != 1:
                raise RuntimeError('初始化只适用于全新数据库')
            updated = db.execute(
                "UPDATE users SET password=?,password_ciphertext=? WHERE username='root' AND is_admin=1",
                (hash_password(password), encrypt_password(password)))
            if updated.rowcount != 1:
                raise RuntimeError('首次管理员设置失败')


def check():
    """Run with a temporary database and private files. Never start an OS service."""
    with tempfile.TemporaryDirectory(prefix='scu-check-') as tmp:
        data = Path(tmp).resolve()
        config = data / 'config.toml'
        config.write_text(settings(SOURCE / 'config.example.toml', data))
        db, key = verify_config(config, data, True)
        env = {**os.environ, 'SCU_CONFIG': str(config)}
        run(sys.executable, '-c', 'from deploy.linux.deploy import initialize; initialize()',
            cwd=SOURCE, env=env, input=b'local-check-only')
        run(sys.executable, '-c', """
from fastapi.testclient import TestClient
from app.main import app
client = TestClient(app)
for path in ('/', '/admin', '/static/app.js', '/api/speech-settings'):
    client.get(path).raise_for_status()
client.post('/api/login', json={'username':'root', 'password':'local-check-only'}).raise_for_status()
""", cwd=SOURCE, env=env)
        verify_config(config, data, False)
        version = snapshot(db, key, config, data / 'snapshot')
        print(f'自检通过：临时数据库 v{version}、管理员登录、前后台、静态资源、API、SQLite 备份')


def provision(judge):
    packages = ['python3-venv', 'ca-certificates', 'ffmpeg', 'fontconfig', 'fonts-noto-cjk',
                'libreoffice-impress', 'libreoffice-writer', 'libreoffice-calc']
    if judge and not shutil.which('docker'):
        packages.append('docker.io')
    run('apt-get', 'update')
    run('apt-get', 'install', '-y', *packages)
    try:
        pwd.getpwnam('scu')
    except KeyError:
        run('useradd', '--system', '--user-group', '--no-create-home', '--home-dir', BASE,
            '--shell', '/usr/sbin/nologin', 'scu')
    if not BASE.exists():
        run('install', '-d', '-o', 'root', '-g', 'scu', '-m', '0750', BASE)
    run('install', '-d', '-o', 'root', '-g', 'scu', '-m', '0750', CONF.parent)
    run('install', '-d', '-o', 'scu', '-g', 'scu', '-m', '0750', DATA)
    if judge:
        run('systemctl', 'enable', '--now', 'docker')
        run('usermod', '-aG', 'docker', 'scu')


def healthy():
    for _ in range(60):
        try:
            with urlopen('http://127.0.0.1:8000/api/speech-settings', timeout=2) as response:
                if 'preset' in json.load(response):
                    run('systemctl', 'is-active', '--quiet', 'scu.service')
                    return
        except (URLError, OSError, ValueError):
            pass  # Uvicorn has not yet finished importing the application.
        time.sleep(1)
    raise RuntimeError('服务健康检查超时，请查看 journalctl -u scu.service -n 80')


def deploy(args):
    if SOURCE.is_relative_to(CURRENT.resolve()):
        raise RuntimeError('请从独立 Git 副本执行，不能在运行目录内更新')
    commit = revision()
    fresh = not CONF.exists()
    if fresh and (not args.bootstrap or CURRENT.exists() or UNIT.exists() or
                  (DATA.exists() and any(p.name != 'judge-tmp' for p in DATA.iterdir()))):
        raise RuntimeError('找不到私有配置；已有系统请恢复配置，空机器首次部署使用 --bootstrap')
    if args.bootstrap:
        provision(args.judge)
    if not DATA.is_dir():
        raise RuntimeError(f'数据盘未就绪：{DATA}')
    if CURRENT.is_symlink() and not CURRENT.exists():
        raise RuntimeError('current 指向的版本不存在')
    if not fresh:
        db, key = verify_config(CONF, DATA, False)
        if key.resolve().is_relative_to(CURRENT.resolve()):
            raise RuntimeError('请将密码密钥迁移至独立目录')
        legacy = CURRENT / 'data'
        if legacy.exists() and legacy.resolve() != DATA.resolve():
            raw = tomllib.loads(CONF.read_text())
            for section, field in [('app', 'upload_dir'), ('presentation', 'directory'),
                                   ('live', 'directory'), ('course_media', 'directory'),
                                   ('question_media', 'directory'), ('backups', 'directory')]:
                path = raw.get(section, {}).get(field)
                if path is None and section in {'course_media', 'question_media', 'backups'}:
                    continue  # Defaults inherit live.directory or the database directory.
                if not path or not Path(path).resolve().is_relative_to(DATA.resolve()) or not Path(path).is_absolute():
                    raise RuntimeError(f'{section}.{field} 未独立存储，请先迁移。')
            print('独立数据目录已核实，旧 current/data 随原版本保留。')

    stamp = time.strftime('%Y%m%d-%H%M%S') + '-' + commit[:10]
    release = BASE / 'releases' / stamp
    backup = BASE / 'backups' / stamp
    release.mkdir(parents=True)
    print(f'构建 {commit} → {release}', flush=True)
    export_release(release, commit)
    (release / 'data').symlink_to(DATA)
    venv = release / '.venv'
    python = venv / 'bin/python'
    run(sys.executable, '-m', 'venv', venv)
    run(python, '-m', 'pip', 'install', '--disable-pip-version-check', '-r', release / 'requirements.txt')
    run(python, '-m', 'pip', 'check')
    run('install', '-d', '-o', 'scu', '-g', 'scu', '-m', '0700', DATA / 'judge-tmp')

    active_config = CONF

    def as_scu(*cmd, **kwargs):
        run('runuser', '-u', 'scu', '--', 'env', f'SCU_CONFIG={active_config}',
            f'TMPDIR={DATA}/judge-tmp', 'PYTHONDONTWRITEBYTECODE=1', *cmd, cwd=release, **kwargs)

    as_scu(python, 'deploy/linux/deploy.py', '--check')
    password = ''
    if fresh:
        password = getpass.getpass('设置初始 root 管理员密码（至少 12 个字符）：')
        if len(password.strip()) < 12 or password != getpass.getpass('请再次输入：'):
            raise RuntimeError('初始密码长度不足或两次不一致')
        template = release / 'config.example.toml'
        with tempfile.TemporaryDirectory() as tmp:
            staging = Path(tmp) / 'config.toml'
            staging.write_text(settings(template, DATA))
            db, key = verify_config(staging, DATA, True)
            active_config = release / '.bootstrap.toml'
            run('install', '-o', 'root', '-g', 'scu', '-m', '0640', staging, active_config)
    as_scu(python, '-c', 'from app.config import load_config; load_config()')
    if args.judge:
        as_scu('sh', 'scripts/prepare_judge.sh')
        as_scu(python, '-m', 'scripts.check_judge', '--run')

    if fresh:
        run('install', '-o', 'root', '-g', 'scu', '-m', '0640', active_config, CONF)
        active_config = CONF
    if not UNIT.exists():
        run('install', '-m', '0644', release / 'deploy/linux/scu.service', UNIT)
    run('systemctl', 'daemon-reload')
    previous = CURRENT.resolve() if CURRENT.is_symlink() else None
    running = subprocess.run(['systemctl', 'is-active', '--quiet', 'scu.service']).returncode == 0
    if running or not fresh:
        run('systemctl', 'stop', 'scu.service')
    try:
        if not fresh:
            version = snapshot(db, key, CONF, backup)
            print(f'数据库 v{version} 已备份至 {backup}', flush=True)
        else:
            backup.mkdir(mode=0o700, parents=True)
        if CURRENT.is_dir() and not previous:
            previous = release.parent / ('previous-' + stamp)
        (backup / 'previous').write_text(str(previous or '') + '\n')
    except BaseException:
        if running:
            run('systemctl', 'start', 'scu.service')
        raise

    # No automatic database downgrade: a startup migration may have committed.
    try:
        as_scu(python, '-c', 'from deploy.linux.deploy import initialize; initialize()', input=password.encode())
        pending = BASE / ('.next-' + stamp)
        pending.symlink_to(release)
        if CURRENT.is_dir() and not CURRENT.is_symlink():
            CURRENT.rename(previous)
        pending.replace(CURRENT)
        run('systemctl', 'enable', '--now', 'scu.service')
        healthy()
    except BaseException:
        run('systemctl', 'stop', 'scu.service')
        print(f'切换失败，服务已停止。请按 BUILD.md 核对迁移和备份：{backup}', file=sys.stderr)
        raise
    print(f'部署成功：{commit}  http://127.0.0.1:8000/  上一版本：{previous or "首次安装"}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bootstrap', action='store_true', help='安装 Ubuntu 依赖并创建服务账号')
    parser.add_argument('--judge', action='store_true', help='准备 Docker 评测镜像并实际试跑四种语言')
    parser.add_argument('--check', action='store_true', help='只在临时目录做应用自检')
    args = parser.parse_args()
    if args.check:
        if args.bootstrap or args.judge:
            parser.error('--check 不能与部署选项一起使用')
        check()
        return
    if sys.platform != 'linux' or os.geteuid() != 0 or sys.version_info < (3, 12):
        parser.error('部署需要 Linux、sudo 和 Python 3.12；本地自检使用 --check')
    if args.bootstrap:
        distro = platform.freedesktop_os_release()
        if distro['ID'] != 'ubuntu' or distro['VERSION_ID'] not in {'24.04', '26.04'}:
            parser.error('自动安装依赖仅适用于 Ubuntu 24.04 / 26.04')
    os.umask(0o022)
    with open('/run/lock/scu-deploy.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        deploy(args)


if __name__ == '__main__':
    main()
