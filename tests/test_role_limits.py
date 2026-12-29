import pytest
from app.db.models.role_limit import RoleLimit
from app.db.models.listing import Listing


def test_role_limits_flow_and_enforcement(client, admin_user, test_user, db_session):
    # 1. Non-admin blocked from admin role-limits endpoint
    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})
    res_unauth = client.get("/api/v1/admin/role-limits")
    assert res_unauth.status_code == 403

    # 2. Admin login & get role limits
    client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"})
    res_get = client.get("/api/v1/admin/role-limits")
    assert res_get.status_code == 200
    roles = [item["role"] for item in res_get.json()["data"]]
    assert "Owner" in roles
    assert "Agent" in roles
    assert "Builder" in roles

    # 3. Admin configures Owner limit to exactly 2
    res_save = client.post("/api/v1/admin/role-limits", json={
        "limits": {
            "Owner": 2,
            "Agent": 10,
            "Builder": 50
        }
    })
    assert res_save.status_code == 200

    # Verify updated
    res_get2 = client.get("/api/v1/admin/role-limits")
    owner_limit = next(item["max_listings"] for item in res_get2.json()["data"] if item["role"] == "Owner")
    assert owner_limit == 2

    # 4. User with role Owner logs in
    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})

    # Post Listing 1 (Allowed)
    res_l1 = client.post("/api/v1/listings", data={
        "title": "First Property Owner Listing",
        "location": "Palwal",
        "price": 2500000,
        "owner_name": "Test Owner",
        "owner_role": "Owner"
    })
    assert res_l1.status_code == 200

    # Post Listing 2 (Allowed)
    res_l2 = client.post("/api/v1/listings", data={
        "title": "Second Property Owner Listing",
        "location": "Palwal",
        "price": 3500000,
        "owner_name": "Test Owner",
        "owner_role": "Owner"
    })
    assert res_l2.status_code == 200

    # Post Listing 3 (Exceeds limit of 2 -> MUST BE REJECTED)
    res_l3 = client.post("/api/v1/listings", data={
        "title": "Third Property Owner Listing",
        "location": "Palwal",
        "price": 4500000,
        "owner_name": "Test Owner",
        "owner_role": "Owner"
    })
    assert res_l3.status_code == 400
    assert "maximum listing limit (2)" in res_l3.json()["detail"]

    # 5. Admin user posting listings is exempt from role limits
    client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"})
    res_admin_l = client.post("/api/v1/listings", data={
        "title": "Admin Created Listing Unlimited",
        "location": "Gurugram",
        "price": 9900000,
        "owner_name": "Admin",
        "owner_role": "Admin"
    })
    assert res_admin_l.status_code == 200


def test_active_builder_can_post_after_admin_raises_role_limit(client, admin_user, test_user, db_session):
    from datetime import datetime, timedelta, timezone
    from app.db.models.plan import Plan

    plan = Plan(name="Builder Plan", price=1000, listing_limit=10, leads_count=10,
                duration_days=30, status="active")
    db_session.add(plan)
    db_session.flush()
    test_user.role = "Builder"
    test_user.plan_id = plan.id
    test_user.listing_limit = 11
    test_user.plan_expires_at = datetime.now(timezone.utc) + timedelta(days=20)
    db_session.add(RoleLimit(role="Builder", max_listings=10))
    db_session.add_all([
        Listing(user_id=test_user.id, title=f"Builder property {i}", location="Palwal",
                price=2500000, owner_name="Builder", owner_role="Builder", status="approved")
        for i in range(11)
    ])
    db_session.commit()

    payload = {"title": "New builder property", "location": "Palwal",
               "price": 2500000, "owner_name": "Builder", "owner_role": "Builder"}
    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})
    blocked = client.post("/api/v1/listings", data=payload)
    assert blocked.status_code == 400
    assert "maximum listing limit (11)" in blocked.json()["detail"]

    assert client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"}).status_code == 200
    assert client.post("/api/v1/admin/role-limits", json={"limits": {"Builder": 12}}).status_code == 200
    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})
    assert client.post("/api/v1/listings", data=payload).status_code == 200
    blocked = client.post("/api/v1/listings", data=payload)
    assert blocked.status_code == 400
    assert "maximum listing limit (12)" in blocked.json()["detail"]
    # No rewrite of paid entitlement or user records is needed.
    db_session.refresh(test_user)
    assert test_user.listing_limit == 11

    # A raised catalog plan allowance is also reflected for active subscribers.
    client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"})
    assert client.put(f"/api/v1/plans/{plan.id}", json={"listing_limit": 13}).status_code == 200
    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})
    assert client.post("/api/v1/listings", data=payload).status_code == 200
    blocked = client.post("/api/v1/listings", data=payload)
    assert blocked.status_code == 400
    assert "maximum listing limit (13)" in blocked.json()["detail"]


def test_expired_plan_uses_role_limit_and_ignores_soft_deleted_listings(client, test_user, db_session):
    from datetime import datetime, timedelta, timezone
    from app.db.models.plan import Plan

    plan = Plan(name="Former plan", price=1000, listing_limit=20, leads_count=20,
                duration_days=30, status="active")
    db_session.add(plan)
    db_session.flush()
    test_user.plan_id = plan.id
    test_user.listing_limit = 21
    test_user.plan_expires_at = datetime.now(timezone.utc) - timedelta(days=1)
    db_session.add(RoleLimit(role="Owner", max_listings=1))
    db_session.add(Listing(user_id=test_user.id, title="Removed property", location="Palwal",
                           price=2500000, owner_name="Owner", status="approved", is_deleted=True))
    db_session.commit()

    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})
    payload = {"title": "New property", "location": "Palwal", "price": 2500000,
               "owner_name": "Owner", "owner_role": "Owner"}
    assert client.post("/api/v1/listings", data=payload).status_code == 200
    blocked = client.post("/api/v1/listings", data=payload)
    assert blocked.status_code == 400
    assert "maximum listing limit (1)" in blocked.json()["detail"]
