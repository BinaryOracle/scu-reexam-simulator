import io

import fitz
from PIL import Image
from test_system import client, login
from test_course_learning import create_ready_course


def upload_document(client, headers, name, content):
    course = create_ready_course(client, headers, name, access_mode='roster')
    lesson = course['sections'][0]['lessons'][0]
    response = client.post(f"/api/courses/lessons/{lesson['id']}/assets?kind=document", headers=headers,
                           files={'file': (name, content, 'application/octet-stream')})
    assert response.status_code == 201, response.text
    return response.json()['id']


def test_excel_preview_serves_the_workbook_without_pdf_conversion(client, monkeypatch):
    from app.services import document_preview as previews
    admin, learner = login(client, 'manager'), login(client, 'alice')
    def converter_forbidden(*args, **kwargs):
        raise AssertionError('Excel must not enter the Office/PDF converter')
    monkeypatch.setattr(previews.shutil, 'which', converter_forbidden)
    for suffix, mime in [('xlsx', 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
                         ('xls', 'application/vnd.ms-excel')]:
        data = b'original-private-workbook-' + suffix.encode()
        asset = upload_document(client, admin, f'workbook.{suffix}', data)
        result = client.get(f'/api/courses/assets/{asset}/preview', headers=admin)
        assert result.status_code == 200, result.text
        assert result.content == data
        assert result.headers['content-type'].startswith(mime)
        assert client.get(f'/api/courses/assets/{asset}/preview', headers=learner).status_code == 404
        assert client.get(f'/api/courses/assets/{asset}/preview/pages/1', headers=admin).status_code == 415


def test_pdf_zoom_renders_more_pixels_without_changing_document_dimensions(client):
    admin = login(client, 'manager')
    with fitz.open() as document:
        document.new_page(width=200, height=300).insert_text((20, 40), 'Zoom preview')
        document.new_page(width=300, height=200)
        data = document.tobytes()
    asset = upload_document(client, admin, 'zoom.pdf', data)
    path = f'/api/courses/assets/{asset}/preview/pages/1'
    normal = client.get(f'{path}?scale=1', headers=admin)
    enlarged = client.get(f'{path}?scale=3', headers=admin)
    assert normal.status_code == enlarged.status_code == 200
    assert Image.open(io.BytesIO(normal.content)).size == (200, 300)
    assert Image.open(io.BytesIO(enlarged.content)).size == (600, 900)
    assert normal.headers['x-page-width'] == enlarged.headers['x-page-width'] == '200.0'
    assert enlarged.headers['x-page-count'] == '2'
    for scale in ('0', '-1', '5', 'nan', 'inf'):
        assert client.get(f'{path}?scale={scale}', headers=admin).status_code == 422
