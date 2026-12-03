from os import link
from pathlib import Path
from secrets import token_hex
from tempfile import NamedTemporaryFile


def create_env(path):
    if path.exists():
        return

    secrets = ("POSTGRES_PASSWORD", "API_DB_PASSWORD", "REFRESH_DB_PASSWORD", "JWT_SECRET")
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as temporary:
        for name in secrets:
            temporary.write(f"{name}={token_hex(32)}\n")
        temporary.write("API_PORT=8000\n")
        temporary.flush()

        # Publish the complete file without overwriting an existing configuration.
        try:
            link(temporary.name, path)
        except FileExistsError:
            pass


if __name__ == "__main__":
    create_env(Path(__file__).resolve().parents[1] / ".env")
