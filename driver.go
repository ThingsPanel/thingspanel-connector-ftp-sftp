package main

import (
	"context"
	"crypto/subtle"
	"encoding/csv"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"regexp"
	"strconv"
	"strings"
	"time"

	ftp "github.com/jlaffaye/ftp"
	"github.com/pkg/sftp"
	"golang.org/x/crypto/ssh"
)

const maxBytes = 4 << 20
const maxRows = 10000

var fieldName = regexp.MustCompile(`^[A-Za-z][A-Za-z0-9_]{0,63}$`)

func Schema() map[string]any {
	return map[string]any{"type": "object", "required": []string{"source_id", "transport", "address", "username", "password", "file_path", "id_column"}, "properties": map[string]any{
		"transport": map[string]any{"type": "string", "enum": []string{"sftp", "ftp"}, "default": "sftp", "title": "Transport"},
		"address":   map[string]any{"type": "string", "title": "Server host:port"},
		"username":  map[string]any{"type": "string", "title": "User"}, "password": map[string]any{"type": "string", "format": "password", "title": "Password"},
		"host_key_sha256":     map[string]any{"type": "string", "title": "Required SFTP SSH host key fingerprint: SHA256:..."},
		"allow_cleartext_ftp": map[string]any{"type": "boolean", "default": false, "title": "Explicitly allow cleartext FTP on trusted network"},
		"file_path":           map[string]any{"type": "string", "title": "Path to CSV snapshot"}, "id_column": map[string]any{"type": "string", "title": "Stable device ID CSV column"},
		"number_columns": map[string]any{"type": "string", "title": "Comma-separated numeric column names (all other values strings)"},
	}}
}

func Discover(ctx context.Context, cfg map[string]any) ([]Device, error) {
	m, e := Collect(ctx, cfg)
	if e != nil {
		return nil, e
	}
	out := make([]Device, 0, len(m))
	for id := range m {
		out = append(out, Device{ID: id, Name: id, Description: "CSV snapshot row"})
	}
	return out, nil
}
func Collect(ctx context.Context, cfg map[string]any) (map[string]map[string]any, error) {
	addr := value(cfg, "address")
	if _, _, e := net.SplitHostPort(addr); e != nil {
		return nil, errors.New("address must be host:port")
	}
	user := value(cfg, "username")
	pass, _ := cfg["password"].(string)
	p := value(cfg, "file_path")
	if user == "" || pass == "" || p == "" || strings.ContainsAny(p+user+pass, "\r\n\x00") {
		return nil, errors.New("username, password and valid file path required")
	}
	if value(cfg, "id_column") == "" {
		return nil, errors.New("id_column required")
	}
	ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
	defer cancel()
	var raw []byte
	var err error
	switch value(cfg, "transport") {
	case "sftp":
		raw, err = fetchSFTP(ctx, addr, user, pass, p, value(cfg, "host_key_sha256"))
	case "ftp":
		ok, _ := cfg["allow_cleartext_ftp"].(bool)
		if !ok {
			return nil, errors.New("plaintext FTP requires explicit allow_cleartext_ftp")
		}
		raw, err = fetchFTP(ctx, addr, user, pass, p)
	default:
		return nil, errors.New("transport must be sftp or ftp")
	}
	if err != nil {
		return nil, err
	}
	return parseCSV(raw, value(cfg, "id_column"), value(cfg, "number_columns"))
}
func deadline(ctx context.Context, c net.Conn) {
	if d, ok := ctx.Deadline(); ok {
		_ = c.SetDeadline(d)
	}
}
func limited(r io.Reader) ([]byte, error) {
	b, e := io.ReadAll(io.LimitReader(r, maxBytes+1))
	if e != nil {
		return nil, errors.New("file read failed")
	}
	if len(b) > maxBytes {
		return nil, errors.New("file exceeds 4 MiB limit")
	}
	return b, nil
}
func fetchSFTP(ctx context.Context, addr, user, pass, p, fingerprint string) ([]byte, error) {
	if !strings.HasPrefix(fingerprint, "SHA256:") {
		return nil, errors.New("SFTP host key SHA256 fingerprint required")
	}
	c, e := (&net.Dialer{}).DialContext(ctx, "tcp", addr)
	if e != nil {
		return nil, errors.New("SFTP connection failed")
	}
	defer c.Close()
	deadline(ctx, c)
	cfg := &ssh.ClientConfig{User: user, Auth: []ssh.AuthMethod{ssh.Password(pass)}, HostKeyCallback: func(_ string, _ net.Addr, k ssh.PublicKey) error {
		if subtle.ConstantTimeCompare([]byte(ssh.FingerprintSHA256(k)), []byte(fingerprint)) != 1 {
			return errors.New("host key mismatch")
		}
		return nil
	}}
	conn, ch, req, e := ssh.NewClientConn(c, addr, cfg)
	if e != nil {
		return nil, errors.New("SFTP SSH authentication or host-key verification failed")
	}
	client := ssh.NewClient(conn, ch, req)
	defer client.Close()
	sc, e := sftp.NewClient(client)
	if e != nil {
		return nil, errors.New("SFTP subsystem failed")
	}
	defer sc.Close()
	f, e := sc.Open(p)
	if e != nil {
		return nil, errors.New("SFTP file open failed")
	}
	defer f.Close()
	return limited(f)
}
func fetchFTP(ctx context.Context, addr, user, pass, p string) ([]byte, error) {
	var peer string
	dial := func(network, target string) (net.Conn, error) {
		if peer != "" {
			_, port, e := net.SplitHostPort(target)
			if e != nil {
				return nil, e
			}
			target = net.JoinHostPort(peer, port)
		}
		c, e := (&net.Dialer{}).DialContext(ctx, network, target)
		if e == nil {
			deadline(ctx, c)
			if peer == "" {
				peer, _, _ = net.SplitHostPort(c.RemoteAddr().String())
			}
		}
		return c, e
	}
	c, e := ftp.Dial(addr, ftp.DialWithDialFunc(dial), ftp.DialWithShutTimeout(time.Second))
	if e != nil {
		return nil, errors.New("FTP connection failed")
	}
	defer c.Quit()
	if e = c.Login(user, pass); e != nil {
		return nil, errors.New("FTP authentication failed")
	}
	f, e := c.Retr(p)
	if e != nil {
		return nil, errors.New("FTP file retrieve failed")
	}
	b, e := limited(f)
	closeErr := f.Close()
	if e != nil {
		return nil, e
	}
	if closeErr != nil {
		return nil, errors.New("FTP transfer not completed")
	}
	return b, nil
}
func parseCSV(b []byte, idCol, numbers string) (map[string]map[string]any, error) {
	if len(b) > maxBytes {
		return nil, errors.New("CSV file too large")
	}
	r := csv.NewReader(strings.NewReader(strings.TrimPrefix(string(b), "\ufeff")))
	header, e := r.Read()
	if e != nil {
		return nil, errors.New("invalid CSV header")
	}
	idIdx := -1
	seen := map[string]bool{}
	for i, k := range header {
		if !fieldName.MatchString(k) || seen[k] {
			return nil, fmt.Errorf("invalid or duplicate header at index %d", i)
		}
		seen[k] = true
		if k == idCol {
			idIdx = i
		}
	}
	if idIdx < 0 {
		return nil, errors.New("id column missing")
	}
	numeric := map[string]bool{}
	for _, k := range strings.Split(numbers, ",") {
		k = strings.TrimSpace(k)
		if k == "" {
			continue
		}
		if !seen[k] || k == idCol {
			return nil, errors.New("invalid number column")
		}
		numeric[k] = true
	}
	out := map[string]map[string]any{}
	for {
		row, e := r.Read()
		if e == io.EOF {
			break
		}
		if e != nil {
			return nil, errors.New("invalid CSV row")
		}
		if len(out) >= maxRows {
			return nil, errors.New("row limit exceeded")
		}
		id := strings.TrimSpace(row[idIdx])
		if id == "" || len(id) > 128 || out[id] != nil {
			return nil, errors.New("missing/duplicate or oversized device ID")
		}
		m := map[string]any{}
		for i, k := range header {
			if i == idIdx || row[i] == "" {
				continue
			}
			if numeric[k] {
				f, e := strconv.ParseFloat(row[i], 64)
				if e != nil || !json.Valid([]byte(row[i])) {
					return nil, fmt.Errorf("invalid numeric value in %s", k)
				}
				m[k] = f
			} else {
				m[k] = row[i]
			}
		}
		if len(m) == 0 {
			return nil, errors.New("device row has no values")
		}
		out[id] = m
	}
	return out, nil
}
