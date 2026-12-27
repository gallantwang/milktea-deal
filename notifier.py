"""飞书推送模块：通过群自定义机器人 Webhook 推送文本消息。

飞书自定义机器人走 HTTPS，不受 GitHub Actions 封禁 SMTP 端口的影响。
支持两种安全设置：
- 自定义关键词：无需签名，直接 POST；
- 签名校验：在配置里提供 secret，本模块自动计算 timestamp + sign。
"""
import base64
import hashlib
import hmac
import time

import requests

# 单条文本消息的安全上限（飞书文本消息约 30KB，这里留足余量，超出则分片发送）
MAX_CHARS = 4000


def _gen_sign(secret):
    """按飞书官方算法生成签名（仅在配置了 secret 时使用）。"""
    timestamp = str(int(time.time()))
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    sign = base64.b64encode(hmac_code).decode("utf-8")
    return timestamp, sign


def _split(text):
    """按行把长文本切成不超过 MAX_CHARS 的若干段。"""
    if len(text) <= MAX_CHARS:
        return [text]
    chunks, buf = [], ""
    for line in text.splitlines(keepends=True):
        if buf and len(buf) + len(line) > MAX_CHARS:
            chunks.append(buf)
            buf = ""
        buf += line
    if buf:
        chunks.append(buf)
    return chunks


def _post(webhook, secret, text):
    """发送一段文本，飞书返回非 0 视为失败。"""
    payload = {"msg_type": "text", "content": {"text": text}}
    if secret:
        timestamp, sign = _gen_sign(secret)
        payload["timestamp"] = timestamp
        payload["sign"] = sign

    resp = requests.post(webhook, json=payload, timeout=15)
    resp.raise_for_status()
    data = resp.json()
    code = data.get("code", data.get("StatusCode", 0))
    if code != 0:
        raise RuntimeError(f"飞书返回异常: {data}")
    return data


def send_feishu(config, text):
    """推送文本到飞书群机器人，配置缺失时跳过并返回 False。"""
    feishu_cfg = config.get("feishu", {})
    webhook = (feishu_cfg.get("webhook") or "").strip()
    secret = (feishu_cfg.get("secret") or "").strip()

    if not webhook:
        print("[skip] 飞书配置不完整（webhook），跳过推送")
        return False

    chunks = _split(text)
    for idx, chunk in enumerate(chunks, start=1):
        _post(webhook, secret, chunk)
        print(f"[ok] 飞书已推送第 {idx}/{len(chunks)} 段（{len(chunk)} 字）")
        if idx < len(chunks):
            time.sleep(0.3)
    return True
