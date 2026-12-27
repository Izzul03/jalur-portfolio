"""Single worker. No remote bind option, auto-reload or proxy trust."""

import uvicorn

HOST = "127.0.0.1"
PORT = 8764


def server():
    return uvicorn.Server(
        uvicorn.Config(
            "jalur.api:app",
            host=HOST,
            port=PORT,
            workers=1,
            proxy_headers=False,
            access_log=False,
            server_header=False,
            limit_concurrency=16,
        )
    )


if __name__ == "__main__":
    server().run()
