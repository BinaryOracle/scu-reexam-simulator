from pathlib import Path
import os

import pytest

from app.config import load_config


def test_settings_are_independent_and_revalidated_on_file_replacement(tmp_path, monkeypatch):
    path = tmp_path / 'config.toml'
    text = Path('config.example.toml').read_text()
    path.write_text(text)
    monkeypatch.setenv('SCU_CONFIG', str(path))
    config = load_config()
    config['live']['presence_seconds'] = 16
    assert load_config()['live']['presence_seconds'] == 60
    modified = path.stat().st_mtime_ns
    replacement = tmp_path / 'next.toml'
    replacement.write_text(text.replace('presence_seconds = 60', 'presence_seconds = 45'))
    os.utime(replacement, ns=(modified, modified))
    replacement.replace(path)
    assert load_config()['live']['presence_seconds'] == 45
    path.write_text(text.replace('presence_seconds = 60', 'presence_seconds = 10'))
    with pytest.raises(ValueError, match='presence_seconds'):
        load_config()
