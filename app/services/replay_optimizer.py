"""Prepare private, bandwidth-bounded replay copies without changing Egress originals."""
import hashlib
import json
import logging
import queue
import shutil
import subprocess
import threading
from pathlib import Path

from app.config import load_config

logger = logging.getLogger(__name__)
_lock = threading.Lock()
_jobs = queue.Queue()
_pending = set()
_failed = set()
_stop = threading.Event()
_thread = None
_process = None


def options():
    return load_config()['live']['replay']


def destination(source, config, quality='smooth'):
    """Invalidate derived media when either its original or encoding settings change."""
    metadata = source.stat()
    identity = json.dumps([2, metadata.st_size, metadata.st_mtime_ns, config], sort_keys=True)
    fingerprint = hashlib.sha256(identity.encode()).hexdigest()[:24]
    suffix = '-original' if quality == 'original' else ''
    return source.parent / '.playback' / source.name / f'{fingerprint}{suffix}.mp4'


def cached(source, quality='smooth'):
    if not options()['enabled'] or not source.is_file():
        return None
    path = destination(source, options(), quality)
    return path if path.is_file() and path.stat().st_size else None


def _prepare(source, config, target, encoding, cancelled):
    global _process
    if target.is_file() and target.stat().st_size:
        return target
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temporary = target.with_suffix('.tmp.mp4')
    command = [config['ffmpeg'], '-nostdin', '-v', 'error', '-y',
               '-threads', str(config['threads']), '-i', str(source),
               '-map', '0:v:0', '-map', '0:a:0?', *encoding,
               '-movflags', '+faststart', str(temporary)]
    identity = destination(source, config)
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    with _lock:
        _process = process
    try:
        if cancelled is not None and cancelled.is_set():
            process.terminate()
        _, error = process.communicate(timeout=config['timeout_seconds'])
        if process.returncode:
            raise subprocess.CalledProcessError(process.returncode, command, stderr=error)
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise RuntimeError('empty replay output')
        if not source.is_file() or destination(source, config) != identity:
            raise RuntimeError('recording changed or was deleted during processing')
        temporary.chmod(0o600)
        temporary.replace(target)
        return target
    finally:
        if process.poll() is None:
            process.kill()
            process.communicate()
        with _lock:
            if _process is process:
                _process = None
        temporary.unlink(missing_ok=True)


def optimize(source, config, cancelled=None):
    """Prepare fast-start original and smooth copies, leaving the Egress file intact."""
    _prepare(source, config, destination(source, config, 'original'),
             ['-c:v', 'copy', '-c:a', 'aac', '-b:a', '128k',
              '-af', 'aresample=async=1:first_pts=0'], cancelled)
    rate = config['video_bitrate']
    frame_rate = config['frame_rate']
    encoding = ['-filter_threads', str(config['threads']), '-vf',
                f"scale=w='min({config['width']},iw)':h='min({config['height']},ih)':force_original_aspect_ratio=decrease:force_divisible_by=2",
                '-c:v', 'libx264', '-preset', config['preset'], '-threads', str(config['threads']),
                '-crf', str(config['crf']), '-maxrate', f'{rate}k', '-bufsize', f'{rate * 2}k',
                '-r', str(frame_rate), '-g', str(frame_rate * 2), '-keyint_min', str(frame_rate * 2),
                '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '64k',
                '-af', 'aresample=async=1:first_pts=0']
    return _prepare(source, config, destination(source, config), encoding, cancelled)


def enqueue(source):
    """Queue once per original/settings revision; unavailable tools preserve original playback."""
    config = options()
    if not config['enabled'] or not source.is_file() or source.stat().st_size < 32:
        return False
    if cached(source) and cached(source, 'original'):
        return False
    identity = str(destination(source, config))
    with _lock:
        if _thread is None or not _thread.is_alive() or _stop.is_set() or identity in _failed:
            return False
        if identity not in _pending:
            _pending.add(identity)
            _jobs.put((source, config, identity))
    return True


def _work():
    while not _stop.is_set():
        try:
            source, config, identity = _jobs.get(timeout=0.5)
        except queue.Empty:
            continue
        try:
            if source.is_file() and not _stop.is_set():
                optimize(source, config, _stop)
        except (OSError, subprocess.SubprocessError, RuntimeError) as error:
            with _lock:
                _failed.add(identity)
            logger.warning('Replay optimization failed for %s: %s; original retained', source.name, type(error).__name__)
        finally:
            with _lock:
                _pending.discard(identity)
            _jobs.task_done()


def start():
    """Process existing and future completed recordings with a single bounded encoder."""
    global _thread, _jobs
    if _thread and _thread.is_alive():
        return
    config = options()
    if not config['enabled']:
        return
    if not shutil.which(config['ffmpeg']):
        logger.warning('Replay optimization unavailable: install configured ffmpeg; original playback remains available')
        return
    _stop.clear()
    _jobs = queue.Queue()
    _pending.clear()
    _failed.clear()
    _thread = threading.Thread(target=_work, name='replay-optimizer', daemon=True)
    _thread.start()
    from app.db import connect
    directory = Path(load_config()['live']['directory']) / 'recordings'
    with connect() as db:
        names = [row[0] for row in db.execute("SELECT path FROM live_recordings WHERE status='ready' ORDER BY id DESC")]
    for name in names:
        path = directory / name
        if path.resolve().parent == directory.resolve():
            enqueue(path)


def stop():
    """Terminate the owned encoder before application shutdown."""
    _stop.set()
    with _lock:
        process = _process
    if process and process.poll() is None:
        process.terminate()
    if _thread:
        _thread.join(timeout=5)


def remove(source):
    """Remove derived private media when its recording is deleted."""
    with _lock:
        process = _process
    if process and process.poll() is None and str(source) in process.args:
        process.terminate()
    directory = source.parent / '.playback' / source.name
    if directory.exists():
        shutil.rmtree(directory)
