from os import link
from pathlib import Path
from secrets import token_hex
from tempfile import NamedTemporaryFile


def write_env_once(path, values):
    if path.exists():
        return

    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as temporary:
        for name, value in values.items():
            temporary.write(f"{name}={value}\n")
        temporary.flush()

        # Publish the complete file without overwriting an existing configuration.
        try:
            link(temporary.name, path)
        except FileExistsError:
            pass


def create_env(path, api_port=8000):
    secrets = ("POSTGRES_PASSWORD", "API_DB_PASSWORD", "REFRESH_DB_PASSWORD", "JWT_SECRET")
    values = {name: token_hex(32) for name in secrets}
    write_env_once(path, {**values, "API_PORT": api_port})


if __name__ == "__main__":
    create_env(Path(__file__).resolve().parents[1] / ".env")
