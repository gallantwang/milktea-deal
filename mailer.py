"""邮件发送模块：通过 QQ 邮箱 SMTP 发送纯文本邮件。"""
import smtplib
import ssl
from email.header import Header
from email.mime.text import MIMEText

SMTP_HOST = "smtp.qq.com"
SMTP_PORT = 465


def send_mail(config, subject, body):
    """发送纯文本邮件，配置不完整时跳过并返回 False。"""
    email_cfg = config.get("email", {})
    sender = (email_cfg.get("sender") or "").strip()
    auth_code = (email_cfg.get("auth_code") or "").strip()
    receiver = (email_cfg.get("receiver") or "").strip()

    if not (sender and auth_code and receiver):
        print("[skip] 邮件配置不完整（sender / auth_code / receiver），跳过发送")
        return False

    msg = MIMEText(body, "plain", "utf-8")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = sender
    msg["To"] = receiver

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context) as server:
        server.login(sender, auth_code)
        server.sendmail(sender, [receiver], msg.as_string())

    print(f"[ok] 邮件已发送至 {receiver}")
    return True
