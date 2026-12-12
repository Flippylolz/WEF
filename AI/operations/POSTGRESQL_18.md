# PostgreSQL 18 operator upgrade

This is owner-requested maintenance for the existing PostGIS deployment. The
database stores both the active catalog and an earlier application database.
A major image replacement alone cannot upgrade an existing PostgreSQL cluster.

## Version and storage

Use the PostgreSQL 18 / PostGIS 3.6 digest in Compose and CI. The 3.7 image
removes `postgis_tiger_geocoder`, which is installed in both existing databases.
Moving to 3.7 requires a separate extension compatibility decision. The database
image initializes data in `/var/lib/postgresql/18/docker`. Mount the entire
`/var/lib/postgresql` directory. The dedicated host path remains
`/home/nuc/wef/postgres`, owned by 999 with mode 0700. The operator helper
changes ownership only at that root.

A local PostgreSQL 17 volume also needs a logical migration. Preserve the old
volume and restore into a fresh volume using the process below. Never initialize
an empty replacement over existing data. The browser stack uses disposable
tmpfs at the new container root.

## Before the maintenance window

1. Check the [release procedure](DEPLOYMENT.md), all five PR gates, the active
   release identity, free space and the database version. Inventory every
   database, role, extension, grant, custom setting, tablespace, subscription
   and prepared transaction. This procedure assumes a single bootstrap owner,
   no custom tablespaces or replication, and no application data in the
   PostgreSQL or PostGIS templates. Stop and extend the restore plan on drift.
2. Use a private directory outside the repository and all application mounts.
   Set `umask 077`. Keep archives and diagnostic output on the host. Create a
   fresh sibling data root on the same filesystem as the live root and use the
   restricted ownership helper with UID/GID 999. Start a separate Compose
   project with the pinned image, no network, no published ports, a temporary
   bootstrap database and the configured database credentials. Pass only the
   PostgreSQL environment. Bound the candidate's CPU and memory.
3. Drop only the empty temporary bootstrap database in the isolated project.
   Dump **each** application database separately with `pg_dump -Fc`. Restore
   each into the new server from `postgres` using
   `pg_restore --create --exit-on-error`. Preserve the owner and database
   settings. If extension creation adds a database search path where none was
   set, reset that setting only on the candidate. Run `vacuumdb --analyze-only`.
4. Compare extension names, schemas, Alembic revision, application table row
   counts, index names, validity, sequence values and database settings. Check
   PostGIS version and SRID operations. Verify password authentication over TCP,
   restart the candidate and repeat comparisons. Rehearse restoring the prior
   service on disposable data before the live window.

## Production cutover

- Serialize with releases. Temporarily pause automatic deployment with
  `AUTO_DEPLOY_ENABLED=false`, drain deployments and operator workflows, and
  merge the reviewed PR only after current-head CI is green. Confirm release
  verification for that exact squash. Keep replay, backfill, import, manual
  releases and other merges idle throughout the window.
- Under the host deployment lock verify the current state, release manifest
  and configuration links using `release_order.py guard`. Confirm actual mounts
  and the database selected by both API and worker. Prepare a **fresh** isolated
  candidate as above. Stop the worker and API, verify other clients are absent
  and record database write counters. Leave the unrelated host projects alone.
- Repeat the full dump and restore from the quiesced databases. Require equal
  manifests before and after restart, unchanged source write counters, no
  unexpected connections, and verified archive checksums. Stop the candidate
  and the old database. Preserve the original cluster under a private sibling
  name and rename the new root into place. Keep the archives with restricted
  access for recovery.
- Start only the database with the approved 18 image and new bind target.
  Recheck the actual mount, data directory, major version, TCP login, extension
  behavior and both database manifests **before** restarting writers. Start
  the worker first, verify its health file, then start the API. Check all
  services, public HTTPS, readiness and a catalog query.
- Release the lock, restore the original deployment setting, and dispatch the
  verified squash through the release workflow. Confirm release SHA, health,
  database identity and worker progress after activation. Record only aggregate
  evidence. Apply the same safeguards to any retry.

## Recovery boundary

Before enabling writes on 18, stop a failed candidate, put the original root
back, start PostgreSQL 17 with the original manifest and restart worker and API.
After enabling writes, keep 18 authoritative. Restoring the old cluster would
discard newer writes. Use the upgraded rollback helper to start the existing
database container and restore only the application services. An older
release's own rollback script can recreate a PostgreSQL 17 container and must
not be used across this boundary. A reverse data migration requires a separate
validated recovery plan.
