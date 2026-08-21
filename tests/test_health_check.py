import os
import threading
import time
import urllib.request
from http.server import HTTPServer
from bot.main import HealthCheckHandler


def test_health_check_server() -> None:
    """Verify that HealthCheckHandler responds to GET request with 200 OK and status text."""
    port = 28182
    os.environ["PORT"] = str(port)

    # Instantiate server
    server = HTTPServer(("127.0.0.1", port), HealthCheckHandler)

    # Run server in a background thread
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    # Allow server to bind and start listening
    time.sleep(0.1)

    try:
        # Request health check (GET)
        url = f"http://127.0.0.1:{port}/"
        with urllib.request.urlopen(url, timeout=2.0) as response:
            assert response.status == 200
            content = response.read().decode("utf-8")
            assert "DevMate Bot is online!" in content

        # Request health check (HEAD)
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=2.0) as response:
            assert response.status == 200
            content = response.read()
            assert len(content) == 0
    finally:
        # Clean up and shutdown
        server.shutdown()
        server.server_close()
        thread.join(timeout=1.0)
