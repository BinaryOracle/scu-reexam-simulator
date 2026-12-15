"""Judge preparation uses the deployed configuration rather than a fixed image tag."""
import json
import os
from pathlib import Path
import subprocess
import sys


def test_preparation_uses_configured_image_and_absolute_build_context(tmp_path):
    root = Path(__file__).resolve().parents[1]
    config = tmp_path / 'judge.toml'
    config.write_text('[judge]\nimage="private-judge:2"\n')
    log = tmp_path / 'docker.jsonl'
    docker = tmp_path / 'docker'
    docker.write_text(f'''#!{sys.executable}
import json,sys
from pathlib import Path
marker=Path({str(tmp_path / 'built')!r})
with open({str(log)!r},'a') as log: log.write(json.dumps(sys.argv[1:])+'\\n')
if sys.argv[1]=='build': marker.touch()
if sys.argv[1:3]==['image','inspect']:
    if not marker.exists(): sys.exit(1)
    print('cpp11,cpp20,c,python3')
''')
    docker.chmod(0o755)
    result = subprocess.run(['sh', str(root / 'scripts/prepare_judge.sh')], cwd=tmp_path,
                            env={**os.environ, 'SCU_CONFIG': str(config), 'SCU_PYTHON': sys.executable, 'PATH': str(tmp_path)+os.pathsep+os.environ['PATH']},
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    build = next(call for call in calls if call[0] == 'build')
    assert build == ['build', '-t', 'private-judge:2', str(root / 'judge')]
    assert all(call[-1] == 'private-judge:2' for call in calls if call[:2] == ['image','inspect'])
