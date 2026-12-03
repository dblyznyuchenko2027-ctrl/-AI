"""Ідемпотентна ініціалізація SQLite: python -m app.init_db."""
from .budget import Budget
from .config import Settings
from .repo import Repo


def main() -> None:
    settings = Settings.from_env()
    repo = Repo(settings.db_path)
    budget = Budget(
        settings.budget_daily_usd,
        settings.budget_daily_calls,
        db_path=settings.db_path,
    )
    budget.close()
    repo.close()
    print(f"SQLite initialized: {settings.db_path}")


if __name__ == "__main__":
    main()
