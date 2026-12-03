import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    docker_url: str = "http://docker-socket-proxy:2375"
    poll_interval: float = 5.0
    max_concurrency: int = 10
    static_dir: str = "static"

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            docker_url=os.getenv("DOCKER_PROXY_URL", cls.docker_url),
            poll_interval=float(os.getenv("POLL_INTERVAL", cls.poll_interval)),
            max_concurrency=int(os.getenv("MAX_CONCURRENCY", cls.max_concurrency)),
            static_dir=os.getenv("STATIC_DIR", cls.static_dir),
        )
