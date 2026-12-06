"""
Molty Royale AI Agent — Entry Point v2.0.
Run: python -m bot.main
Dashboard + Bot run concurrently.
"""
import asyncio
import os
import signal
import sys
from bot.heartbeat import Heartbeat
from bot.dashboard.server import start_dashboard
from bot.utils.logger import get_logger

log = get_logger(__name__)

# Railway injects PORT env var; fallback to DASHBOARD_PORT or 8080
DASHBOARD_PORT = int(os.getenv("PORT", os.getenv("DASHBOARD_PORT", "8080")))


def main():
    """Entry point for the bot."""
    log.info("Molty Royale AI Agent v2.0.0")
    log.info("Press Ctrl+C to stop")

    heartbeat = Heartbeat()

    async def run_all():
        # On SIGTERM (Railway sends it to the old deployment during a redeploy)
        # close the game socket cleanly first, so it stops competing with the
        # new deployment for this API key's single session, then exit.
        if sys.platform != "win32":
            loop = asyncio.get_running_loop()
            main_task = asyncio.current_task()

            async def _shutdown():
                await heartbeat.stop()
                main_task.cancel()

            def _on_sigterm():
                if heartbeat.running:
                    log.info("SIGTERM received — closing game session and stopping")
                    loop.create_task(_shutdown())

            loop.add_signal_handler(signal.SIGTERM, _on_sigterm)

        # Start dashboard server (non-blocking)
        await start_dashboard(port=DASHBOARD_PORT)
        # Run heartbeat (main bot loop — runs forever)
        await heartbeat.run()

    try:
        if sys.platform == "win32":
            asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
        asyncio.run(run_all())
    except (KeyboardInterrupt, asyncio.CancelledError):
        log.info("Shutdown complete.")


if __name__ == "__main__":
    main()
