from uuid import uuid4

from tests.helpers import TEST_PASSWORD, auth, count, user


def register(api, name):
    return api.post("/auth/register", json={
        "username": name, "email": f"{name}@example.test", "password": TEST_PASSWORD,
    })


def admin_login(api, db):
    user(db, "test_admin", "admin")
    return auth(api, "test_admin")


def new_film(api, headers, **changes):
    body = {"title": "Море звёзд", "release_year": 2025, "duration_minutes": 100, **changes}
    return api.post("/movies", headers=headers, json=body)


def test_account_crud_and_disable(api, db):
    admin = admin_login(api, db)
    created = register(api, "my_profile")
    assert created.status_code == 201 and "password_hash" not in created.json()
    assert register(api, "my_profile").status_code == 409
    profile_headers = auth(api, "my_profile")
    assert api.get("/me", headers=profile_headers).json()["username"] == "my_profile"
    changed = api.patch("/me", headers=profile_headers, json={"email": "second@example.test"})
    assert changed.json()["email"] == "second@example.test"
    assert api.get("/admin/users", headers=profile_headers).status_code == 403
    account_id = created.json()["user_id"]
    accounts = api.get("/admin/users", headers=admin, params={"username": "my_", "active": True})
    assert [row["user_id"] for row in accounts.json()["items"]] == [account_id]
    assert api.patch(f"/admin/users/{account_id}/status", headers=admin, json={"is_active": False}).status_code == 200
    assert api.get("/me", headers=profile_headers).status_code == 401
    assert api.patch(f"/admin/users/{account_id}/status", headers=admin, json={"is_active": True}).status_code == 200
    assert api.delete("/me", headers=profile_headers).status_code == 204
    assert api.get("/me", headers=profile_headers).status_code == 401
    assert api.post("/auth/register", json={
        "username": "new_user", "email": "incomplete", "password": "private",
    }).status_code == 422
    assert "private" not in api.post("/auth/register", json={
        "username": "new_user", "email": "incomplete", "password": "private",
    }).text


def test_catalog_crud_pagination_and_atomic_genres(api, db):
    admin = admin_login(api, db)
    genres = api.post("/genres", headers=admin, json={"name": "Драма"})
    assert genres.status_code == 201, genres.text
    genre_id = genres.json()["genre_id"]
    assert new_film(api, admin, genre_ids=[123456]).status_code == 409
    assert count(db, "movies") == 0
    one = new_film(api, admin, genre_ids=[genre_id])
    assert one.status_code == 201, one.text
    assert api.get(f"/genres/{genre_id}").json()["name"] == "Драма"
    assert api.put(f"/genres/{genre_id}", headers=admin, json={"name": "Детектив"}).status_code == 200
    two = new_film(api, admin, title="Другая звезда", genre_ids=[genre_id], release_year=2024)
    assert two.status_code == 201, two.text
    items = api.get("/movies", params={"genre_id": genre_id, "sort": "newest", "limit": 1, "offset": 1})
    assert items.status_code == 200, items.text
    assert items.json()["items"][0]["movie_id"] == two.json()["movie_id"]
    assert items.json()["items"][0]["genres"] == ["Детектив"]
    movie_id = one.json()["movie_id"]
    invalid = api.put(f"/movies/{movie_id}", headers=admin, json={
        "title": "Новое название", "release_year": 2025, "duration_minutes": 110, "genre_ids": [87654],
    })
    assert invalid.status_code == 409
    assert api.get(f"/movies/{movie_id}").json()["title"] == "Море звёзд"
    assert api.put(f"/movies/{movie_id}", headers=admin, json={
        "title": "Новое название", "release_year": 2025, "duration_minutes": 110, "is_active": False,
    }).status_code == 200
    assert api.get(f"/movies/{movie_id}").status_code == 404
    assert len(api.get("/admin/movies", headers=admin).json()["items"]) == 2
    assert api.delete(f"/movies/{movie_id}", headers=admin).status_code == 204
    assert api.delete(f"/genres/{genre_id}", headers=admin).status_code == 409
    assert api.delete(f"/movies/{two.json()['movie_id']}", headers=admin).status_code == 204
    assert api.delete(f"/genres/{genre_id}", headers=admin).status_code == 204


def test_full_viewer_workflow_and_errors(api, db):
    admin = admin_login(api, db)
    assert register(api, "viewer_one").status_code == 201
    assert register(api, "viewer_two").status_code == 201
    viewer, other = auth(api, "viewer_one"), auth(api, "viewer_two")
    film = new_film(api, admin).json()["movie_id"]
    assert api.post("/watches", headers=viewer, json={"movie_id": film}).status_code == 403
    response = api.post("/plans", headers=admin, json={
        "name": "Премьера", "duration_days": 30, "max_quality": "4K", "amount": "499.90",
    })
    assert response.status_code == 201, response.text
    plan_id = response.json()["plan_id"]
    assert response.json()["amount"] == "499.90"
    assert api.get("/plans", params={"quality": "4K", "sort": "price"}).json()["items"][0]["plan_id"] == plan_id
    purchase = {"plan_id": plan_id, "request_key": str(uuid4())}
    response = api.post("/subscriptions", headers=viewer, json=purchase)
    assert response.status_code == 200, response.text
    assert response.json()["amount"] == "499.90"
    replay = api.post("/subscriptions", headers=viewer, json=purchase)
    assert replay.json() == response.json()
    conflict = api.post("/subscriptions", headers=viewer, json={**purchase, "request_key": str(uuid4())})
    assert conflict.status_code == 409 and conflict.json()["code"] == "P1001"

    next_price = api.post(f"/plans/{plan_id}/prices", headers=admin, json={"amount": "710.00"})
    assert next_price.status_code == 201, next_price.text
    assert api.get(f"/plans/{plan_id}").json()["amount"] == "710.00"
    assert len(api.get(f"/admin/plans/{plan_id}/prices", headers=admin).json()["items"]) == 2
    renewed = api.post("/subscriptions", headers=viewer,
                       json={**purchase, "request_key": str(uuid4()), "renew": True})
    assert renewed.status_code == 200 and renewed.json()["amount"] == "710.00"
    assert api.get("/subscriptions", headers=viewer, params={"state": "scheduled"}).json()["items"][0][
        "subscription_id"] == renewed.json()["subscription_id"]
    assert api.delete(f"/plans/{plan_id}", headers=admin).status_code == 409

    started = api.post("/watches", headers=viewer, json={"movie_id": film})
    assert started.status_code == 201, started.text
    watch_id = started.json()["watch_id"]
    invalid = api.patch(f"/watches/{watch_id}/progress", headers=viewer, json={"progress_minutes": 101})
    assert invalid.status_code == 422
    assert api.patch(f"/watches/{watch_id}/progress", headers=other,
                     json={"progress_minutes": 40}).status_code == 404
    progress = api.patch(f"/watches/{watch_id}/progress", headers=viewer, json={"progress_minutes": 40})
    assert progress.status_code == 200 and progress.json()["progress_minutes"] == 40
    late = api.patch(f"/watches/{watch_id}/progress", headers=viewer, json={"progress_minutes": 20})
    assert late.json()["progress_minutes"] == 40

    review = api.post(f"/watches/{watch_id}/review", headers=viewer, json={"rating": 9, "review_text": "Отзыв"})
    assert review.status_code == 201, review.text
    review_id = review.json()["review_id"]
    assert api.post(f"/watches/{watch_id}/review", headers=viewer, json={"rating": 6}).status_code == 409
    assert api.get(f"/reviews/{review_id}", headers=other).status_code == 404
    assert api.get(f"/reviews/{review_id}", headers=viewer).json()["rating"] == 9
    assert api.put(f"/reviews/{review_id}", headers=viewer, json={"rating": 8}).json()["rating"] == 8
    assert api.get("/watches", headers=viewer, params={"sort": "oldest"}).json()["items"][0]["rating"] == 8
    assert api.delete(f"/reviews/{review_id}", headers=viewer).status_code == 204
    assert api.get(f"/watches/{watch_id}", headers=viewer).json()["progress_minutes"] == 100
    assert api.delete("/me", headers=viewer).status_code == 409
    assert api.delete(f"/movies/{film}", headers=admin).status_code == 409


def test_report_routes_and_openapi(api, db):
    admin = admin_login(api, db)
    assert api.get("/health").json() == {"status": "ok"}
    assert "get" in api.get("/openapi.json").json()["paths"]["/admin/reports/genre-monthly"]
    from_time = "2026-01-01T00:00:00+03:00"
    to_time = "2026-02-01T00:00:00+03:00"
    monthly = {"start": "2026-01-01", "end": "2026-02-01"}
    for endpoint, params in (
        ("unwatched", {"from_time": from_time, "to_time": to_time}),
        ("engaged-viewers", {"from_time": from_time, "to_time": to_time}),
        ("review-scores", {}), ("genre-ranking", {}),
        ("genre-monthly", monthly), ("subscription-revenue", monthly), ("genre-snapshot", monthly),
    ):
        response = api.get(f"/admin/reports/{endpoint}", headers=admin, params=params)
        assert response.status_code == 200, response.text
        assert response.json()["items"] == []

    assert api.get("/admin/reports/genre-snapshot", headers=admin, params=monthly).json()["refreshed_at"]
    assert api.get("/admin/audit", headers=admin).json()["items"] == []
    assert api.get("/admin/reports/genre-monthly", headers=admin,
                   params={**monthly, "start": "2026-01-12"}).status_code == 422
