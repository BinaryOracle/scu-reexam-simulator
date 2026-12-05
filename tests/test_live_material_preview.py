import io
import subprocess
from pathlib import Path

import fitz
from PIL import Image
from test_system import client, login
from test_live import create_course


def upload_material(client, name, data):
    admin, host, cid = create_course(client)
    lesson = client.post(f'/api/live/courses/{cid}/lessons', headers=admin,
                         json={'title': '资料预览', 'starts_at': 1}).json()
    result = client.post(f"/api/live/lessons/{lesson['id']}/materials", headers=host,
                         files={'file': (name, data, 'application/octet-stream')})
    assert result.status_code == 200, result.text
    return result.json()['id'], admin, host, login(client, 'bob')


def test_live_pdf_preview_is_authorized_and_supports_page_zoom(client):
    with fitz.open() as pdf:
        pdf.new_page(width=200, height=300).insert_text((20, 40), 'Private notes')
        pdf.new_page()
        data = pdf.tobytes()
    mid, admin, host, outsider = upload_material(client, 'notes.pdf', data)
    path = f'/api/live/materials/{mid}/preview'
    result = client.get(path, headers=host)
    assert result.status_code == 200
    assert result.content == data
    assert result.headers['content-disposition'].startswith('inline;')
    for endpoint in (path, path + '/pages/1'):
        assert client.get(endpoint).status_code == 401
        assert client.get(endpoint, headers=outsider).status_code == 404
    result = client.get(path + '/pages/1?scale=3', headers=host)
    assert result.status_code == 200
    assert result.headers['x-page-count'] == '2'
    assert Image.open(io.BytesIO(result.content)).size == (600, 900)
    assert client.get(path + '/pages/3', headers=admin).status_code == 404
    for scale in ('0', '5', 'nan'):
        assert client.get(path + '/pages/1?scale=' + scale, headers=host).status_code == 422
    assert client.delete(f'/api/live/materials/{mid}', headers=admin).status_code == 200
    assert client.get(path, headers=host).status_code == 404


def test_live_office_preview_reuses_converter_and_cleans_cache(client, monkeypatch):
    from app.services import document_preview as previews
    mid, admin, host, _ = upload_material(client, 'slides.pptx', b'office-presentation')
    calls = []
    monkeypatch.setattr(previews.shutil, 'which', lambda _: '/usr/bin/soffice')
    def convert(command, **kwargs):
        calls.append(command)
        source = Path(command[-1])
        assert source.suffix == '.pptx'
        assert source.read_bytes() == b'office-presentation'
        output = Path(command[command.index('--outdir') + 1]) / f'{source.stem}.pdf'
        with fitz.open() as pdf:
            pdf.new_page()
            pdf.save(output)
        return subprocess.CompletedProcess(command, 0, b'', b'')
    monkeypatch.setattr(previews.subprocess, 'run', convert)
    url = f'/api/live/materials/{mid}/preview/pages/1'
    assert client.get(url, headers=host).status_code == 200
    assert client.get(url, headers=host).status_code == 200
    text = client.get(url + '?text=true', headers=host)
    assert text.status_code == 200
    assert text.json()['spans'] == []
    assert len(calls) == 1
    from app.config import load_config
    cache = Path(load_config()['course_media']['directory']) / 'preview-cache'
    cached = list(cache.glob(f'live-{mid}-*.pdf'))
    assert len(cached) == 1
    assert client.delete(f'/api/live/materials/{mid}', headers=admin).status_code == 200
    assert not cached[0].exists()


def test_live_markdown_is_safe_and_archives_offer_download(client):
    mid, _, host, _ = upload_material(client, 'notes.md', b'# Notes\n<script>alert(1)</script>')
    result = client.get(f'/api/live/materials/{mid}/preview', headers=host)
    assert result.status_code == 200
    assert '<h1>Notes</h1>' in result.text
    assert '<script>' not in result.text
    assert 'sandbox' in result.headers['content-security-policy']
    mid, _, host, _ = upload_material(client, 'notes.zip', b'PK-archive')
    assert client.get(f'/api/live/materials/{mid}/preview', headers=host).status_code == 415
    assert client.get(f'/api/live/materials/{mid}/file', headers=host).content == b'PK-archive'


def test_live_preview_text_uses_same_authorization_as_page_images(client):
    with fitz.open() as pdf:
        pdf.new_page().insert_text((20, 40), 'Copy classroom notes')
        data = pdf.tobytes()
    mid, _, host, outsider = upload_material(client, 'copy.pdf', data)
    url = f'/api/live/materials/{mid}/preview/pages/1?text=true'
    result = client.get(url, headers=host)
    assert result.status_code == 200
    assert result.json()['spans'][0]['text'] == 'Copy classroom notes'
    assert client.get(url, headers=outsider).status_code == 404
    assert client.get(url).status_code == 401
