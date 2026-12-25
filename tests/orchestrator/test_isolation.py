import subprocess
import sys

from app.core.paths import BASE_DIR

FORBIDDEN = ("app.core.config", "app.core.database", "app.bots", "sqlalchemy")


def test_the_orchestrator_needs_no_database_and_no_bots() -> None:
    """A separate process: other tests have already imported everything into this one."""
    code = (
        "import sys, app.orchestrator.agent, app.orchestrator.llm, app.orchestrator.config\n"
        "import app.orchestrator.history, app.orchestrator.modules.wow_data\n"
        f"print([name for name in {FORBIDDEN!r} if name in sys.modules])"
    )

    result = subprocess.run(
        [sys.executable, "-c", code], cwd=BASE_DIR, capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "[]"
