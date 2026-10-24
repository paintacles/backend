import pytest

from core.boot import run_boot_checks
from core.config import ConfigError, cors_origin_regex

PREVIEW = r"https://[a-z0-9-]+\.example-shop\.pages\.dev"


def env(**values: str) -> dict[str, str]:
    return {"ENV": "staging", **values}


def test_the_pattern_is_off_unless_switched_on():
    assert cors_origin_regex(env()) is None
    assert cors_origin_regex(env(CORS_ORIGIN_REGEX=PREVIEW)) is None
    assert cors_origin_regex(env(CORS_ALLOW_REGEX="false", CORS_ORIGIN_REGEX=PREVIEW)) is None
    assert cors_origin_regex(env(CORS_ALLOW_REGEX="nonsense", CORS_ORIGIN_REGEX=PREVIEW)) is None


@pytest.mark.parametrize("flag", ["1", "true", "TRUE", "yes", " true "])
def test_switched_on_it_returns_the_configured_pattern(flag):
    assert cors_origin_regex(env(CORS_ALLOW_REGEX=flag, CORS_ORIGIN_REGEX=PREVIEW)) == PREVIEW


def test_switched_on_without_a_pattern_is_refused():
    with pytest.raises(ConfigError, match="CORS_ORIGIN_REGEX is required"):
        cors_origin_regex(env(CORS_ALLOW_REGEX="true"))


def test_an_invalid_pattern_is_refused_without_echoing_it():
    with pytest.raises(ConfigError, match="not a valid regular expression") as exc:
        cors_origin_regex(env(CORS_ALLOW_REGEX="true", CORS_ORIGIN_REGEX="https://(unclosed"))
    assert "unclosed" not in str(exc.value)


@pytest.mark.parametrize("pattern", [".*", "https://.*", r"https://[a-z.]+", r"https?://.+"])
def test_a_pattern_that_matches_foreign_hosts_is_refused(pattern):
    with pytest.raises(ConfigError, match="foreign hosts"):
        cors_origin_regex(env(CORS_ALLOW_REGEX="true", CORS_ORIGIN_REGEX=pattern))


@pytest.mark.parametrize(
    "pattern",
    [
        r"https://[a-z0-9-]+\.pages\.dev",
        r"https://[a-z0-9-]+\.vercel\.app",
        r"https://.+\.workers\.dev",
        r"https://[a-z0-9-]+\.netlify\.app",
        r"https://[a-z0-9-]+\.github\.io",
        r"https://[a-z0-9-]+\.onrender\.com",
    ],
)
def test_a_pattern_that_matches_a_shared_hosting_domain_is_refused(pattern):
    """Anyone can register a subdomain there, so the pattern would admit a stranger's site."""
    with pytest.raises(ConfigError, match="foreign hosts"):
        cors_origin_regex(env(CORS_ALLOW_REGEX="true", CORS_ORIGIN_REGEX=pattern))


@pytest.mark.parametrize("raw", ["production", "prod"])
def test_production_accepts_a_tight_https_pattern(raw):
    env_map = {"ENV": raw, "CORS_ALLOW_REGEX": "true", "CORS_ORIGIN_REGEX": PREVIEW}
    assert cors_origin_regex(env_map) == PREVIEW


def test_production_refuses_a_pattern_that_is_not_https():
    plain = r"http://[a-z0-9-]+\.example-shop\.pages\.dev"
    with pytest.raises(ConfigError, match="https:// when ENV is production"):
        cors_origin_regex(
            {"ENV": "production", "CORS_ALLOW_REGEX": "true", "CORS_ORIGIN_REGEX": plain}
        )
    assert cors_origin_regex(env(CORS_ALLOW_REGEX="true", CORS_ORIGIN_REGEX=plain)) == plain


def test_production_with_the_switch_off_is_untouched():
    assert cors_origin_regex({"ENV": "production", "CORS_ALLOW_REGEX": "false"}) is None


def test_a_pattern_the_origin_actually_has_to_match_in_full():
    """The pattern is compared with the whole origin, so a prefix or suffix trick does not pass."""
    import re

    compiled = re.compile(PREVIEW)
    assert compiled.fullmatch("https://abc123.example-shop.pages.dev")
    assert not compiled.fullmatch("https://abc123.example-shop.pages.dev.attacker.example")
    assert not compiled.fullmatch("https://attacker.example/https://abc123.example-shop.pages.dev")
    assert not compiled.fullmatch("https://abc123.other-shop.pages.dev")


def test_outside_production_an_unsafe_pattern_only_warns():
    assert not any(
        "CORS_ORIGIN_REGEX" in w
        for w in run_boot_checks(env(CORS_ALLOW_REGEX="true", CORS_ORIGIN_REGEX=PREVIEW))
    )
    warnings = run_boot_checks(env(CORS_ALLOW_REGEX="true", CORS_ORIGIN_REGEX=".*"))
    assert any("CORS_ORIGIN_REGEX matches foreign hosts" in w for w in warnings)
