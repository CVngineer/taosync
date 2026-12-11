"""Security and dispatch primitives for the CloudSaver/n8n webhook integration."""

import base64
import hashlib
import hmac
import secrets

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from common.config import getConfig
from common.LNG import G
from mapper import jobMapper, webhookMapper
from service.syncJob import jobService

_TOKEN_BYTES = 32
_SALT_BYTES = 16
_PBKDF2_ITERATIONS = 210_000
_ENCRYPTION_INFO = b"taosync/reusable-webhook-bearer-token/v1"
_TOKEN_AAD = b"taosync-reusable-webhook-token-v1"
_AES_GCM_NONCE_BYTES = 12
MAX_JOB_ID = 2**63 - 1


class WebhookDisabledError(PermissionError):
    pass


class WebhookUnauthorizedError(PermissionError):
    pass


def create_token_record():
    """Return a one-time plaintext token and its non-reversible persistence record."""
    token = secrets.token_urlsafe(_TOKEN_BYTES)
    salt = secrets.token_bytes(_SALT_BYTES)
    token_hash = hashlib.pbkdf2_hmac(
        "sha256", token.encode("utf-8"), salt, _PBKDF2_ITERATIONS
    )
    return token, {
        "tokenSalt": base64.urlsafe_b64encode(salt).decode("ascii"),
        "tokenHash": base64.urlsafe_b64encode(token_hash).decode("ascii"),
    }


def _token_encryption_key():
    """Derive a dedicated AEAD key from TaoSync's persistent installation key."""
    master_key = getConfig()["server"].get("passwdStr")
    if not isinstance(master_key, str) or not master_key:
        raise RuntimeError("Webhook Token 加密密钥不可用")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=None,
        info=_ENCRYPTION_INFO,
    ).derive(master_key.encode("utf-8"))


def create_reusable_token_record():
    """Create a token record with a verifier and authenticated ciphertext."""
    token, verifier = create_token_record()
    nonce = secrets.token_bytes(_AES_GCM_NONCE_BYTES)
    ciphertext = AESGCM(_token_encryption_key()).encrypt(
        nonce, token.encode("utf-8"), _TOKEN_AAD
    )
    return token, {
        "reusableTokenSalt": verifier["tokenSalt"],
        "reusableTokenHash": verifier["tokenHash"],
        "reusableTokenCiphertext": base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii"),
    }


def verify_token(token, record):
    """Verify either a legacy credential or the reusable administrator token."""
    if not isinstance(token, str) or not token or not isinstance(record, dict):
        return False
    token_bytes = token.encode("utf-8")
    for salt_field, hash_field in (
        ("tokenSalt", "tokenHash"),
        ("reusableTokenSalt", "reusableTokenHash"),
    ):
        try:
            salt = base64.urlsafe_b64decode(record[salt_field].encode("ascii"))
            expected = base64.urlsafe_b64decode(record[hash_field].encode("ascii"))
        except (KeyError, AttributeError, TypeError, ValueError):
            continue
        actual = hashlib.pbkdf2_hmac("sha256", token_bytes, salt, _PBKDF2_ITERATIONS)
        if hmac.compare_digest(actual, expected):
            return True
    return False


def validate_job_id(job_id):
    """Accept only a positive integer job identifier."""
    if (isinstance(job_id, bool) or not isinstance(job_id, int)
            or not 0 < job_id <= MAX_JOB_ID):
        raise ValueError("jobId 必须是 1 到 9223372036854775807 之间的整数")
    return job_id


def normalize_allowed_job_ids(job_ids, require_nonempty=True):
    """Validate, deduplicate and sort an explicit job allowlist."""
    if not isinstance(job_ids, list):
        raise ValueError("allowedJobIds 必须是作业 ID 数组")
    normalized = sorted({validate_job_id(job_id) for job_id in job_ids})
    if require_nonempty and not normalized:
        raise ValueError("启用自动触发前，请至少选择一个已启用的作业")
    return normalized


def get_public_config():
    """Return configuration safe to render in the administrator UI."""
    config = webhookMapper.get_config()
    return {
        "enabled": config.get("enabled") == 1,
        "allowedJobIds": config.get("allowedJobIds", []),
        "hasToken": bool(
            (config.get("tokenSalt") and config.get("tokenHash"))
            or (config.get("reusableTokenSalt") and config.get("reusableTokenHash"))
        ),
        "hasLegacyToken": bool(config.get("tokenSalt") and config.get("tokenHash")),
        "hasReusableToken": bool(
            config.get("reusableTokenSalt") and config.get("reusableTokenHash")
            and config.get("reusableTokenCiphertext")
        ),
        "tokenCreatedAt": config.get("tokenCreatedAt"),
        "tokenRotatedAt": config.get("tokenRotatedAt"),
        "reusableTokenCreatedAt": config.get("reusableTokenCreatedAt"),
        "reusableTokenRotatedAt": config.get("reusableTokenRotatedAt"),
    }


def save_config(enabled, allowed_job_ids):
    """Persist a validated webhook switch and explicit enabled-job allowlist."""
    if not isinstance(enabled, bool):
        raise ValueError("enabled 必须是布尔值")
    allowed_job_ids = normalize_allowed_job_ids(allowed_job_ids, require_nonempty=enabled)
    if enabled:
        jobs = {job["id"]: job for job in jobMapper.getJobList()}
        for job_id in allowed_job_ids:
            job = jobs.get(job_id)
            if job is None:
                raise ValueError(f"作业 #{job_id} 不存在，可能已删除；请刷新并重新选择")
            if job.get("enable") != 1:
                raise ValueError(f"作业 #{job_id} 已停用，请先启用作业或取消选择")
    return webhookMapper.update_config(enabled, allowed_job_ids)


def generate_token(rotated=False):
    """Generate a reusable token without invalidating existing legacy clients."""
    token, verifier = create_reusable_token_record()
    webhookMapper.save_reusable_token_record(verifier, rotated=rotated)
    return token


def reveal_reusable_token():
    """Decrypt and return the reusable token only through explicit admin action."""
    config = webhookMapper.get_config()
    ciphertext = config.get("reusableTokenCiphertext")
    if not (config.get("reusableTokenSalt") and config.get("reusableTokenHash") and ciphertext):
        raise ValueError("尚无可重复查看的 Token；生成新 Token 后即可再次显示或复制")
    try:
        encoded = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
        if len(encoded) <= _AES_GCM_NONCE_BYTES:
            raise ValueError
        nonce, data = encoded[:_AES_GCM_NONCE_BYTES], encoded[_AES_GCM_NONCE_BYTES:]
        token = AESGCM(_token_encryption_key()).decrypt(nonce, data, _TOKEN_AAD).decode("utf-8")
    except (InvalidTag, UnicodeDecodeError, AttributeError, TypeError, ValueError):
        raise RuntimeError("Token 解密失败，请生成新 Token") from None
    if not verify_token(token, config):
        raise RuntimeError("Token 校验失败，请生成新 Token")
    return token


def revoke_legacy_token():
    """Revoke only the hash-only legacy credential; preserve reusable token."""
    webhookMapper.revoke_legacy_token()
    return get_public_config()


def trigger_allowed_job(token, job_id):
    """Authenticate and start one allowlisted job without exposing admin sessions."""
    job_id = validate_job_id(job_id)
    config = webhookMapper.get_config()
    if config.get("enabled") != 1:
        raise WebhookDisabledError("webhook is disabled")
    if not verify_token(token, config):
        raise WebhookUnauthorizedError("invalid webhook token")
    if job_id not in config.get("allowedJobIds", []):
        raise PermissionError("job is not allowed for webhook triggering")
    try:
        jobService.doJobManual(job_id)
    except Exception as exc:
        if str(exc) == G('job_running'):
            return "already_running"
        raise ValueError(str(exc)) from exc
    return "accepted"
