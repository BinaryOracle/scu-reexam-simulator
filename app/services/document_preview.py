"""Shared private PDF, Office, image, text and workbook document previews."""
import hashlib
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import fitz
from fastapi import HTTPException
from fastapi.responses import FileResponse, Response, JSONResponse
from app.config import load_config


def office_preview_cache(cache_id, source):
    """Return the private cached PDF path keyed by the current source version."""
    stat = source.stat()
    key = hashlib.sha256(
        f'{cache_id}:{source.name}:{stat.st_size}:{stat.st_mtime_ns}'.encode()).hexdigest()
    directory = Path(load_config()['course_media']['directory']).resolve() / 'preview-cache'
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    return directory, directory / f'{cache_id}-{key}.pdf'


def document_preview(path, name, cache_id):
    """Serve an authorized document; callers must check access and source existence first."""
    suffix = Path(name).suffix.lower()
    inline_types = {'.pdf': 'application/pdf', '.txt': 'text/plain', '.png': 'image/png',
                    '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
                    '.xls': 'application/vnd.ms-excel', '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}
    if suffix in inline_types:
        return FileResponse(path, media_type=inline_types[suffix], filename=name,
                            content_disposition_type='inline', headers={
                                'Cache-Control': 'private, no-store',
                                'X-Content-Type-Options': 'nosniff',
                                'Content-Security-Policy': "default-src 'none'; sandbox"})
    if suffix not in {'.doc', '.docx', '.ppt', '.pptx'}:
        raise HTTPException(415, '该文件格式暂不支持在线预览，请下载后查看')
    config = load_config()['presentation']
    converter = shutil.which(config['converter'])
    if converter is None:
        raise HTTPException(503, 'Office 文档预览服务未安装，请联系管理员配置 LibreOffice')
    cache_directory, cached_pdf = office_preview_cache(cache_id, path)
    if cached_pdf.is_file():
        return FileResponse(cached_pdf, media_type='application/pdf', filename='课程资料预览.pdf',
                            content_disposition_type='inline', headers={
                                'Cache-Control': 'private, no-store',
                                'X-Content-Type-Options': 'nosniff'})
    directory = Path(tempfile.mkdtemp(prefix='.course-preview-', dir=cache_directory))
    profile = None
    try:
        profile = tempfile.TemporaryDirectory(prefix='course-office-profile-')
        environment = os.environ.copy()
        if config['fontconfig_file']:
            environment['FONTCONFIG_FILE'] = config['fontconfig_file']
        try:
            source = path
            if path.suffix.lower() != suffix:
                source = directory / ('source' + suffix)
                shutil.copyfile(path, source)
            result = subprocess.run([converter, f'-env:UserInstallation={Path(profile.name).as_uri()}',
                '--headless', '--convert-to', 'pdf', '--outdir', str(directory), str(source)],
                capture_output=True, timeout=config['timeout_seconds'], check=False, env=environment)
        except subprocess.TimeoutExpired as error:
            raise HTTPException(504, '文档转换预览超时，请下载文件后查看') from error
        except OSError as error:
            raise HTTPException(503, '无法启动文档预览服务，请联系管理员') from error
        converted = directory / f'{source.stem}.pdf'
        if result.returncode or not converted.is_file():
            raise HTTPException(422, '该 Office 文档无法转换预览，请下载文件后查看')
        os.replace(converted, cached_pdf)
        profile.cleanup()
        profile = None
        for stale in cache_directory.glob(f'{cache_id}-*.pdf'):
            if stale != cached_pdf:
                stale.unlink(missing_ok=True)
        return FileResponse(cached_pdf, media_type='application/pdf', filename='课程资料预览.pdf',
                            content_disposition_type='inline', headers={
                                'Cache-Control': 'private, no-store',
                                'X-Content-Type-Options': 'nosniff'})
    except BaseException:
        if profile is not None:
            profile.cleanup()
        raise
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def document_page(pdf_path, page_number, scale, text=False):
    """Return selectable text geometry or a raster of an already authorized page."""
    try:
        with fitz.open(pdf_path) as document:
            if page_number < 1 or page_number > document.page_count:
                raise HTTPException(404, '课程资料页码不存在')
            page = document.load_page(page_number - 1)
            if text:
                spans = []
                for block in page.get_text('dict', flags=fitz.TEXTFLAGS_TEXT, sort=True)['blocks']:
                    for line in block.get('lines', []):
                        for span in line['spans']:
                            spans.append({key: span[key] for key in ('text', 'bbox', 'origin', 'size')} | {
                                'dir': line['dir'], 'line_end': span is line['spans'][-1]})
                return JSONResponse({'width': page.rect.width, 'height': page.rect.height, 'spans': spans},
                                    headers={'Cache-Control': 'private, no-store',
                                             'X-Content-Type-Options': 'nosniff'})
            raster_scale = min(scale, 4096 / max(page.rect.width, page.rect.height))
            image = page.get_pixmap(matrix=fitz.Matrix(raster_scale, raster_scale), alpha=False).tobytes('png')
            return Response(image, media_type='image/png', headers={
                'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff',
                'X-Page-Count': str(document.page_count),
                'X-Page-Width': str(page.rect.width), 'X-Page-Height': str(page.rect.height)})
    except HTTPException:
        raise
    except (OSError, ValueError, RuntimeError) as error:
        raise HTTPException(422, '该文档页面暂时无法渲染，请下载文件后查看') from error
