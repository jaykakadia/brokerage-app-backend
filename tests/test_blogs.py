import pytest


def test_blogs_system_and_lifecycle(client, admin_user, test_user):
    # 1. Non-admin blocked from admin blog endpoints
    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})
    res_unauth = client.post("/api/v1/blogs/admin", json={
        "title": "Unauthorized Blog",
        "content": "Should fail"
    })
    assert res_unauth.status_code == 403

    # 2. Admin login & create published blog
    client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"})
    res_b1 = client.post("/api/v1/blogs/admin", json={
        "title": "Property Prices in Palwal 2025: Complete Guide",
        "category": "market",
        "content": "Comprehensive guide to real estate in Haryana NCR.",
        "permalink": "property-prices-palwal-2025",
        "tags": "palwal, real estate, investment",
        "status": "published",
        "author": "TradeCall Research Team"
    })
    assert res_b1.status_code == 200
    blog1 = res_b1.json()["data"]
    assert blog1["permalink"] == "property-prices-palwal-2025"
    blog1_id = blog1["id"]

    # 3. Admin create draft blog
    res_b2 = client.post("/api/v1/blogs/admin", json={
        "title": "Secret Upcoming Projects in Gurugram",
        "category": "investment",
        "content": "Internal draft not ready for public viewing.",
        "status": "draft"
    })
    assert res_b2.status_code == 200
    blog2 = res_b2.json()["data"]
    blog2_id = blog2["id"]

    # 4. Public blog list: ONLY published blogs must be visible
    client.post("/api/v1/auth/logout")
    res_pub = client.get("/api/v1/blogs")
    assert res_pub.status_code == 200
    pub_ids = [b["id"] for b in res_pub.json()["data"]]
    assert blog1_id in pub_ids
    assert blog2_id not in pub_ids  # Draft must not leak to public

    # 5. Public lookup by slug and by id
    res_slug = client.get("/api/v1/blogs/detail/property-prices-palwal-2025")
    assert res_slug.status_code == 200
    assert res_slug.json()["data"]["id"] == blog1_id

    res_id = client.get(f"/api/v1/blogs/detail/{blog1_id}")
    assert res_id.status_code == 200
    assert res_id.json()["data"]["permalink"] == "property-prices-palwal-2025"

    # Category filter
    res_cat = client.get("/api/v1/blogs?category=market")
    assert res_cat.status_code == 200
    assert len(res_cat.json()["data"]) >= 1

    # 6. Admin edit blog (publish draft)
    client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"})
    res_edit = client.post(f"/api/v1/blogs/admin?blog_id={blog2_id}", json={
        "title": "Secret Upcoming Projects in Gurugram (Now Published)",
        "category": "investment",
        "content": "Now ready for buyers.",
        "status": "published"
    })
    assert res_edit.status_code == 200
    assert res_edit.json()["data"]["status"] == "published"

    # 7. Admin delete blog
    res_del = client.delete(f"/api/v1/blogs/admin/{blog2_id}")
    assert res_del.status_code == 200
    assert res_del.json()["status"] == "success"


def test_blog_media_uploads(client, admin_user, test_user):
    import io
    from PIL import Image

    # Build a valid tiny PNG image
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), color=(12, 98, 83)).save(buf, format="PNG")
    valid_png = buf.getvalue()
    valid_mp4 = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom"
    valid_webm = b"\x1a\x45\xdf\xa3\x01\x00\x00\x00\x00\x00\x00\x10"

    # Non-admin blocked
    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})
    assert client.post(
        "/api/v1/blogs/admin/upload-image",
        files={"file": ("a.png", valid_png, "image/png")},
    ).status_code == 403
    assert client.post(
        "/api/v1/blogs/admin/upload-video",
        files={"file": ("a.mp4", valid_mp4, "video/mp4")},
    ).status_code == 403

    # Admin uploads
    client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"})

    img_res = client.post(
        "/api/v1/blogs/admin/upload-image",
        files={"file": ("a.png", valid_png, "image/png")},
    )
    assert img_res.status_code == 200
    img_url = img_res.json()["data"]["url"]
    assert img_url.startswith("/uploads/blogs/")

    # Invalid image magic bytes rejected
    assert client.post(
        "/api/v1/blogs/admin/upload-image",
        files={"file": ("fake.png", b"not-an-image-at-all", "image/png")},
    ).status_code == 400

    # Valid MP4 & WebM
    mp4_res = client.post(
        "/api/v1/blogs/admin/upload-video",
        files={"file": ("clip.mp4", valid_mp4, "video/mp4")},
    )
    assert mp4_res.status_code == 200
    assert mp4_res.json()["data"]["url"].startswith("/uploads/blogs/videos/")
    assert mp4_res.json()["data"]["url"].endswith(".mp4")

    webm_res = client.post(
        "/api/v1/blogs/admin/upload-video",
        files={"file": ("clip.webm", valid_webm, "video/webm")},
    )
    assert webm_res.status_code == 200
    assert webm_res.json()["data"]["url"].endswith(".webm")

    # Reject bad extension, bad magic bytes, empty file
    assert client.post(
        "/api/v1/blogs/admin/upload-video",
        files={"file": ("clip.avi", valid_mp4, "video/avi")},
    ).status_code == 400
    assert client.post(
        "/api/v1/blogs/admin/upload-video",
        files={"file": ("fake.mp4", b"not-a-video-file", "video/mp4")},
    ).status_code == 400
    assert client.post(
        "/api/v1/blogs/admin/upload-video",
        files={"file": ("empty.mp4", b"", "video/mp4")},
    ).status_code == 400

    # Reject > 10 MB video
    assert client.post(
        "/api/v1/blogs/admin/upload-video",
        files={"file": ("huge.mp4", valid_mp4 + b"\x00" * (10 * 1024 * 1024), "video/mp4")},
    ).status_code == 400
