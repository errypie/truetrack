import argparse
import logging
import os
from pathlib import Path

import uvicorn

from .api import Config, create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="truetrack", description="Локальный разбор релизов СберТрека")
    parser.add_argument("--origin", help="HTTPS-адрес СберТрека; без него — сохранённое подключение или демо")
    parser.add_argument("--tenant", default="default")
    parser.add_argument("--ca-file", help="PEM-файл корпоративного центра сертификации")
    parser.add_argument("--port", type=int, default=5050)
    parser.add_argument("--home", default=os.environ.get("TRUETRACK_HOME", str(Path.home() / ".truetrack")),
                        help="Папка с базой (по умолчанию ~/.truetrack)")
    args = parser.parse_args()
    try:
        app = create_app(Config(home=Path(args.home), origin=args.origin, tenant=args.tenant, ca_file=args.ca_file))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)
    print(f"TrueTrack: http://127.0.0.1:{args.port}")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
