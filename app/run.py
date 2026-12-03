"""Запуск застосунку з параметрами HOST/PORT із середовища."""
import uvicorn

from .config import Settings


def main() -> None:
    settings = Settings.from_env()
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host=settings.host,
        port=settings.port,
        reload=settings.app_env != "production",
        workers=1,
        proxy_headers=True,
        forwarded_allow_ips="127.0.0.1",
        timeout_graceful_shutdown=50,
        log_level="info",
    )


if __name__ == "__main__":
    main()
