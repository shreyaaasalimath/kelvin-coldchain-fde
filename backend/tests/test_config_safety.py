"""Startup refuses dev defaults outside dev."""
import pytest

from kelvin.config import Settings

SAFE = {"jwt_secret": "x" * 40, "webhook_hmac_secret": "y" * 40, "allow_dev_login": False}


def test_dev_allows_defaults():
    Settings(env="dev").assert_safe_for_env()


@pytest.mark.parametrize("env", ["staging", "prod"])
def test_non_dev_with_real_secrets_starts(env):
    Settings(env=env, **SAFE).assert_safe_for_env()


@pytest.mark.parametrize("env", ["staging", "prod"])
@pytest.mark.parametrize("override,needle", [
    ({"jwt_secret": "dev-only-change-me-0123456789abcdef"}, "JWT"),
    ({"webhook_hmac_secret": "dev-webhook-secret"}, "webhook"),
    ({"allow_dev_login": True}, "dev login"),
])
def test_non_dev_refuses_each_dev_default(env, override, needle):
    with pytest.raises(RuntimeError, match=needle):
        Settings(env=env, **{**SAFE, **override}).assert_safe_for_env()


def test_oidc_replaces_the_jwt_secret():
    Settings(env="prod", **{**SAFE, "jwt_secret": "dev-only-change-me-0123456789abcdef"},
             jwks_url="https://idp.example/jwks").assert_safe_for_env()
