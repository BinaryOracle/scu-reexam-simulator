from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]


def test_home_entry_loads_current_coding_module_version():
    html = (ROOT / 'app/static/index.html').read_text()
    app_source = (ROOT / 'app/static/app.js').read_text()
    app_asset = re.search(r'<script type="module" src="(/static/app\.js\?v=[^"]+)"', html)
    coding_asset = re.search(r'from "(\./coding\.js\?v=[^"]+)"', app_source)
    assert app_asset and '20261208-paged-question-list-v1' in app_asset.group(1)
    assert coding_asset and '20261208-paged-question-list-v1' in coding_asset.group(1)
