"""JSON-template Webhook notifications without interpolating JSON source text."""

import copy
import json
import re
from urllib.parse import urlsplit

import requests


PLACEHOLDER_NAMES = frozenset({
    'title', 'content', 'event', 'taskId', 'jobId', 'jobName', 'status',
    'statusName', 'srcPath', 'dstPath', 'allNum', 'successNum', 'failNum',
    'otherNum', 'duration', 'size', 'sizeText', 'startTime', 'endTime', 'error',
    'files', 'fileNames', 'filesText', 'fileCount', 'failedFiles',
    'failedFilesText', 'failedFileCount',
})
_NUMBER_FIELDS = frozenset({
    'taskId', 'jobId', 'status', 'allNum', 'successNum', 'failNum', 'otherNum',
    'duration', 'size', 'fileCount', 'failedFileCount',
})
_ARRAY_FIELDS = frozenset({'files', 'fileNames', 'failedFiles'})
_PLACEHOLDER = re.compile(r'\{\{(.*?)\}\}', re.DOTALL)
_HEADER_NAME = re.compile(r"^[!#$%&'*+.^_`|~0-9A-Za-z-]+$")
_TIMEOUT = (10, 30)


def example_webhook_context():
    """Return non-sensitive example values for the notification test action."""
    return {
        'event': 'notification.test',
        'taskId': 1001,
        'jobId': 1,
        'jobName': '示例同步作业',
        'status': 3,
        'statusName': '完成（部分失败）',
        'srcPath': '/example/source',
        'dstPath': '/example/target',
        'allNum': 3,
        'successNum': 2,
        'failNum': 1,
        'otherNum': 0,
        'duration': 12,
        'size': 3072,
        'sizeText': '3.00 KB',
        'startTime': '2026-11-08T12:00:00+08:00',
        'endTime': '2026-11-08T12:00:12+08:00',
        'error': '',
        'files': [
            {'name': 'example-1.txt', 'srcPath': '/example/source/example-1.txt',
             'dstPath': '/example/target/example-1.txt', 'size': 1024, 'operation': 'copy',
             'status': 2, 'error': ''},
            {'name': 'example-2.txt', 'srcPath': '/example/source/example-2.txt',
             'dstPath': '/example/target/example-2.txt', 'size': 2048, 'operation': 'copy',
             'status': 2, 'error': ''},
        ],
        'fileNames': ['example-1.txt', 'example-2.txt'],
        'filesText': '- /example/target/example-1.txt\n- /example/target/example-2.txt',
        'fileCount': 2,
        'failedFiles': [
            {'name': 'example-3.txt', 'srcPath': '/example/source/example-3.txt',
             'dstPath': '/example/target/example-3.txt', 'size': 4096, 'operation': 'copy',
             'status': 7, 'error': '示例错误'},
        ],
        'failedFilesText': '- /example/target/example-3.txt（示例错误）',
        'failedFileCount': 1,
    }


def _reject_json_constant(_value):
    # Python otherwise accepts NaN/Infinity, which are not valid JSON.
    raise ValueError('invalid JSON constant')


def _parse_json(value, field):
    if not isinstance(value, str):
        raise ValueError('Webhook %s 必须为 JSON 字符串' % field)
    try:
        return json.loads(value, parse_constant=_reject_json_constant)
    except (ValueError, TypeError, RecursionError):
        raise ValueError('Webhook %s 不是有效的 JSON' % field) from None


def _placeholder_name(match):
    name = match.group(1).strip()
    if name not in PLACEHOLDER_NAMES:
        # Never echo arbitrary template text; it may contain sensitive content.
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,63}', name):
            raise ValueError('Webhook 模板包含未知占位符：%s' % name)
        raise ValueError('Webhook 模板包含无效或未知占位符')
    return name


def _validate_template(value):
    if isinstance(value, dict):
        for child in value.values():
            _validate_template(child)
    elif isinstance(value, list):
        for child in value:
            _validate_template(child)
    elif isinstance(value, str):
        for match in _PLACEHOLDER.finditer(value):
            _placeholder_name(match)
        remaining = _PLACEHOLDER.sub('', value)
        if '{{' in remaining or '}}' in remaining:
            raise ValueError('Webhook 模板包含未闭合或无效占位符')


def validate_webhook_params(params):
    """Validate method-5 configuration and return its parsed, normalized form.

    The returned ``headers`` is a dictionary and ``bodyTemplate`` is the
    parsed JSON object/array. Persist the original JSON-string configuration.
    Error messages contain field names, never configuration values.
    """
    if not isinstance(params, dict):
        raise ValueError('Webhook 配置必须为对象')
    url = params.get('url')
    if not isinstance(url, str) or not url.strip():
        raise ValueError('Webhook URL 不能为空')
    url = url.strip()
    if any(ord(char) < 32 or ord(char) == 127 for char in url):
        raise ValueError('Webhook URL 含无效字符')
    try:
        parts = urlsplit(url)
        if parts.scheme.lower() not in ('http', 'https') or not parts.hostname:
            raise ValueError()
        # Evaluate the port property to reject malformed or out-of-range ports.
        parts.port
        if parts.username is not None or parts.password is not None:
            raise ValueError('credentials')
    except (ValueError, TypeError):
        raise ValueError('Webhook URL 必须为有效 HTTP(S) 地址，且不得含用户名或密码') from None
    method = params.get('method', 'POST')
    if not isinstance(method, str) or method.strip().upper() not in ('POST', 'PUT'):
        raise ValueError('Webhook 请求方法仅支持 POST 或 PUT')
    headers = _parse_json(params.get('headers', '{}'), 'headers')
    if not isinstance(headers, dict) or any(not isinstance(value, str) for value in headers.values()):
        raise ValueError('Webhook headers 必须为值均为字符串的 JSON 对象')
    for name, value in headers.items():
        if not _HEADER_NAME.fullmatch(name) or '\r' in value or '\n' in value:
            raise ValueError('Webhook headers 含无效名称或换行符')
    template = _parse_json(params.get('bodyTemplate'), 'bodyTemplate')
    if not isinstance(template, (dict, list)):
        raise ValueError('Webhook bodyTemplate 必须为 JSON 对象或数组')
    try:
        _validate_template(template)
    except RecursionError:
        raise ValueError('Webhook bodyTemplate 嵌套层级过深') from None
    response_mode = params.get('responseMode', 'http')
    if response_mode not in ('http', 'wecom'):
        raise ValueError('Webhook responseMode 仅支持 http 或 wecom')
    not_send_null = params.get('notSendNull', False)
    if not isinstance(not_send_null, bool):
        raise ValueError('Webhook notSendNull 必须为布尔值')
    return {
        'url': url,
        'method': method.strip().upper(),
        'headers': headers,
        'bodyTemplate': template,
        'responseMode': response_mode,
        'notSendNull': not_send_null,
    }


def _as_text(value):
    if isinstance(value, str):
        return value
    if value is None:
        return ''
    # JSON text is deterministic for numeric/boolean and structured values.
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _replace_values(value, context):
    if isinstance(value, dict):
        return {key: _replace_values(child, context) for key, child in value.items()}
    if isinstance(value, list):
        return [_replace_values(child, context) for child in value]
    if not isinstance(value, str):
        return value
    whole = _PLACEHOLDER.fullmatch(value)
    if whole:
        return copy.deepcopy(context[_placeholder_name(whole)])
    return _PLACEHOLDER.sub(lambda match: _as_text(context[_placeholder_name(match)]), value)


def _build_payload(normalized, title, content, context):
    if context is not None and not isinstance(context, dict):
        raise ValueError('Webhook context 必须为对象')
    values = {name: [] if name in _ARRAY_FIELDS else 0 if name in _NUMBER_FIELDS else ''
              for name in PLACEHOLDER_NAMES}
    if context:
        values.update({key: value for key, value in context.items() if key in PLACEHOLDER_NAMES})
    values.update({'title': title, 'content': content})
    try:
        payload = _replace_values(normalized['bodyTemplate'], values)
        # Validate the completed payload before passing it to the HTTP client.
        json.dumps(payload, ensure_ascii=False, allow_nan=False)
        return payload
    except (TypeError, ValueError, RecursionError):
        raise ValueError('Webhook 模板上下文无法转换为 JSON') from None


def build_webhook_payload(params, title, content, context=None):
    """Parse JSON first, then replace string values while preserving types."""
    return _build_payload(validate_webhook_params(params), title, content, context)


def send_webhook(params, title, content, context=None):
    """Send once, with no redirects/retries and no sensitive error details."""
    normalized = validate_webhook_params(params)
    payload = _build_payload(normalized, title, content, context)
    try:
        response = requests.request(
            normalized['method'], normalized['url'],
            headers=normalized['headers'], json=payload, timeout=_TIMEOUT,
            allow_redirects=False,
        )
    except requests.Timeout:
        raise RuntimeError('Webhook 请求超时') from None
    except requests.ConnectionError:
        raise RuntimeError('Webhook 连接失败') from None
    except (requests.RequestException, ValueError, TypeError):
        raise RuntimeError('Webhook 请求失败') from None
    if not 200 <= response.status_code < 300:
        raise RuntimeError('Webhook HTTP 状态码：%s' % response.status_code)
    if normalized['responseMode'] == 'wecom':
        try:
            result = response.json()
        except (ValueError, TypeError):
            raise RuntimeError('企业微信 Webhook 返回无效 JSON') from None
        if not isinstance(result, dict):
            raise RuntimeError('企业微信 Webhook 返回无效响应')
        errcode = result.get('errcode')
        if type(errcode) is not int:
            raise RuntimeError('企业微信 Webhook 响应缺少有效 errcode')
        if errcode != 0:
            raise RuntimeError('企业微信 Webhook errcode：%s' % errcode)
