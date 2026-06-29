"""Unit tests for linkedin_client helpers."""


from ssp_linkedin.client import (
    LinkedInAuthError,
    LinkedInRateLimitError,
    build_oauth_authorize_url,
    classify_http_error,
)


def test_build_oauth_authorize_url() -> None:
    url = build_oauth_authorize_url(
        client_id="abc",
        redirect_uri="https://oauth.pstmn.io/v1/callback",
    )
    assert "client_id=abc" in url
    assert "r_ads" in url
    assert "r_ads_reporting" in url


def test_classify_http_error() -> None:
    err = classify_http_error(401, '{"message":"invalid token"}')
    assert isinstance(err, LinkedInAuthError)
    err429 = classify_http_error(429, "too many")
    assert isinstance(err429, LinkedInRateLimitError)
