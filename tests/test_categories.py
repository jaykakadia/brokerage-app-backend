def test_categories_flow(client, admin_user, test_user):
    # 1. Public categories endpoint (seeds defaults if empty)
    cats_res = client.get("/api/v1/categories")
    assert cats_res.status_code == 200
    assert len(cats_res.json()["data"]) >= 1

    # 2. Non-admin forbidden
    client.post("/api/v1/auth/login", json={"email": test_user.email, "password": "password123"})
    forbidden_res = client.post("/api/v1/categories", json={
        "name": "Warehouse & Logistics",
        "description": "Industrial spaces"
    })
    assert forbidden_res.status_code == 403

    # 3. Admin create category
    client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"})
    create_res = client.post("/api/v1/categories", json={
        "name": "Warehouse & Logistics",
        "description": "Industrial spaces"
    })
    assert create_res.status_code == 200
    cat_id = create_res.json()["data"]["id"]

    # 4. Detail view
    detail_res = client.get(f"/api/v1/categories/{cat_id}")
    assert detail_res.status_code == 200
    assert detail_res.json()["data"]["name"] == "Warehouse & Logistics"

    # 5. Delete category
    del_res = client.delete(f"/api/v1/categories/{cat_id}")
    assert del_res.status_code == 200


def test_category_listing_counts_from_business_form_data(client, admin_user, test_user, db_session):
    from app.db.models.listing import Listing

    client.post("/api/v1/auth/login", json={"email": admin_user.email, "password": "adminpass123"})
    c1 = client.post("/api/v1/categories", json={"name": "Real Estate Agent"}).json()["data"]["id"]
    c2 = client.post("/api/v1/categories", json={"name": "Metal Doors, Windows & Frames"}).json()["data"]["id"]
    c3 = client.post("/api/v1/categories", json={"name": "Architects"}).json()["data"]["id"]

    db_session.add_all([
        # selectedCategories with duplicate entry + comma-containing category name
        Listing(
            user_id=test_user.id, title="Biz 1", location="Palwal", price=0,
            owner_name="A", status="approved",
            form_data={
                "kind": "business",
                "selectedCategories": [
                    {"id": str(c1), "name": "Real Estate Agent"},
                    {"id": str(c1), "name": "real estate  agent"},
                    {"id": str(c2), "name": "Metal Doors, Windows & Frames"},
                ],
                "categoryName": "Real Estate Agent, Metal Doors, Windows & Frames",
            },
        ),
        # categoryName fallback only
        Listing(
            user_id=test_user.id, title="Biz 2", location="Palwal", price=0,
            owner_name="B", status="approved",
            form_data={"kind": "business", "categoryName": "Real Estate Agent, Architects"},
        ),
        # legacy category fallback
        Listing(
            user_id=test_user.id, title="Biz 3", location="Palwal", price=0,
            owner_name="C", status="approved",
            form_data={"category": "Architects"},
        ),
        # deleted & soft-deleted must NOT count
        Listing(
            user_id=test_user.id, title="Deleted Biz", location="Palwal", price=0,
            owner_name="D", status="deleted",
            form_data={"selectedCategories": [{"id": str(c1), "name": "Real Estate Agent"}]},
        ),
        Listing(
            user_id=test_user.id, title="Soft Deleted Biz", location="Palwal", price=0,
            owner_name="E", status="approved", is_deleted=True,
            form_data={"selectedCategories": [{"id": str(c1), "name": "Real Estate Agent"}]},
        ),
        # property listing with no category must NOT count
        Listing(
            user_id=test_user.id, title="Plot 1", location="Palwal", price=1000000,
            owner_name="F", status="approved",
            form_data={"kind": "property", "propType": "plot"},
        ),
    ])
    db_session.commit()

    by_id = {c["id"]: c["total_listings"] for c in client.get("/api/v1/categories").json()["data"]}
    assert by_id[c1] == 2  # Biz 1 (deduped) + Biz 2
    assert by_id[c2] == 1  # Biz 1 (comma preserved via selectedCategories)
    assert by_id[c3] == 2  # Biz 2 (categoryName) + Biz 3 (legacy category)
