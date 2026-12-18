import argparse
import json
import os
import subprocess
from datetime import datetime
from functools import partial
from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from init_env import create_env, write_env_once


ROOT = Path(__file__).resolve().parents[1]
DEMO_VIEWERS = ("defense_viewer", "defense_rehearsal", "defense_backup")
RACE_VIEWERS = ("race_viewer", "race_retry")
BENCHMARK_VIEWERS = tuple(f"bench_viewer_{number:02d}" for number in range(1, 9))
ENV_KEYS = {"POSTGRES_PASSWORD", "API_DB_PASSWORD", "REFRESH_DB_PASSWORD", "JWT_SECRET", "API_PORT"}
STANDS = {"demo": ("defense", 8001), "benchmark": ("defense-benchmark", 8002)}


def request(port, path, *, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    call = Request(f"http://127.0.0.1:{port}{path}", headers=headers, data=data)
    try:
        response = urlopen(call, timeout=15)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def expect(result, statuses, action):
    status, body = result
    if status not in statuses:
        raise RuntimeError(f"{action}: HTTP {status}, {body.get('detail', '')}")
    return body


def credentials_file(suffix, demo):
    path = ROOT / f".env.{suffix}-logins"
    values = {
        "SEED_ANCHOR": datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat() if demo else "2026-11-28",
        "VIEWER_PASSWORD": token_urlsafe(24),
        "ADMIN_USERNAME": "defense_admin",
        "ADMIN_PASSWORD": token_urlsafe(24),
    }
    write_env_once(path, values)
    settings = dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines())
    if values.keys() - settings.keys():
        settings = {**values, **settings}
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as temporary:
            for name, value in settings.items():
                temporary.write(f"{name}={value}\n")
        os.replace(temporary.name, path)
    return path, settings


def profile(port, token):
    return expect(request(port, "/me", token=token), {200}, "Проверка учётной записи")


def prepare_viewers(port, usernames, password):
    for username in usernames:
        expect(request(port, "/auth/register", body={
            "username": username, "email": f"{username}@example.test", "password": password,
        }), {201, 409}, f"Регистрация {username}")
        token = expect(request(port, "/auth/login", body={"username": username, "password": password}),
                       {200}, f"Вход {username}")["access_token"]
        if profile(port, token)["account_role"] != "viewer":
            raise RuntimeError(f"У учётной записи {username} должна быть роль зрителя")


def prepare_admin(port, compose, settings):
    login = {"username": settings["ADMIN_USERNAME"], "password": settings["ADMIN_PASSWORD"]}
    result = request(port, "/auth/login", body=login)
    if result[0] == 401:
        username, password = login["username"], login["password"]
        command = ("run", "--rm", "-T", "tools", "create-admin")
        compose(*command, input=f"{username}\n{username}@example.test\n{password}\n{password}\n",
                capture_output=True)
        result = request(port, "/auth/login", body=login)
    token = expect(result, {200}, "Вход администратора")["access_token"]
    if profile(port, token)["account_role"] != "admin":
        raise RuntimeError("У учётной записи defense_admin должна быть роль администратора")
    return token


def prepare_race_plans(port, token):
    plans = expect(request(port, "/plans?limit=100"), {200}, "Чтение тарифов")
    names = {plan["name"] for plan in plans["items"]}
    for days, amount in ((30, "360.00"), (90, "990.00")):
        name = f"Гонка {days}"
        if name not in names:
            expect(request(port, "/plans", token=token, body={
                "name": name, "duration_days": days, "max_quality": "HD", "amount": amount,
            }), {201}, f"Создание тарифа {name}")


def run_compose(mode, *args, **kwargs):
    suffix, port = STANDS[mode]
    env_file = ROOT / f".env.{suffix}"
    env = {name: value for name, value in os.environ.items() if name not in ENV_KEYS}
    env["API_PORT"] = str(port)
    command = ["docker", "compose", "--env-file", str(env_file), "-p", f"cinema-{suffix}"]
    return subprocess.run([*command, *args], cwd=ROOT, env=env, text=True, check=True, **kwargs)


def prepare(mode):
    demo = mode == "demo"
    suffix, port = STANDS[mode]
    create_env(ROOT / f".env.{suffix}", port)
    compose = partial(run_compose, mode)
    login_path, settings = credentials_file(suffix, demo)
    compose("up", "-d", "--build", "--wait", "api", "refresh")
    expect(request(port, "/health"), {200}, "Проверка готовности API")
    seed_viewers = DEMO_VIEWERS if demo else BENCHMARK_VIEWERS
    viewers = DEMO_VIEWERS + RACE_VIEWERS
    prepare_viewers(port, viewers if demo else seed_viewers + viewers, settings["VIEWER_PASSWORD"])
    compose("run", "--rm", "-T", "tools", "seed", "--profile", mode,
            "--anchor", settings["SEED_ANCHOR"], "--users", *seed_viewers)
    admin_token = prepare_admin(port, compose, settings)
    prepare_race_plans(port, admin_token)
    db_host = compose("exec", "-T", "db", "hostname", "-i", capture_output=True).stdout.strip()
    print(f"Стенд {mode} готов: http://localhost:{port}/docs")
    print(f"DBeaver — Host {db_host}, Port 5432, Database online_cinema, Username cinema_api")
    print(f"Локальные данные для входа: {login_path.name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Подготовить изолированный стенд для защиты")
    parser.add_argument("mode", choices=STANDS)
    parser.add_argument("compose_args", nargs=argparse.REMAINDER)
    arguments = parser.parse_args()
    if arguments.compose_args:
        run_compose(arguments.mode, *arguments.compose_args)
    else:
        prepare(arguments.mode)
