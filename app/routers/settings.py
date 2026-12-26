from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_admin, get_db
from app.db.models.user import User
from app.db.models.setting import SystemSetting
from app.schemas.common import APIResponse, MessageResponse
from app.schemas.setting import (
    MailSettingsRead, MailSettingsUpdate, TestMailRequest,
    OtpWhatsAppSettingsRead, OtpWhatsAppSettingsUpdate, TestWhatsAppRequest,
    SignupGuideSettings, SocialLinksSettings,
)
from app.services.mail_service import mail_service
from app.services.whatsapp_service import whatsapp_service, normalize_whatsapp_phone

router = APIRouter(prefix="/api/v1/admin/settings", tags=["Admin Settings"])
public_router = APIRouter(prefix="/api/v1/settings", tags=["Public Settings"])

SIGNUP_GUIDE_KEYS = {"blog_url": "signup_guide_blog_url", "video_url": "signup_guide_video_url"}

SOCIAL_LINKS_KEYS = {
    "facebook_url": "social_facebook_url",
    "instagram_url": "social_instagram_url",
    "youtube_url": "social_youtube_url",
    "linkedin_url": "social_linkedin_url",
    "x_url": "social_x_url",
    "gbp_url": "social_gbp_url",
    "whatsapp_number": "footer_whatsapp_number",
    "support_email": "footer_support_email",
}

DEFAULT_SOCIAL_LINKS = {
    "facebook_url": "https://facebook.com",
    "instagram_url": "https://instagram.com",
    "youtube_url": "https://youtube.com",
    "linkedin_url": "https://linkedin.com",
    "x_url": "https://x.com",
    "gbp_url": "",
    "whatsapp_number": "9992292828",
    "support_email": "support.tradecall@gmail.com",
}


def _read_social_links(db: Session) -> SocialLinksSettings:
    rows = db.query(SystemSetting).filter(SystemSetting.key.in_(SOCIAL_LINKS_KEYS.values())).all()
    values = {row.key: row.value for row in rows}
    data = {
        field: values.get(db_key) or DEFAULT_SOCIAL_LINKS.get(field, "")
        for field, db_key in SOCIAL_LINKS_KEYS.items()
    }
    return SocialLinksSettings(**data)


@public_router.get("/social-links", response_model=APIResponse[SocialLinksSettings])
def get_public_social_links(db: Session = Depends(get_db)):
    """Public endpoint: social links and contact info shown in the website footer."""
    return APIResponse(status="success", data=_read_social_links(db))


@router.get("/social-links", response_model=APIResponse[SocialLinksSettings])
def get_social_links(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Admin endpoint to view social links and contact info."""
    return APIResponse(status="success", data=_read_social_links(db))


@router.post("/social-links", response_model=APIResponse[SocialLinksSettings])
def save_social_links(
    req: SocialLinksSettings,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Admin endpoint to update social links and footer contact details."""
    def _normalize_url(val: str) -> str:
        s = val.strip()
        if not s:
            return ""
        if not s.lower().startswith(("http://", "https://")):
            return "https://" + s
        return s

    for field, key in SOCIAL_LINKS_KEYS.items():
        raw_val = getattr(req, field, "") or ""
        if field.endswith("_url"):
            val = _normalize_url(raw_val)
        elif field == "support_email":
            val = raw_val.strip().lower()
        else:
            val = raw_val.strip()

        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row:
            row.value = val
        else:
            db.add(SystemSetting(key=key, value=val, is_encrypted=False))

    db.commit()
    return APIResponse(
        status="success",
        message="Social and footer links updated successfully.",
        data=_read_social_links(db)
    )


def _read_signup_guide(db: Session) -> SignupGuideSettings:
    rows = db.query(SystemSetting).filter(SystemSetting.key.in_(SIGNUP_GUIDE_KEYS.values())).all()
    values = {row.key: row.value for row in rows}
    return SignupGuideSettings(
        blog_url=values.get(SIGNUP_GUIDE_KEYS["blog_url"], ""),
        video_url=values.get(SIGNUP_GUIDE_KEYS["video_url"], ""),
    )


@public_router.get("/signup-guide", response_model=APIResponse[SignupGuideSettings])
def get_public_signup_guide(db: Session = Depends(get_db)):
    """Public endpoint: help links shown on the Create Account screen."""
    return APIResponse(status="success", data=_read_signup_guide(db))


@router.get("/signup-guide", response_model=APIResponse[SignupGuideSettings])
def get_signup_guide(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    return APIResponse(status="success", data=_read_signup_guide(db))


@router.post("/signup-guide", response_model=APIResponse[SignupGuideSettings])
def save_signup_guide(
    req: SignupGuideSettings,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Admin endpoint to set the blog and video links shown on the Create Account screen."""
    cleaned = {field: (getattr(req, field) or "").strip() for field in SIGNUP_GUIDE_KEYS}
    for val in cleaned.values():
        if val and not val.lower().startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Links must start with http:// or https://")

    for field, key in SIGNUP_GUIDE_KEYS.items():
        val = cleaned[field]
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        if row:
            row.value = val
        else:
            db.add(SystemSetting(key=key, value=val, is_encrypted=False))
    db.commit()
    return APIResponse(status="success", message="Sign-up guide links saved.", data=_read_signup_guide(db))


@router.get("/mail", response_model=APIResponse[MailSettingsRead])
def get_mail_settings(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Admin endpoint to view mail settings. Raw password is never exposed."""
    cfg = mail_service.get_active_config(db)
    has_pwd = bool(cfg.get("password"))
    enc_mode = "ssl" if cfg.get("use_ssl") else "tls"

    data = MailSettingsRead(
        smtp_host=cfg.get("host") or "smtp.gmail.com",
        smtp_email=cfg.get("username") or "",
        smtp_port=cfg.get("port") or 587,
        smtp_encryption=enc_mode,
        from_name=cfg.get("from_name") or "TradeCall India",
        has_password=has_pwd
    )
    return APIResponse(status="success", data=data)


@router.post("/mail", response_model=MessageResponse)
def save_mail_settings(
    req: MailSettingsUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Admin endpoint to update SMTP mail configuration in system_settings."""
    settings_map = {
        "smtp_host": req.smtp_host.strip(),
        "smtp_email": req.smtp_email.strip(),
        "smtp_port": str(req.smtp_port),
        "smtp_encryption": req.smtp_encryption.lower().strip(),
        "smtp_from_name": (req.from_name or "TradeCall India").strip(),
    }
    from app.core.security import encrypt_secret
    if req.smtp_password and req.smtp_password.strip():
        settings_map["smtp_password"] = encrypt_secret(req.smtp_password.strip())

    for key, val in settings_map.items():
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        is_enc = (key == "smtp_password")
        if row:
            row.value = val
            row.is_encrypted = is_enc
        else:
            db.add(SystemSetting(key=key, value=val, is_encrypted=is_enc))

    db.commit()
    return MessageResponse(status="success", message="Mail settings saved successfully.")


@router.post("/mail/test", response_model=MessageResponse)
def send_test_email(
    req: TestMailRequest,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db)
):
    """Admin endpoint to send a test email to verify SMTP configuration."""
    target_email = req.test_email.strip()
    if not target_email:
        raise HTTPException(status_code=400, detail="Test email address is required.")

    subject = "TradeCall India - SMTP Test Email"
    html = f"""
    <div style="font-family: Arial, sans-serif; max-width: 500px; margin: 0 auto; padding: 20px; border: 1px solid #10b981; border-radius: 8px;">
        <h2 style="color: #0c6253;">SMTP Test Email Successful!</h2>
        <p>This email confirms that your TradeCall mail settings are properly configured and working.</p>
        <p style="color: #6b7280; font-size: 13px;">Dispatched by TradeCall Admin.</p>
    </div>
    """
    text = "TradeCall India - SMTP Test Email Successful! Your mail settings are properly configured."

    success = mail_service._send_smtp(
        to_email=target_email,
        subject=subject,
        html_content=html,
        text_content=text,
        db=db
    )

    if not success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send test email. Please check your SMTP host, port, credentials, and encryption mode."
        )

    return MessageResponse(status="success", message=f"Test email successfully sent to {target_email}!")


def _read_whatsapp_settings(db: Session) -> OtpWhatsAppSettingsRead:
    cfg = whatsapp_service.get_active_config(db)
    return OtpWhatsAppSettingsRead(
        otp_channel=cfg["otp_channel"],
        whatsapp_api_url=cfg["api_url"],
        whatsapp_api_version=cfg["api_version"],
        whatsapp_phone_number_id=cfg["phone_number_id"],
        whatsapp_otp_template_name=cfg["otp_template_name"],
        whatsapp_otp_template_lang=cfg["otp_template_lang"],
        whatsapp_otp_template_copy_code_button=cfg["copy_code_button"],
        whatsapp_default_country_code=cfg["default_country_code"],
        whatsapp_mock=cfg["mock"],
        has_access_token=bool(cfg["access_token"]),
    )


@router.get("/whatsapp", response_model=APIResponse[OtpWhatsAppSettingsRead])
def get_whatsapp_settings(
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin endpoint to view OTP channel and Meta WhatsApp Cloud API settings. Raw access token is never exposed."""
    return APIResponse(status="success", data=_read_whatsapp_settings(db))


@router.post("/whatsapp", response_model=APIResponse[OtpWhatsAppSettingsRead])
def save_whatsapp_settings(
    req: OtpWhatsAppSettingsUpdate,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin endpoint to update OTP channel and Meta WhatsApp Cloud API settings in system_settings."""
    settings_map = {
        "otp_channel": req.otp_channel,
        "whatsapp_api_url": req.whatsapp_api_url,
        "whatsapp_api_version": req.whatsapp_api_version.strip().strip("/") or "v21.0",
        "whatsapp_phone_number_id": req.whatsapp_phone_number_id.strip(),
        "whatsapp_otp_template_name": req.whatsapp_otp_template_name.strip(),
        "whatsapp_otp_template_lang": req.whatsapp_otp_template_lang.strip() or "en_US",
        "whatsapp_otp_template_copy_code_button": "true" if req.whatsapp_otp_template_copy_code_button else "false",
        "whatsapp_default_country_code": req.whatsapp_default_country_code or "91",
        "whatsapp_mock": "true" if req.whatsapp_mock else "false",
    }
    if req.whatsapp_access_token and req.whatsapp_access_token.strip():
        from app.core.security import encrypt_secret
        settings_map["whatsapp_access_token"] = encrypt_secret(req.whatsapp_access_token.strip())

    for key, val in settings_map.items():
        row = db.query(SystemSetting).filter(SystemSetting.key == key).first()
        is_enc = key == "whatsapp_access_token"
        if row:
            row.value = val
            row.is_encrypted = is_enc
        else:
            db.add(SystemSetting(key=key, value=val, is_encrypted=is_enc))

    db.commit()
    return APIResponse(
        status="success",
        message="OTP & WhatsApp settings saved successfully.",
        data=_read_whatsapp_settings(db),
    )


@router.post("/whatsapp/test", response_model=MessageResponse)
def send_test_whatsapp_otp(
    req: TestWhatsAppRequest,
    admin: User = Depends(get_current_admin),
    db: Session = Depends(get_db),
):
    """Admin endpoint to send a test OTP message via the active WhatsApp Cloud API config."""
    cfg = whatsapp_service.get_active_config(db)
    normalized = normalize_whatsapp_phone(req.test_phone, cfg["default_country_code"])
    if not normalized:
        raise HTTPException(status_code=400, detail="Please enter a valid WhatsApp mobile number.")

    success = whatsapp_service.send_otp(
        to_phone=normalized,
        otp="123456",
        action="admin_test",
        name=admin.name,
        db=db,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to send test WhatsApp OTP. Check your Phone Number ID, Access Token, Template Name, and mock mode setting.",
        )
    return MessageResponse(status="success", message=f"Test WhatsApp OTP successfully sent to {normalized}!")
