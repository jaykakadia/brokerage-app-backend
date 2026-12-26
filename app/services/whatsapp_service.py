import logging
import re
from typing import Any, Dict, List, Optional
import httpx
from sqlalchemy.orm import Session

from app.core.config import settings

logger = logging.getLogger(__name__)

VALID_OTP_CHANNELS = {"email", "whatsapp", "both"}


def _parse_bool(value: Optional[str], default: bool) -> bool:
    if value is None:
        return default
    norm = value.strip().lower()
    if norm in {"true", "1", "yes", "on"}:
        return True
    if norm in {"false", "0", "no", "off"}:
        return False
    return default


def normalize_whatsapp_phone(phone: Optional[str], default_country_code: str = "") -> str:
    """Returns digits-only E.164 phone number without leading '+', or '' if invalid."""
    if not phone:
        return ""
    digits = re.sub(r"\D+", "", str(phone))
    if not digits:
        return ""
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    cc = re.sub(r"\D+", "", default_country_code or "")
    if len(digits) == 10 and cc:
        digits = f"{cc}{digits}"
    if not (10 <= len(digits) <= 15):
        return ""
    return digits


class WhatsAppService:
    def __init__(self):
        self.sent_messages: List[Dict[str, Any]] = []

    def get_active_config(self, db: Optional[Session] = None) -> Dict[str, Any]:
        """Resolves OTP channel and WhatsApp Cloud API config from system_settings with env fallback."""
        cfg: Dict[str, Any] = {
            "otp_channel": (settings.OTP_CHANNEL or "email").strip().lower(),
            "api_url": settings.WHATSAPP_API_URL,
            "api_version": settings.WHATSAPP_API_VERSION,
            "phone_number_id": settings.WHATSAPP_PHONE_NUMBER_ID,
            "access_token": settings.WHATSAPP_ACCESS_TOKEN,
            "otp_template_name": settings.WHATSAPP_OTP_TEMPLATE_NAME,
            "otp_template_lang": settings.WHATSAPP_OTP_TEMPLATE_LANG,
            "copy_code_button": settings.WHATSAPP_OTP_TEMPLATE_COPY_CODE_BUTTON,
            "default_country_code": settings.WHATSAPP_DEFAULT_COUNTRY_CODE,
            "mock": settings.WHATSAPP_MOCK,
        }
        if db:
            try:
                from sqlalchemy import or_
                from app.db.models.setting import SystemSetting

                rows = (
                    db.query(SystemSetting)
                    .filter(
                        or_(
                            SystemSetting.key == "otp_channel",
                            SystemSetting.key.like("whatsapp_%"),
                        )
                    )
                    .all()
                )
                db_settings = {s.key: s.value for s in rows}

                ch = (db_settings.get("otp_channel") or "").strip().lower()
                if ch in VALID_OTP_CHANNELS:
                    cfg["otp_channel"] = ch
                if db_settings.get("whatsapp_api_url"):
                    cfg["api_url"] = db_settings["whatsapp_api_url"].strip()
                if db_settings.get("whatsapp_api_version"):
                    cfg["api_version"] = db_settings["whatsapp_api_version"].strip()
                if db_settings.get("whatsapp_phone_number_id"):
                    cfg["phone_number_id"] = db_settings["whatsapp_phone_number_id"].strip()
                if db_settings.get("whatsapp_access_token"):
                    from app.core.security import decrypt_secret
                    cfg["access_token"] = decrypt_secret(db_settings["whatsapp_access_token"])
                if db_settings.get("whatsapp_otp_template_name"):
                    cfg["otp_template_name"] = db_settings["whatsapp_otp_template_name"].strip()
                if db_settings.get("whatsapp_otp_template_lang"):
                    cfg["otp_template_lang"] = db_settings["whatsapp_otp_template_lang"].strip()
                if "whatsapp_otp_template_copy_code_button" in db_settings:
                    cfg["copy_code_button"] = _parse_bool(
                        db_settings["whatsapp_otp_template_copy_code_button"],
                        cfg["copy_code_button"],
                    )
                if db_settings.get("whatsapp_default_country_code"):
                    cfg["default_country_code"] = db_settings["whatsapp_default_country_code"].strip()
                if "whatsapp_mock" in db_settings:
                    cfg["mock"] = _parse_bool(db_settings["whatsapp_mock"], cfg["mock"])
            except Exception as exc:
                logger.warning("Failed to load WhatsApp/OTP settings from DB; using env fallback: %r", exc)
        return cfg

    def _build_otp_payload(self, to_phone: str, otp: str, cfg: Dict[str, Any]) -> Dict[str, Any]:
        components: List[Dict[str, Any]] = [
            {
                "type": "body",
                "parameters": [{"type": "text", "text": otp}],
            }
        ]
        if cfg["copy_code_button"]:
            components.append(
                {
                    "type": "button",
                    "sub_type": "url",
                    "index": "0",
                    "parameters": [{"type": "text", "text": otp}],
                }
            )
        return {
            "messaging_product": "whatsapp",
            "recipient_type": "individual",
            "to": to_phone,
            "type": "template",
            "template": {
                "name": cfg["otp_template_name"],
                "language": {"code": cfg["otp_template_lang"]},
                "components": components,
            },
        }

    def send_otp(
        self,
        to_phone: str,
        otp: str,
        action: str = "register",
        name: Optional[str] = None,
        db: Optional[Session] = None,
    ) -> bool:
        """Sends an OTP using a Meta WhatsApp Cloud API authentication template."""
        cfg = self.get_active_config(db)
        normalized = normalize_whatsapp_phone(to_phone, cfg["default_country_code"])
        if not normalized:
            logger.warning("WhatsApp OTP skipped: invalid phone number format for action=%s", action)
            return False

        payload = self._build_otp_payload(normalized, otp, cfg)

        if cfg["mock"]:
            self.sent_messages.append(
                {
                    "to": normalized,
                    "otp": otp,
                    "action": action,
                    "name": name,
                    "template": cfg["otp_template_name"] or "mock_otp",
                    "payload": payload,
                }
            )
            return True

        if not (cfg["phone_number_id"] and cfg["access_token"] and cfg["otp_template_name"]):
            logger.error(
                "WhatsApp Cloud API is not fully configured "
                "(requires WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN, WHATSAPP_OTP_TEMPLATE_NAME)"
            )
            return False

        url = (
            f"{cfg['api_url'].rstrip('/')}/"
            f"{cfg['api_version'].strip('/')}/"
            f"{cfg['phone_number_id'].strip()}/messages"
        )
        headers = {
            "Authorization": f"Bearer {cfg['access_token']}",
            "Content-Type": "application/json",
        }

        try:
            resp = httpx.post(url, json=payload, headers=headers, timeout=15)
        except httpx.HTTPError as exc:
            logger.error("WhatsApp OTP send to %s failed: %r", normalized, exc)
            return False

        if resp.status_code >= 300:
            logger.error(
                "WhatsApp OTP send to %s rejected (%s): %s",
                normalized,
                resp.status_code,
                resp.text[:300],
            )
            return False
        return True


whatsapp_service = WhatsAppService()
