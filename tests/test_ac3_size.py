"""AC3：种子数据下响应体小于 50KB，且不含 base64 / html 片段。"""

from __future__ import annotations

import json
import re

LIMIT = 50 * 1024


def test_seed_response_under_limit(client):
    response = client.get("/api/site/home")

    assert response.status_code == 200
    assert len(response.content) < LIMIT


def test_serialized_json_length_under_limit(client):
    body = client.get("/api/site/home").json()
    serialized = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    assert len(serialized) < LIMIT


def test_no_base64_or_html_payload(client):
    text = client.get("/api/site/home").text

    assert "base64" not in text.lower()
    assert re.search(r"<div|<script|<img", text) is None


def test_images_only_carry_url_and_dimensions(client):
    body = client.get("/api/site/home").json()
    images = [
        card["image"]
        for section in body["data"]["sections"]
        for card in (section["value"] or [])
        if isinstance(card, dict) and card.get("image")
    ]

    assert images
    for image in images:
        assert set(image) == {"url", "width", "height"}
        assert isinstance(image["width"], int) and isinstance(image["height"], int)


def test_summaries_are_truncated(client):
    body = client.get("/api/site/home").json()
    summaries = [
        card["summary"]
        for section in body["data"]["sections"]
        for card in (section["value"] or [])
        if isinstance(card, dict) and "summary" in card
    ]

    assert summaries
    assert all(len(item) <= 120 for item in summaries)


def test_trimming_keeps_body_under_limit(client):
    container = client.app.state.container
    from app.services import home_service

    with container.session_factory() as session:
        payload = home_service.assemble(
            session,
            org_id="org-demo-hub",
            site_id="site-demo-hub",
            activity_provider=container.activity_provider,
        )
        before = len(payload.to_json_bytes())
        fitted = home_service.fit_to_budget(payload, 4096)
        after = len(fitted.to_json_bytes())

    assert after <= 4096
    assert after < before
    assert fitted.trimmed
