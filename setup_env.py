"""Create local Docker secrets without overwriting existing configuration."""

import secrets
from pathlib import Path

if __name__ == "__main__":
    path = Path(__file__).resolve().with_name(".env")
    try:
        with path.open("x") as output:
            output.write(
                f"POSTGRES_PASSWORD={secrets.token_hex(24)}\n"
                f"SECRET_KEY={secrets.token_hex(32)}\nCOOKIE_SECURE=false\n"
            )
        path.chmod(0o600)
        print(".env создан. Теперь выполните: docker compose up --build -d")
    except FileExistsError:
        print(".env уже существует, настройки сохранены без изменений.")
