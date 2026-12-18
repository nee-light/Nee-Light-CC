"""Fail the build on test failures and unhandled Qt or Python thread callbacks."""
import sys
import threading
import traceback
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_suite(suite, stream=None):
    stream = stream or sys.stderr
    unhandled = []
    previous = sys.excepthook
    previous_thread = threading.excepthook

    def exception(kind, value, tb):
        unhandled.append(kind.__name__)
        traceback.print_exception(kind, value, tb, file=stream)

    def thread_exception(args):
        exception(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = exception
    threading.excepthook = thread_exception
    try:
        result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    finally:
        sys.excepthook = previous
        threading.excepthook = previous_thread
    if unhandled:
        print(f'FAILED: {len(unhandled)} unhandled Qt/thread callback exception(s): '
              + ', '.join(unhandled), file=stream)
    return 0 if result.wasSuccessful() and not unhandled else 1


def main():
    sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'vendor'), str(ROOT / 'tests')]
    import httpx
    from unittest.mock import patch

    def offline(transport, request):
        raise httpx.ConnectError('Live HTTP disabled in Client tests', request=request)

    # Explicit MockTransport fixtures continue to work. Background GUI timers
    # must never contact the configured RPC or production endpoints in tests.
    with (patch.object(httpx.HTTPTransport, 'handle_request', offline),
          patch('nee_client.game_dates.GameDates.refresh', return_value=None),
          patch('nee_client.game_languages.CardVersions.refresh', return_value=None),
          patch('PySide6.QtNetwork.QNetworkAccessManager.get',
                side_effect=AssertionError('Live Qt HTTP disabled in Client tests'))):
        return run_suite(unittest.defaultTestLoader.discover(str(ROOT / 'tests')))


if __name__ == '__main__':
    raise SystemExit(main())
