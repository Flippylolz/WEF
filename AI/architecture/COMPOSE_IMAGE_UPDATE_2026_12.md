# December 2026 Compose image update

Dependabot PR #468 updates Caddy to 2.11.9, Nginx to 1.31.9 and Certbot to
5.10.0. The Python 3.15 Alpine image serves only the disposable shared-edge
fixtures. The application interpreter, database and storage layout stay unchanged.

The release and renewal helpers use the same pinned Nginx image as the shared
edge. The shared-edge proof checks the Nginx, Certbot and fixture digests.
The production topology proof also checks that the Makefile references the
production Caddy image for configuration validation.

Run `make compose-config` and `make production-proof` to check the rendered
models, Caddy configuration, TLS issuance, renewal, routing and rollback.
The shared edge retains its separate activation process. To roll back, restore
the preceding pins and helpers together and redeploy the affected project
through its existing release process.
