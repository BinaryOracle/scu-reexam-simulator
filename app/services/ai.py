"""Configured multimodal chat for PPT-based expert questions."""
import os

import httpx
from fastapi import HTTPException
from app.config import load_config
from app.services import model_settings


def _key(cfg, service):
    key = cfg.get('api_key') or os.getenv(cfg.get('api_key_env', ''))
    if not key or not cfg.get('base_url'):
        raise HTTPException(503, f'未配置{service}服务密钥或接口')
    return key


def _provider_failure(response, service):
    """Translate known provider failures without forwarding provider text or credentials."""
    status = response.status_code
    try:
        body = response.json()
        error = body.get('error', body)
        code = str(error.get('code', '')).lower()
        message = str(error.get('message', '')).lower()
    except (ValueError, AttributeError, TypeError):
        code, message = '', ''
    signal = code + ' ' + message
    if status in (401, 403):
        reason = '密钥或模型授权不可用，请管理员检查配置'
    elif status == 429:
        reason = '服务繁忙或额度不足，请稍后重试'
    elif status == 404 or ('model' in signal and any(value in signal for value in ('not_supported', 'not_exist', 'not supported', 'not found', 'not exist', 'unsupported', 'is invalid', 'invalid model'))):
        reason = '模型或接口不受支持，请管理员核对模型名称和服务地址'
    elif status == 400:
        reason = '请求参数不被支持，请管理员检查模型和接口配置'
    else:
        reason = '服务暂时不可用，请稍后重试'
    return HTTPException(502, f'{service}失败（HTTP {status}）：{reason}')


def _message_text(body):
    content = body['choices'][0]['message']['content']
    if isinstance(content, list):
        content = ''.join(part.get('text', '') for part in content if isinstance(part, dict))
    if not isinstance(content, str):
        raise ValueError('provider returned non-text content')
    return content.strip()


def chat(prompt, *, system=None, media=None, model=None, request_timeout_seconds=None, max_tokens=None, service='interview'):
    """Keep the expert role separate from user material and request text-only output."""
    cfg = model_settings.resolve(service, load_config())
    key = _key(cfg, 'AI')
    messages = []
    if system:
        messages.append({'role': 'system', 'content': system})
    content = [{'type': 'text', 'text': prompt}, *media] if media else prompt
    messages.append({'role': 'user', 'content': content})
    selected_model = model or cfg['model']
    payload = {'model': selected_model, 'messages': messages, 'stream': False}
    if max_tokens is not None:
        payload['max_tokens'] = max_tokens
    if 'omni' in selected_model.lower():
        payload['modalities'] = ['text']
        payload['reasoning_effort'] = 'none'
    try:
        response = httpx.post(cfg['base_url'].rstrip('/') + '/chat/completions',
            headers={'Authorization': 'Bearer ' + key}, json=payload,
            timeout=request_timeout_seconds or cfg.get('request_timeout_seconds', 90))
        response.raise_for_status()
        text = _message_text(response.json())
        if not text:
            raise ValueError('empty model response')
        return text
    except httpx.HTTPStatusError as error:
        raise _provider_failure(error.response, 'AI') from error
    except httpx.TimeoutException as error:
        raise HTTPException(504,
            '等待 AI 响应超时；模型服务可能已受理请求，Token 费用以阿里云用量记录为准，请核对后再重试') from error
    except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as error:
        raise HTTPException(502, 'AI 服务返回异常，请稍后重试') from error
