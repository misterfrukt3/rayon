"""Start a local copy of the service with Yandex Search API enabled."""

import argparse
import os
import sys
from getpass import getpass
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("Укажите порт от 1 до 65535.")

    folder = os.getenv("YANDEX_SEARCH_FOLDER_ID", "").strip()
    key = os.getenv("YANDEX_SEARCH_API_KEY", "").strip()
    if (not folder or not key) and not sys.stdin.isatty():
        parser.error("Откройте команду в Терминале, чтобы ввести доступы.")
    try:
        folder = folder or input("ID каталога Yandex Cloud: ").strip()
        key = key or getpass("Секретный API-ключ: ").strip()
    except (EOFError, KeyboardInterrupt):
        sys.exit("Запуск отменён.")
    if not folder or not key:
        parser.error("Укажите ID каталога и секретный API-ключ.")

    environment = {
        **os.environ,
        "HOST": "127.0.0.1",
        "PORT": str(args.port),
        "YANDEX_SEARCH_FOLDER_ID": folder,
        "YANDEX_SEARCH_API_KEY": key,
    }
    server = Path(__file__).resolve().with_name("server.py")
    print(f"Карточка с поиском: http://127.0.0.1:{args.port}/card-preview", flush=True)
    os.execve(sys.executable, [sys.executable, str(server)], environment)


if __name__ == "__main__":
    main()
