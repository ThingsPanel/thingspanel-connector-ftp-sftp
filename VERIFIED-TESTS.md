# Verification record — FTP/SFTP

Date: 2026-12-27 UTC; Linux amd64, Go 1.25.5; SDK v1.1.0.

- `go test -p 1 -timeout 45s -v ./...`: PASS (5 tests). Actual FTP control/data loopback, actual SSH/SFTP local ephemeral host key fixture, wrong-host-key and plaintext default rejection, CSV negative cases, SDK health/form, binding reconciliation.
- `go build -buildvcs=false -p 1 -o /tmp/tp-growth-ftp-sftp .`: PASS; outer development workspace not a valid Git worktree.
- Compiled binary started locally; GET /health reported plugin identity and GET /api/v1/form/config returned schema: PASS.
- Not covered: external FTP/SFTP service/device, MQTT-to-platform runtime telemetry, real UI, image build and signed install. No production claim.

Test output:
```text
=== RUN   TestRealFTPSnapshot
--- PASS: TestRealFTPSnapshot (0.01s)
=== RUN   TestRealSFTPSnapshotAndHostKey
--- PASS: TestRealSFTPSnapshotAndHostKey (0.02s)
=== RUN   TestParseCSVFailures
--- PASS: TestParseCSVFailures (0.00s)
=== RUN   TestSDKHealthAndForm
--- PASS: TestSDKHealthAndForm (0.00s)
=== RUN   TestBindingLifecycle
--- PASS: TestBindingLifecycle (0.00s)
PASS
ok  	github.com/ThingsPanel/thingspanel-connector-kit/connectors/ftp-sftp	0.050s
```
