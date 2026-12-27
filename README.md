# ThingsPanel FTP / SFTP CSV snapshot connector (preview)
Apache-2.0 source; read-only service access via SDK v1.1.0. A configured CSV file on an authorized server supplies one row per stable device ID. It is a snapshot, not an incremental file ETL or historical import.

## Configure
- `source_id`: unique immutable access-point namespace.
- `transport`: `sftp` recommended; or `ftp` explicitly set `allow_cleartext_ftp=true` (trusted private network only; password and content unencrypted).
- `address`: host:port; `username`, `password`: read-only account; `file_path`: approved fixed CSV file. For SFTP `host_key_sha256`: independently verify and enter server SSH public-key fingerprint. Only password authentication is supported initially.
- `id_column`: exact unique header. `number_columns`: comma-delimited scalar numeric field names. Remaining nonempty fields are strings; empty cells omitted. UTF-8 CSV, comma delimiter, header, unique IDs. Up to 4 MiB and 10,000 rows. Fields use ASCII identifier syntax; malformed or duplicate rows reject a whole snapshot, not quietly report fake zeros.

Use a dedicated least-privilege FTP/SFTP user. Explicit auth plus approved network routing is still required. FTP is passive only, data connection restricted to the control peer. No upload/delete/list directory, FTPS, key authentication, wildcard paths, archive parsing or arbitrary remote shell. Publish files atomically to avoid partially written snapshots. Raw file rows have no automatic source timestamp unless the file includes one; repeated snapshots are current observations, not historical backfill.

## Local test and integration
```sh
go test -v ./...
go build -o /tmp/ftp-sftp .
CONNECTOR_SERVICE_IDENTIFIER=ftp-sftp CONNECTOR_INSTANCE_ID=local CONNECTOR_LISTEN_ADDR=127.0.0.1:9001 /tmp/ftp-sftp
curl http://127.0.0.1:9001/health
curl 'http://127.0.0.1:9001/api/v1/form/config?form_type=SVCR'
```
`driver_test.go` contains a real loopback passive FTP control/data fixture, an SSH/SFTP server with ephemeral host key, and CSV negative cases. `runtime_test.go` exercises managed binding reconciliation. After operator signs a real catalog and builds the image, create a service access point, choose discovered rows, bind a template matching header names and verify updated snapshot in the actual ThingsPanel. No public runtime or hardware acceptance claimed.

Protocol references: [RFC 959](https://www.rfc-editor.org/rfc/rfc959), [RFC 2428](https://www.rfc-editor.org/rfc/rfc2428), [SFTP Go library](https://github.com/pkg/sftp), [Go FTP library](https://github.com/jlaffaye/ftp). Runtime scaffolding adapted from ThingsPanel Connector Kit; dependencies retain their own licenses.
