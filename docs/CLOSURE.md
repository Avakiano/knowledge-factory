# Closure — public release of Knowledge Factory

The public tree contains a single, self-contained implementation of the flag ->
curate -> store circuit. Internal working records, private repository names and
deployment-specific identifiers are not part of this repository.

## Name audit

A repository-wide grep over tracked files for private product names, internal
record IDs, private repository URLs, local filesystem paths and owner email
addresses returns no narrative matches. The only intentional occurrence of an
external-backend identifier is the `EXTERNAL_BACKEND` constant in
`tools/kf_store.py`, which is the configurable integration point; test files may
contain guard literals asserting that such names never appear in generated
output.

The generic, documented names are used instead:

- `demo-venture` for the illustrative venture in end-to-end transcripts;
- `external` for the optional repository adapter, with a mock binary named
  `kf-store-sync` in the example.

## Release state

The public repository ships one initial commit and the `v0.1.0` release. The
test suite is green (95 tests) and the plugin validates with
`hermes plugins validate .`.
