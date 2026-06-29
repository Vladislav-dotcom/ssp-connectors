"""Unit tests: vk_ads_client helpers."""

from ssp_vk_ads.client import (
    VkAdsAuthError,
    VkAdsRateLimitError,
    build_oauth_authorize_url,
    classify_http_error,
)


def test_build_oauth_authorize_url() -> None:
    url = build_oauth_authorize_url(
        client_id="123",
        redirect_uri="https://localhost/callback",
        state="test",
    )
    assert "oauth2/authorize" in url
    assert "client_id=123" in url
    assert "scope=read_ads" in url
    assert "redirect_uri=" in url


def test_classify_auth_error() -> None:
    err = classify_http_error(401, '{"code": "expired_token", "message": "expired"}')
    assert isinstance(err, VkAdsAuthError)
    assert err.error_code == "expired_token"


def test_classify_rate_limit() -> None:
    err = classify_http_error(429, '{"error": {"code": "limit"}}')
    assert isinstance(err, VkAdsRateLimitError)
