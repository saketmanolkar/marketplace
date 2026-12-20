# math rejects infinite delays. Signals and an Event let the worker stop between passes.
import math
import signal
from threading import Event, current_thread, main_thread

# BaseCommand exposes this worker through manage.py. CommandError signals a failed run.
from django.core.management.base import BaseCommand, CommandError
# A persistent worker must handle broken connections across polling cycles.
from django.db import DatabaseError, InterfaceError, close_old_connections

# Use the same lifecycle rules for a single pass and continuous polling.
from auctions.services import process_due_auctions


class Command(BaseCommand):
    help = "Activate and close auctions independently of the web server."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Run one pass and exit.")
        parser.add_argument(
            "--interval", type=float, default=1.0, help="Seconds between passes (default 1)."
        )

    def handle(self, *args, **options):
        interval = options["interval"]
        if not math.isfinite(interval) or interval <= 0:
            raise CommandError("The polling interval must be a positive, finite number.")

        stop = Event()
        handlers = {}
        # Finish the current pass on Ctrl+C or SIGTERM. Wake immediately if idle.
        if current_thread() is main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                handlers[sig] = signal.signal(sig, lambda *_: stop.set())

        try:
            if not options["once"]:
                self.stdout.write(f"Auction worker started. Polling every {interval:g} seconds.")
            while not stop.is_set():
                delay = interval
                try:
                    changes = process_due_auctions()
                    for auction_id, status in changes:
                        self.stdout.write(f"Auction #{auction_id} changed to {status}.")
                    if options["once"]:
                        self.stdout.write(f"Transitions: {len(changes)}")
                        return
                except (DatabaseError, InterfaceError) as error:
                    if options["once"]:
                        raise CommandError(f"Auction worker database error: {error}") from error
                    # Wait at least a second after a database failure, even with a short poll interval.
                    delay = max(interval, 1.0)
                    self.stderr.write(f"Database error: {error}. Retrying in {delay:g} seconds.")
                finally:
                    # Long-running commands do not have Django's request cleanup hooks.
                    if not options["once"]:
                        close_old_connections()
                stop.wait(delay)
            self.stdout.write("Auction worker stopped.")
        finally:
            # Restore the caller's signal handlers when the command returns.
            for sig, handler in handlers.items():
                signal.signal(sig, handler)
