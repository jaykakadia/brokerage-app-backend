from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, field_validator


class MailSettingsRead(BaseModel):
    smtp_host: str = "smtp.gmail.com"
    smtp_email: str = ""
    smtp_port: int = 587
    smtp_encryption: str = "tls"  # ssl, tls
    from_name: str = "TradeCall India"
    has_password: bool = False

    model_config = ConfigDict(from_attributes=True)


class MailSettingsUpdate(BaseModel):
    smtp_host: str
    smtp_email: str
    smtp_password: Optional[str] = None
    smtp_port: int = 587
    smtp_encryption: str = "tls"
    from_name: Optional[str] = "TradeCall India"


class TestMailRequest(BaseModel):
    test_email: str


class OtpWhatsAppSettingsRead(BaseModel):
    """Admin view of OTP delivery channel and Meta WhatsApp Cloud API settings. Token is never exposed."""
    otp_channel: str = "email"
    whatsapp_api_url: str = "https://graph.facebook.com"
    whatsapp_api_version: str = "v21.0"
    whatsapp_phone_number_id: str = ""
    whatsapp_otp_template_name: str = ""
    whatsapp_otp_template_lang: str = "en_US"
    whatsapp_otp_template_copy_code_button: bool = True
    whatsapp_default_country_code: str = "91"
    whatsapp_mock: bool = True
    has_access_token: bool = False

    model_config = ConfigDict(from_attributes=True)


class OtpWhatsAppSettingsUpdate(BaseModel):
    otp_channel: str = "email"
    whatsapp_api_url: str = "https://graph.facebook.com"
    whatsapp_api_version: str = "v21.0"
    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: Optional[str] = None
    whatsapp_otp_template_name: str = ""
    whatsapp_otp_template_lang: str = "en_US"
    whatsapp_otp_template_copy_code_button: bool = True
    whatsapp_default_country_code: str = "91"
    whatsapp_mock: bool = True

    @field_validator("otp_channel", mode="before")
    @classmethod
    def validate_otp_channel(cls, v: str) -> str:
        norm = str(v or "email").strip().lower()
        if norm not in {"email", "whatsapp", "both"}:
            raise ValueError("otp_channel must be one of: email, whatsapp, both")
        return norm

    @field_validator("whatsapp_api_url", mode="before")
    @classmethod
    def validate_api_url(cls, v: str) -> str:
        url = str(v or "").strip()
        if not url.lower().startswith("https://"):
            raise ValueError("whatsapp_api_url must start with https://")
        return url.rstrip("/")

    @field_validator("whatsapp_default_country_code", mode="before")
    @classmethod
    def validate_country_code(cls, v: str) -> str:
        digits = "".join(ch for ch in str(v or "") if ch.isdigit())
        if digits and not (1 <= len(digits) <= 4):
            raise ValueError("whatsapp_default_country_code must be 1 to 4 digits")
        return digits


class TestWhatsAppRequest(BaseModel):
    test_phone: str



class SignupGuideSettings(BaseModel):
    """Help links shown on the Create Account screen."""
    blog_url: str = ""
    video_url: str = ""


class SocialLinksSettings(BaseModel):
    """Social media links shown in the website footer."""
    facebook_url: str = ""
    instagram_url: str = ""
    youtube_url: str = ""
    linkedin_url: str = ""
    x_url: str = ""
    gbp_url: str = ""
    whatsapp_number: str = ""
    support_email: str = ""
