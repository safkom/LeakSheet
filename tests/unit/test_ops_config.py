
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
NGINX = (ROOT / "web" / "nginx.conf").read_text()
COMPOSE = (ROOT / "ops" / "casaos" / "leaksheet.yml").read_text()
DEPLOY = (ROOT / "ops" / "deploy.sh").read_text()


def test_nginx_re_resolves_the_api_upstream():
    assert "resolver 127.0.0.11" in NGINX
    assert "proxy_pass $" in NGINX
    assert "proxy_pass http://api" not in NGINX


def test_nginx_never_sends_a_decoded_uri_upstream():
    block = NGINX.split("location /api/", 1)[1].split("}", 1)[0]
    code = "\n".join(line for line in block.splitlines() if not line.strip().startswith("#"))
    assert "$uri" not in code
    assert "rewrite" not in code
    assert "proxy_pass $api_upstream$api_uri;" in code
    assert "$request_uri" in NGINX


def test_nginx_trusts_forwarded_for_only_from_the_tunnel_side():
    assert "geo $remote_addr $from_tunnel" in NGINX
    assert "proxy_set_header X-Forwarded-For $leak_xff;" in NGINX
    assert "$proxy_add_x_forwarded_for" in NGINX
    assert "X-Forwarded-For $proxy_add_x_forwarded_for;" not in NGINX


def test_api_gets_a_grace_period_longer_than_gunicorns():
    assert "stop_grace_period: 35s" in COMPOSE


def test_web_restarts_with_api():
    assert "restart: true" in COMPOSE


def test_deploy_recreates_web():
    assert "--force-recreate" in DEPLOY
    assert "web" in DEPLOY.split("--force-recreate", 1)[1].splitlines()[0]


@pytest.mark.parametrize(("rate", "hops", "ok"), [
    ("60", "", False),
    ("60", "2", True),
    ("", "", True),
    ("", "2", True),
])
def test_deploy_refuses_a_rate_limit_without_trusted_hops(rate, hops, ok):
    done = subprocess.run(
        ["sh", str(ROOT / "ops" / "check-env.sh")],
        env={"LEAKSHEET_RATE_LIMIT_PER_MIN": rate, "LEAKSHEET_TRUSTED_PROXY_HOPS": hops, "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True,
    )
    assert (done.returncode == 0) is ok
    if not ok:
        assert "LEAKSHEET_TRUSTED_PROXY_HOPS" in done.stderr


def test_web_is_published_on_ipv4_only():
    web = COMPOSE.split("  web:", 1)[1]
    assert 'host_ip: "0.0.0.0"' in web.split("networks:", 1)[0]


def test_the_deploy_bakes_the_commit_into_the_api_image():
    build = (ROOT / "docker-compose.yml").read_text().split("  web:", 1)[0]
    assert 'LEAKSHEET_COMMIT: "${LEAKSHEET_COMMIT:-dev}"' in build
    dockerfile = (ROOT / "Dockerfile").read_text()
    assert "ARG LEAKSHEET_COMMIT=dev" in dockerfile
    assert "ENV LEAKSHEET_COMMIT=$LEAKSHEET_COMMIT" in dockerfile
    assert "LEAKSHEET_COMMIT=$(git rev-parse --short HEAD) docker compose build" in DEPLOY


SETTINGS = sorted(set(re.findall(r"^#? ?([A-Z_]+)=", (ROOT / ".env.example").read_text(), re.MULTILINE)))


@pytest.mark.parametrize("name", SETTINGS)
def test_a_documented_setting_reaches_the_container(name):
    assert name in COMPOSE, f"pass {name} in the environment block of ops/casaos/leaksheet.yml"
    if f"${{{name}}}" in COMPOSE:
        assert f'{name}="${{{name}:-}}"' in DEPLOY, f"export {name} in ops/deploy.sh, or its literal placeholder ships"


def test_the_api_starts_when_every_setting_is_empty():
    done = subprocess.run(
        [sys.executable, "-c", "import leaksheet.api"],
        cwd=ROOT, env=os.environ | dict.fromkeys(SETTINGS, ""), capture_output=True, text=True,
    )
    assert done.returncode == 0, done.stderr
