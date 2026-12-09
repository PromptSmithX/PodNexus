"""Foundation entrypoint. W1B replaces this with the leased queue worker."""

import structlog

from app.core.logging import configure_logging


def main() -> None:
    configure_logging()
    structlog.get_logger().info("no job handlers registered yet")


if __name__ == "__main__":
    main()
