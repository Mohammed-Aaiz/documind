# Isolated exploratory trace replay

`python -B -m evaluation.exploratory_trace_runner` runs only after the existing
server-privilege isolation gate accepts a separately provisioned evaluation
database. It is a new replay, not a trace of a previous browser response. It
does not provision, copy, migrate, clean up, or delete databases. Prepare and
verify a rights-cleared copy of the required index separately. Do not point this
at the live application database.

From `backend/`, set `DOCUMIND_INTEGRATION_DATABASE_URL` to the isolated target
and `DOCUMIND_APPLICATION_DATABASE_URL` to the **actual running application's**
database URL, using a secret-safe environment mechanism. Do not put credentials
in commands, trace files or reports. The target must be owned by a non-superuser
role that cannot connect to the actual application database; the existing gate
refuses when this cannot be established. Supplying an incorrect application URL
defeats that comparison; the operator must verify the running server's target.

The isolated target must contain exactly three ready, same-owner documents
matching the three `--source-hash` arguments and an existing owner. Configure the
same intended provider separately. `--output` must name a new file in a private,
access-controlled directory; traces contain full prompts, history, drafts and
source passages. File permissions and safe retention are the operator's duty.
Do not publish source text without confirming usage rights.

Each case starts a fresh SQL session; VAWT and Kestrel share one session. The
actual `stream_with_memory` code writes chat messages and reliability data inside
the evaluation transaction; that transaction is rolled back after each case.
Exceptions are recorded by type, with partial events marked incomplete. The
runner fingerprints selected source files and text/vector chunks, but **does not
fingerprint graph, spatial, PostgreSQL index state, all runtime settings, or model
assets**. Code/config/index parity with the browser server must be assessed
separately. A capture is observational and does not establish a failure cause or
general performance. The isolation gate and runner do not certify a copied corpus.

No isolated database or trace run has been established by creating this runner.
