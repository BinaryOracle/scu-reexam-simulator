"""Multimodal prompts use configured providers without exposing secrets."""

import httpx
import pytest
from fastapi import HTTPException
from app.services import ai


def config(monkeypatch, **sections):
    monkeypatch.setattr(ai, 'load_config', lambda: sections)


def test_chat_separates_role_from_untrusted_media_and_uses_omni_text_mode(monkeypatch):
    config(monkeypatch, ai={'api_key': 'secret', 'api_key_env': 'UNUSED',
        'base_url': 'https://provider.test/compatible-mode/v1', 'model': 'qwen3.8-omni-flash',
        'request_timeout_seconds': 90})
    captured = {}
    def post(url, **kwargs):
        captured.update(url=url, **kwargs)
        return httpx.Response(200, request=httpx.Request('POST', url), json={
            'choices': [{'message': {'content': [{'type': 'text', 'text': '专家问题'}]}}]})
    monkeypatch.setattr(ai.httpx, 'post', post)
    media = [{'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,aGVsbG8='}}]
    assert ai.chat('用户材料', system='只担任面试专家', media=media, max_tokens=900) == '专家问题'
    payload = captured['json']
    assert payload['messages'] == [{'role': 'system', 'content': '只担任面试专家'},
        {'role': 'user', 'content': [{'type': 'text', 'text': '用户材料'}, *media]}]
    assert payload['modalities'] == ['text']
    assert payload['reasoning_effort'] == 'none'
    assert payload['max_tokens'] == 900
    assert payload['stream'] is False
    assert captured['timeout'] == 90
    assert media[0]['type'] == 'image_url'


def test_chat_preserves_plain_text_api_and_uses_configured_secret(monkeypatch):
    config(monkeypatch, ai={'api_key': 'secret', 'api_key_env': 'UNUSED',
        'base_url': 'https://provider.test/v1', 'model': 'plain-model', 'request_timeout_seconds': 90})
    def post(url, **kwargs):
        assert kwargs['headers']['Authorization'] == 'Bearer secret'
        assert kwargs['json']['messages'] == [{'role': 'user', 'content': '问题'}]
        assert 'reasoning_effort' not in kwargs['json']
        return httpx.Response(200, request=httpx.Request('POST', url),
            json={'choices': [{'message': {'content': '回答'}}]})
    monkeypatch.setattr(ai.httpx, 'post', post)
    assert ai.chat('问题') == '回答'


def test_chat_can_select_a_separate_configured_feature_model(monkeypatch):
    config(monkeypatch, ai={'api_key': 'secret', 'api_key_env': 'UNUSED',
        'base_url': 'https://provider.test/v1', 'model': 'qwen3.8-omni-flash', 'request_timeout_seconds': 90})
    captured = {}
    def post(url, **kwargs):
        captured.update(kwargs)
        assert kwargs['json']['model'] == 'qwen3.8-flash'
        assert 'modalities' not in kwargs['json']
        return httpx.Response(200, request=httpx.Request('POST', url),
            json={'choices': [{'message': {'content': '趋势'}}]})
    monkeypatch.setattr(ai.httpx, 'post', post)
    assert ai.chat('汇总来源', model='qwen3.8-flash', request_timeout_seconds=45) == '趋势'
    assert captured['timeout'] == 45


def test_chat_reports_provider_read_timeouts_as_gateway_timeout(monkeypatch):
    config(monkeypatch, ai={'api_key': 'secret', 'api_key_env': 'UNUSED',
        'base_url': 'https://provider.test/v1', 'model': 'plain-model', 'request_timeout_seconds': 90})

    def post(url, **kwargs):
        raise httpx.ReadTimeout('provider response timed out', request=httpx.Request('POST', url))

    monkeypatch.setattr(ai.httpx, 'post', post)
    with pytest.raises(HTTPException) as error:
        ai.chat('汇总趋势')

    assert error.value.status_code == 504
    assert '费用以阿里云用量记录为准' in error.value.detail


def test_removed_speech_providers_are_not_exposed():
    from app.services import ai
    assert not hasattr(ai, 'synthesize')
    assert not hasattr(ai, 'transcribe')
    assert not hasattr(ai, 'media_audio')
