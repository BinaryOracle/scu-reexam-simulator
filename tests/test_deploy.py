"""Release checks for single-host updates; never use the host service manager."""
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from deploy.linux import deploy


def installation(tmp_path, monkeypatch):
    base = tmp_path / 'scu'
    current, data = base / 'current', base / 'data'
    data.mkdir(parents=True)
    (current / 'data').mkdir(parents=True)
    (current / 'data/app.db').write_bytes(b'legacy')
    config, unit = tmp_path / 'config.toml', tmp_path / 'scu.service'
    config.write_text(deploy.settings(Path('config.example.toml'), data))
    unit.touch()
    with sqlite3.connect(data / 'app.db') as db:
        db.execute('CREATE TABLE sample(name TEXT)')
        db.execute("INSERT INTO sample VALUES ('original')")
    (data / 'password-view.key').write_text('key fixture')
    for name, path in [('BASE', base), ('CURRENT', current), ('DATA', data), ('CONF', config), ('UNIT', unit)]:
        monkeypatch.setattr(deploy, name, path)
    monkeypatch.setattr(deploy, 'revision', lambda: 'a' * 40)
    monkeypatch.setattr(deploy, 'export_release', lambda *args: None)
    monkeypatch.setattr(deploy, 'healthy', lambda: None)
    commands = []
    monkeypatch.setattr(deploy, 'run', lambda *args, **kwargs: commands.append(args))
    monkeypatch.setattr(deploy.subprocess, 'run', lambda *a, **kw: SimpleNamespace(returncode=0))
    return commands


def test_legacy_update_keeps_old_directory_and_snapshots_committed_wal(tmp_path, monkeypatch):
    commands = installation(tmp_path, monkeypatch)
    db = sqlite3.connect(deploy.DATA / 'app.db')
    try:
        db.execute('PRAGMA journal_mode=WAL')
        db.execute("INSERT INTO sample VALUES ('new')")
        db.commit()
        deploy.deploy(SimpleNamespace(bootstrap=False, judge=False))
    finally:
        db.close()
    assert deploy.CURRENT.is_symlink()
    assert (deploy.CURRENT / 'data').resolve() == deploy.DATA
    backup, = (deploy.BASE / 'backups').iterdir()
    previous = Path((backup / 'previous').read_text().strip())
    assert (previous / 'data/app.db').read_bytes() == b'legacy'
    assert (backup / 'password-view.key').read_text() == 'key fixture'
    with sqlite3.connect(backup / 'app.db') as copy:
        assert copy.execute('SELECT name FROM sample ORDER BY rowid').fetchall() == [('original',), ('new',)]
    assert ('systemctl', 'enable', '--now', 'scu.service') in commands


def test_missing_key_prevents_cutover(tmp_path, monkeypatch):
    commands = installation(tmp_path, monkeypatch)
    (deploy.DATA / 'password-view.key').unlink()
    with pytest.raises(RuntimeError, match='密钥缺失'):
        deploy.deploy(SimpleNamespace(bootstrap=False, judge=False))
    assert not commands
    assert not deploy.CURRENT.is_symlink()


def test_failed_backup_restarts_original_service(tmp_path, monkeypatch):
    commands = installation(tmp_path, monkeypatch)

    def full_disk(*args):
        raise OSError('no space')

    monkeypatch.setattr(deploy, 'snapshot', full_disk)
    with pytest.raises(OSError, match='no space'):
        deploy.deploy(SimpleNamespace(bootstrap=False, judge=False))
    assert commands[-1] == ('systemctl', 'start', 'scu.service')
    assert not deploy.CURRENT.is_symlink()
    assert (deploy.CURRENT / 'data/app.db').read_bytes() == b'legacy'
