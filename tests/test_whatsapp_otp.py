import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.services.auth_service import auth_service
from app.services.mail_service import mail_service
from app.services.whatsapp_service import normalize_whatsapp_phone, whatsapp_service


@pytest.fixture(autouse=True)
def reset_otp_and_delivery_stores():
    prev_otp_store = dict(auth_service._otp_store)
    prev_emails = list(mail_service.sent_emails)
    prev_wa = list(whatsapp_service.sent_messages)
    yield
    auth_service._otp_store.clear()
    auth_service._otp_store.update(prev_otp_store)
    mail_service.sent_emails[:] = prev_emails
    whatsapp_service.sent_messages[:] = prev_wa


def test_normalize_whatsapp_phone():
    assert normalize_whatsapp_phone("9876543210", "91") == "919876543210"
    assert normalize_whatsapp_phone("+91 98765-43210", "91") == "919876543210"
    assert normalize_whatsapp_phone("09876543210", "91") == "919876543210"
    assert normalize_whatsapp_phone("00919876543210", "91") == "919876543210"
    assert normalize_whatsapp_phone("+1 415 555 2671", "91") == "14155552671"
    assert normalize_whatsapp_phone("12345", "91") == ""
    assert normalize_whatsapp_phone("1234567890123456", "91") == ""
    assert normalize_whatsapp_phone("", "91") == ""
    assert normalize_whatsapp_phone(None, "91") == ""


def test_otp_channel_config_validation():
    assert Settings(OTP_CHANNEL="EMAIL").OTP_CHANNEL == "email"
    assert Settings(OTP_CHANNEL=" WhatsApp ").OTP_CHANNEL == "whatsapp"
    assert Settings(OTP_CHANNEL="both").OTP_CHANNEL == "both"
    with pytest.raises(ValidationError):
        Settings(OTP_CHANNEL="sms")


def test_whatsapp_cloud_api_payload_and_headers(monkeypatch):
    import app.services.whatsapp_service as ws

    calls = []

    class FakeResp:
        status_code = 200
        text = '{"messages":[{"id":"wamid.123"}]}'

    def fake_post(url, json, headers, timeout):
        calls.append((url, json, headers, timeout))
        return FakeResp()

    monkeypatch.setattr(settings, "WHATSAPP_MOCK", False)
    monkeypatch.setattr(settings, "WHATSAPP_API_URL", "https://graph.facebook.com/")
    monkeypatch.setattr(settings, "WHATSAPP_API_VERSION", "v21.0")
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "123456789")
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", "meta-token")
    monkeypatch.setattr(settings, "WHATSAPP_OTP_TEMPLATE_NAME", "tradecall_otp")
    monkeypatch.setattr(settings, "WHATSAPP_OTP_TEMPLATE_LANG", "en_US")
    monkeypatch.setattr(settings, "WHATSAPP_OTP_TEMPLATE_COPY_CODE_BUTTON", True)
    monkeypatch.setattr(settings, "WHATSAPP_DEFAULT_COUNTRY_CODE", "91")
    monkeypatch.setattr(ws.httpx, "post", fake_post)

    whatsapp_service.sent_messages.clear()
    assert whatsapp_service.send_otp("9876543210", "654321", action="register") is True
    # Live sends are not retained in memory
    assert whatsapp_service.sent_messages == []

    url, payload, headers, timeout = calls[0]
    assert url == "https://graph.facebook.com/v21.0/123456789/messages"
    assert headers["Authorization"] == "Bearer meta-token"
    assert timeout == 15
    assert payload["messaging_product"] == "whatsapp"
    assert payload["to"] == "919876543210"
    assert payload["template"]["name"] == "tradecall_otp"
    assert payload["template"]["language"] == {"code": "en_US"}
    assert payload["template"]["components"] == [
        {"type": "body", "parameters": [{"type": "text", "text": "654321"}]},
        {
            "type": "button",
            "sub_type": "url",
            "index": "0",
            "parameters": [{"type": "text", "text": "654321"}],
        },
    ]

    # Without copy-code button
    monkeypatch.setattr(settings, "WHATSAPP_OTP_TEMPLATE_COPY_CODE_BUTTON", False)
    assert whatsapp_service.send_otp("+919876543210", "112233") is True
    assert len(calls[1][1]["template"]["components"]) == 1


def test_whatsapp_cloud_api_failure_modes(monkeypatch):
    import app.services.whatsapp_service as ws

    monkeypatch.setattr(settings, "WHATSAPP_MOCK", False)
    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "")
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", "")
    monkeypatch.setattr(settings, "WHATSAPP_OTP_TEMPLATE_NAME", "")
    assert whatsapp_service.send_otp("9876543210", "123456") is False

    monkeypatch.setattr(settings, "WHATSAPP_PHONE_NUMBER_ID", "123")
    monkeypatch.setattr(settings, "WHATSAPP_ACCESS_TOKEN", "tok")
    monkeypatch.setattr(settings, "WHATSAPP_OTP_TEMPLATE_NAME", "tpl")

    class ErrResp:
        status_code = 400
        text = '{"error":{"code":132000}}'

    monkeypatch.setattr(ws.httpx, "post", lambda *a, **k: ErrResp())
    assert whatsapp_service.send_otp("9876543210", "123456") is False

    def raise_err(*a, **k):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr(ws.httpx, "post", raise_err)
    assert whatsapp_service.send_otp("9876543210", "123456") is False


def test_send_otp_whatsapp_only_flow(client, monkeypatch):
    monkeypatch.setattr(settings, "OTP_CHANNEL", "whatsapp")
    monkeypatch.setattr(settings, "WHATSAPP_MOCK", True)
    mail_service.sent_emails.clear()
    whatsapp_service.sent_messages.clear()

    email = "waonly@example.com"
    auth_service._otp_store.pop((email, "register"), None)

    # Missing phone is rejected with 400 and does not trigger cooldown
    bad = client.post("/api/v1/auth/send-otp", json={"email": email, "action": "register"})
    assert bad.status_code == 400

    res = client.post(
        "/api/v1/auth/send-otp",
        json={"email": email, "phone": "9876500001", "action": "register", "name": "Ravi"},
    )
    assert res.status_code == 200
    assert res.json()["message"] == "OTP sent to your WhatsApp. Valid for 10 minutes."
    assert len(mail_service.sent_emails) == 0
    assert len(whatsapp_service.sent_messages) == 1
    assert whatsapp_service.sent_messages[0]["to"] == "919876500001"
    otp = whatsapp_service.sent_messages[0]["otp"]

    verify = client.post("/api/v1/auth/verify-otp", json={"email": email, "otp": otp})
    assert verify.status_code == 200


def test_send_otp_whatsapp_forgot_and_profile_update_use_user_phone(client, test_user, monkeypatch):
    monkeypatch.setattr(settings, "OTP_CHANNEL", "whatsapp")
    monkeypatch.setattr(settings, "WHATSAPP_MOCK", True)
    whatsapp_service.sent_messages.clear()
    auth_service._otp_store.pop((test_user.email, "forgot"), None)
    auth_service._otp_store.pop((test_user.email, "profile_update"), None)

    res_forgot = client.post("/api/v1/auth/send-otp", json={"email": test_user.email, "action": "forgot"})
    assert res_forgot.status_code == 200
    assert whatsapp_service.sent_messages[-1]["to"] == f"91{test_user.phone}"

    res_prof = client.post("/api/v1/auth/send-otp", json={"email": test_user.email, "action": "profile_update"})
    assert res_prof.status_code == 200
    assert whatsapp_service.sent_messages[-1]["to"] == f"91{test_user.phone}"


def test_send_otp_both_channels_same_code(client, monkeypatch):
    monkeypatch.setattr(settings, "OTP_CHANNEL", "both")
    monkeypatch.setattr(settings, "WHATSAPP_MOCK", True)
    mail_service.sent_emails.clear()
    whatsapp_service.sent_messages.clear()

    email = "both@example.com"
    auth_service._otp_store.pop((email, "register"), None)

    res = client.post(
        "/api/v1/auth/send-otp",
        json={"email": email, "phone": "+91 98765-00002", "action": "register"},
    )
    assert res.status_code == 200
    assert res.json()["message"] == "OTP sent to your email and WhatsApp. Valid for 10 minutes."
    assert len(mail_service.sent_emails) == 1
    assert len(whatsapp_service.sent_messages) == 1

    email_otp = mail_service.sent_emails[-1]["subject"].split(":")[-1].strip()
    wa_otp = whatsapp_service.sent_messages[-1]["otp"]
    assert email_otp == wa_otp

    verify = client.post("/api/v1/auth/verify-otp", json={"email": email, "otp": wa_otp})
    assert verify.status_code == 200


def test_send_otp_both_best_effort_and_total_failure(client, monkeypatch):
    monkeypatch.setattr(settings, "OTP_CHANNEL", "both")

    # Case 1: WhatsApp fails, email succeeds -> 200 mentioning email only
    e1 = "both_email_only@example.com"
    auth_service._otp_store.pop((e1, "register"), None)
    monkeypatch.setattr(mail_service, "send_verification_otp", lambda *a, **k: True)
    monkeypatch.setattr(whatsapp_service, "send_otp", lambda *a, **k: False)
    r1 = client.post("/api/v1/auth/send-otp", json={"email": e1, "phone": "9876500003", "action": "register"})
    assert r1.status_code == 200
    assert r1.json()["message"] == "OTP sent to your email. Valid for 10 minutes."

    # Case 2: email fails, WhatsApp succeeds -> 200 mentioning WhatsApp only
    e2 = "both_wa_only@example.com"
    auth_service._otp_store.pop((e2, "register"), None)
    monkeypatch.setattr(mail_service, "send_verification_otp", lambda *a, **k: False)
    monkeypatch.setattr(whatsapp_service, "send_otp", lambda *a, **k: True)
    r2 = client.post("/api/v1/auth/send-otp", json={"email": e2, "phone": "9876500004", "action": "register"})
    assert r2.status_code == 200
    assert r2.json()["message"] == "OTP sent to your WhatsApp. Valid for 10 minutes."

    # Case 3: both fail -> 503 and no cooldown
    e3 = "both_fail@example.com"
    auth_service._otp_store.pop((e3, "register"), None)
    monkeypatch.setattr(mail_service, "send_verification_otp", lambda *a, **k: False)
    monkeypatch.setattr(whatsapp_service, "send_otp", lambda *a, **k: False)
    r3 = client.post("/api/v1/auth/send-otp", json={"email": e3, "phone": "9876500005", "action": "register"})
    assert r3.status_code == 503

    monkeypatch.setattr(whatsapp_service, "send_otp", lambda *a, **k: True)
    r3_retry = client.post("/api/v1/auth/send-otp", json={"email": e3, "phone": "9876500005", "action": "register"})
    assert r3_retry.status_code == 200


def test_failed_whatsapp_only_does_not_start_cooldown(client, monkeypatch):
    monkeypatch.setattr(settings, "OTP_CHANNEL", "whatsapp")
    email = "wa_flaky@example.com"
    auth_service._otp_store.pop((email, "register"), None)

    monkeypatch.setattr(whatsapp_service, "send_otp", lambda *a, **k: False)
    r1 = client.post("/api/v1/auth/send-otp", json={"email": email, "phone": "9876500006", "action": "register"})
    assert r1.status_code == 503

    monkeypatch.setattr(whatsapp_service, "send_otp", lambda *a, **k: True)
    r2 = client.post("/api/v1/auth/send-otp", json={"email": email, "phone": "9876500006", "action": "register"})
    assert r2.status_code == 200


def test_admin_whatsapp_settings_crud_encryption_and_live_override(client, admin_user, test_user, db_session, monkeypatch):
    from app.core.security import decrypt_secret
    from app.db.models.setting import SystemSetting
    import app.services.whatsapp_service as ws

    # 1. Non-admin is blocked from all 3 endpoints
    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})
    assert client.get("/api/v1/admin/settings/whatsapp").status_code == 403
    assert client.post("/api/v1/admin/settings/whatsapp", json={"otp_channel": "whatsapp"}).status_code == 403
    assert client.post("/api/v1/admin/settings/whatsapp/test", json={"test_phone": "9876543210"}).status_code == 403

    # 2. Admin login & GET defaults (token never exposed)
    client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"})
    res_get = client.get("/api/v1/admin/settings/whatsapp")
    assert res_get.status_code == 200
    data = res_get.json()["data"]
    assert data["otp_channel"] == "email"
    assert data["whatsapp_mock"] is True
    assert data["has_access_token"] is False
    assert "whatsapp_access_token" not in data

    # 3. Validation rejects invalid channel & non-https API URL
    assert client.post("/api/v1/admin/settings/whatsapp", json={"otp_channel": "sms"}).status_code == 422
    assert client.post(
        "/api/v1/admin/settings/whatsapp",
        json={"otp_channel": "whatsapp", "whatsapp_api_url": "http://graph.facebook.com"},
    ).status_code == 422

    # 4. Admin saves all fields; access token encrypted at rest in DB
    res_save = client.post(
        "/api/v1/admin/settings/whatsapp",
        json={
            "otp_channel": "whatsapp",
            "whatsapp_api_url": "https://graph.facebook.com/",
            "whatsapp_api_version": "v22.0",
            "whatsapp_phone_number_id": "555666777",
            "whatsapp_access_token": "EAAG-super-secret-token",
            "whatsapp_otp_template_name": "tradecall_login_otp",
            "whatsapp_otp_template_lang": "en",
            "whatsapp_otp_template_copy_code_button": False,
            "whatsapp_default_country_code": "+91",
            "whatsapp_mock": False,
        },
    )
    assert res_save.status_code == 200
    saved = res_save.json()["data"]
    assert saved["otp_channel"] == "whatsapp"
    assert saved["whatsapp_api_url"] == "https://graph.facebook.com"
    assert saved["whatsapp_api_version"] == "v22.0"
    assert saved["whatsapp_phone_number_id"] == "555666777"
    assert saved["whatsapp_otp_template_name"] == "tradecall_login_otp"
    assert saved["whatsapp_otp_template_lang"] == "en"
    assert saved["whatsapp_otp_template_copy_code_button"] is False
    assert saved["whatsapp_default_country_code"] == "91"
    assert saved["whatsapp_mock"] is False
    assert saved["has_access_token"] is True
    assert "whatsapp_access_token" not in saved

    token_row = db_session.query(SystemSetting).filter(SystemSetting.key == "whatsapp_access_token").first()
    assert token_row is not None
    assert token_row.is_encrypted is True
    assert "EAAG-super-secret-token" not in token_row.value
    assert decrypt_secret(token_row.value) == "EAAG-super-secret-token"

    # 5. Updating another field with blank token preserves existing encrypted token
    res_update = client.post(
        "/api/v1/admin/settings/whatsapp",
        json={
            "otp_channel": "whatsapp",
            "whatsapp_api_url": "https://graph.facebook.com",
            "whatsapp_api_version": "v22.0",
            "whatsapp_phone_number_id": "555666777",
            "whatsapp_access_token": "",
            "whatsapp_otp_template_name": "tradecall_login_otp",
            "whatsapp_otp_template_lang": "en",
            "whatsapp_otp_template_copy_code_button": False,
            "whatsapp_default_country_code": "91",
            "whatsapp_mock": False,
        },
    )
    assert res_update.status_code == 200
    assert res_update.json()["data"]["has_access_token"] is True
    assert whatsapp_service.get_active_config(db_session)["access_token"] == "EAAG-super-secret-token"

    # 6. Live DB config overrides env (env OTP_CHANNEL is still "email", WHATSAPP_MOCK is True)
    calls = []

    class FakeResp:
        status_code = 200
        text = '{"messages":[{"id":"wamid.admin"}]}'

    def fake_post(url, json, headers, timeout):
        calls.append((url, json, headers))
        return FakeResp()

    monkeypatch.setattr(ws.httpx, "post", fake_post)
    r_send = client.post(
        "/api/v1/auth/send-otp",
        json={"email": "adminoverride@example.com", "phone": "9876512345", "action": "register"},
    )
    assert r_send.status_code == 200
    assert r_send.json()["message"] == "OTP sent to your WhatsApp. Valid for 10 minutes."
    assert len(calls) == 1
    assert calls[0][0] == "https://graph.facebook.com/v22.0/555666777/messages"
    assert calls[0][2]["Authorization"] == "Bearer EAAG-super-secret-token"
    assert calls[0][1]["template"]["name"] == "tradecall_login_otp"
    assert len(calls[0][1]["template"]["components"]) == 1  # copy_code_button=False respected

    # 7. Admin test endpoint rejects invalid phone and succeeds on valid phone
    assert client.post("/api/v1/admin/settings/whatsapp/test", json={"test_phone": "123"}).status_code == 400
    res_test = client.post("/api/v1/admin/settings/whatsapp/test", json={"test_phone": "9876512345"})
    assert res_test.status_code == 200
    assert "919876512345" in res_test.json()["message"]
    assert len(calls) == 2

