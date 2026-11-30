"""Network latency must not delay local pause/cancel/error feedback."""
import threading
from unittest.mock import Mock, patch

from src.notification_service import NotificationService


def test_blocked_webhook_does_not_delay_native_cancellation():
    started, release, delivered = (threading.Event() for _ in range(3))
    response = Mock()

    def post(*args, **kwargs):
        started.set()
        assert release.wait(3)
        return response

    service = NotificationService('https://example.test/notify')
    with patch('src.notification_service.requests.post', side_effect=post), patch.object(
        service, '_deliver_native', side_effect=lambda *args: delivered.set()
    ):
        try:
            service._send_webhook('start', 'message')
            assert started.wait(1)
            service.notify_cancelled()
            assert delivered.wait(1), 'Native cancellation waited for the webhook'
        finally:
            release.set()
            service._pending.join()
            if hasattr(service, '_webhook_pending'):
                service._webhook_pending.join()
    response.close.assert_called_once()


def test_webhook_backlog_is_bounded_and_preserves_channel_order():
    started, release = threading.Event(), threading.Event()
    messages = []

    def post(*args, **kwargs):
        messages.append(kwargs['json']['message'])
        started.set()
        assert release.wait(3)
        return Mock()

    service = NotificationService('https://example.test/notify')
    with patch('src.notification_service.requests.post', side_effect=post):
        try:
            service._send_webhook('title', 'first')
            assert started.wait(1)
            for number in range(50):
                service._send_webhook('title', str(number))
            assert service._webhook_pending.qsize() == 32
        finally:
            release.set()
            service._pending.join()
            if hasattr(service, '_webhook_pending'):
                service._webhook_pending.join()
    assert messages == ['first'] + [str(number) for number in range(32)]
