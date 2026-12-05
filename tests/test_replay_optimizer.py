import json
import shutil
import subprocess

import pytest


def test_smooth_copy_is_faststart_bounded_and_preserves_original(tmp_path):
    from app.services import replay_optimizer as replay
    if not shutil.which('ffmpeg'):
        pytest.skip('ffmpeg is required for the real media smoke')
    source = tmp_path / 'recording.mp4'
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i',
                    'testsrc2=size=1920x1080:rate=30:duration=2', '-f', 'lavfi', '-i',
                    'anullsrc=r=44100:cl=stereo:d=2', '-af', "aselect='not(between(t,0.5,1.5))'",
                    '-c:a', 'aac', '-c:v', 'libx264',
                    '-y', str(source)], check=True)
    original = source.read_bytes()
    result = replay.optimize(source, replay.options())
    assert source.read_bytes() == original
    data = result.read_bytes()
    video = json.loads(subprocess.check_output([
        'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
        'stream=width,height', '-of', 'json', str(result)]))['streams'][0]
    assert (video['width'], video['height']) == (1920, 1080)
    assert result.stat().st_size < source.stat().st_size
    assert data.index(b'moov') < data.index(b'mdat')
    original_copy = replay.cached(source, 'original')
    for output in [result, original_copy]:
        packets = json.loads(subprocess.check_output([
            'ffprobe', '-v', 'error', '-select_streams', 'a:0', '-show_packets',
            '-show_entries', 'packet=pts_time', '-of', 'json', str(output)]))['packets']
        times = [float(packet['pts_time']) for packet in packets]
        assert max(b-a for a, b in zip(times, times[1:])) < 0.05
    assert original_copy and original_copy != source
    data = original_copy.read_bytes()
    assert data.index(b'moov') < data.index(b'mdat')
    assert replay.cached(source) == result
    assert replay.optimize(source, replay.options()) == result
    source.unlink()
    replay.remove(source)
    assert not result.exists()


def test_failed_transcode_never_publishes_partial_video(tmp_path):
    from app.services import replay_optimizer as replay
    source = tmp_path / 'broken.mp4'
    source.write_bytes(b'not a video' * 10)
    with pytest.raises((subprocess.CalledProcessError, RuntimeError)):
        replay.optimize(source, replay.options())
    assert replay.cached(source) is None
    assert not list(tmp_path.rglob('*.tmp.mp4'))


def test_changed_source_does_not_reuse_previous_playback_copy(tmp_path):
    from app.services import replay_optimizer as replay
    source = tmp_path / 'recording.mp4'
    source.write_bytes(b'original')
    output = replay.destination(source, replay.options())
    output.parent.mkdir(parents=True)
    output.write_bytes(b'prepared')
    assert replay.cached(source) == output
    source.write_bytes(b'replaced recording')
    assert replay.cached(source) is None
