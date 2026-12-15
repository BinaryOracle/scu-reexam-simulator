"""Deployment checks fail clearly without touching application data."""
from scripts import check_judge


def test_unavailable_check_reports_reason_without_running_code(monkeypatch, capsys):
    monkeypatch.setattr(check_judge.coding_judge, 'availability', lambda: {
        'available': False, 'reason': 'docker_unreachable', 'notice': 'Docker 连接失败'})
    monkeypatch.setattr(check_judge.coding_judge, 'evaluate', lambda *args: (_ for _ in ()).throw(AssertionError('must not run')))
    assert check_judge.main(['--run']) == 1
    assert 'docker_unreachable' in capsys.readouterr().out


def test_execution_check_covers_supported_languages_and_target_sum(monkeypatch):
    monkeypatch.setattr(check_judge.coding_judge, 'availability', lambda: {
        'available': True, 'reason': 'ready', 'notice': 'Ready'})
    calls = []
    monkeypatch.setattr(check_judge.coding_judge, 'evaluate', lambda language, source, cases: (
        calls.append(language) or {'status': 'Accepted', 'detail': ''}))
    def target(platform, language, source, cases, meta):
        assert platform == 'leetcode' and language == 'cpp11'
        assert meta['name'] == 'findTargetSumWays'
        assert cases == [{'input': 'nums=[1,1,1,1,1], target=3', 'output': '5'}]
        return {'status': 'Accepted', 'detail': ''}
    monkeypatch.setattr(check_judge.coding_test_adapters, 'evaluate', target)
    assert check_judge.main(['--run']) == 0
    assert calls == ['cpp11', 'cpp20', 'c', 'python3']


def test_failed_execution_makes_deployment_check_fail(monkeypatch, capsys):
    monkeypatch.setattr(check_judge.coding_judge, 'availability', lambda: {
        'available': True, 'reason': 'ready', 'notice': 'Ready'})
    monkeypatch.setattr(check_judge.coding_judge, 'evaluate', lambda *args: {
        'status': 'System Error', 'detail': 'bind mount unavailable'})
    monkeypatch.setattr(check_judge.coding_test_adapters, 'evaluate', lambda *args: {
        'status': 'System Error', 'detail': 'bind mount unavailable'})
    assert check_judge.main(['--run']) == 1
    assert 'bind mount unavailable' in capsys.readouterr().out
