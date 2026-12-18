"""Docker packaging helpers for the LiveOS-Bench Linux desktop container.

Exposes ``docker.os_daemon`` as an importable FastAPI application so CI checks
can run ``import docker.os_daemon`` without a running container.
"""
