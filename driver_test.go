package main

import (
	"bufio"
	"context"
	"crypto/ed25519"
	"crypto/rand"
	"fmt"
	"github.com/pkg/sftp"
	"golang.org/x/crypto/ssh"
	"io"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const csvData = "device_id,temperature,state\nmeter-a,22.4,on\nmeter-b,19.0,off\n"

func fcfg(addr, transport, path string) map[string]any {
	return map[string]any{"source_id": "mock", "address": addr, "transport": transport, "username": "mock-user", "password": "mock-password", "file_path": path, "id_column": "device_id", "number_columns": "temperature"}
}
func verifyRows(t *testing.T, m map[string]map[string]any) {
	t.Helper()
	if len(m) != 2 || m["meter-a"]["temperature"] != 22.4 || m["meter-b"]["state"] != "off" {
		t.Fatalf("bad data %+v", m)
	}
}
func TestRealFTPSnapshot(t *testing.T) {
	ln, e := net.Listen("tcp", "127.0.0.1:0")
	if e != nil {
		t.Fatal(e)
	}
	defer ln.Close()
	done := make(chan struct{})
	defer func() { ln.Close(); <-done }()
	go func() {
		defer close(done)
		c, e := ln.Accept()
		if e != nil {
			return
		}
		defer c.Close()
		fmt.Fprint(c, "220 fixture\r\n")
		scanner := bufio.NewScanner(c)
		var data net.Listener
		defer func() {
			if data != nil {
				data.Close()
			}
		}()
		for scanner.Scan() {
			line := scanner.Text()
			switch {
			case line == "USER mock-user":
				fmt.Fprint(c, "331 password\r\n")
			case line == "PASS mock-password":
				fmt.Fprint(c, "230 welcome\r\n")
			case line == "FEAT":
				fmt.Fprint(c, "211 no features\r\n")
			case line == "TYPE I":
				fmt.Fprint(c, "200 type\r\n")
			case line == "EPSV":
				data, _ = net.Listen("tcp", "127.0.0.1:0")
				fmt.Fprintf(c, "229 Entering Extended Passive Mode (|||%d|)\r\n", data.Addr().(*net.TCPAddr).Port)
			case line == "RETR /meters.csv":
				fmt.Fprint(c, "150 transfer\r\n")
				d, e := data.Accept()
				if e != nil {
					return
				}
				io.WriteString(d, csvData)
				d.Close()
				data.Close()
				fmt.Fprint(c, "226 done\r\n")
			case line == "QUIT":
				fmt.Fprint(c, "221 goodbye\r\n")
				return
			default:
				fmt.Fprint(c, "500 unknown\r\n")
			}
		}
	}()
	cfg := fcfg(ln.Addr().String(), "ftp", "/meters.csv")
	if _, e = Collect(context.Background(), cfg); e == nil {
		t.Fatal("plaintext FTP accepted without opt-in")
	}
	cfg["allow_cleartext_ftp"] = true
	m, e := Collect(context.Background(), cfg)
	if e != nil {
		t.Fatal(e)
	}
	verifyRows(t, m)
}
func TestRealSFTPSnapshotAndHostKey(t *testing.T) {
	pub, priv, e := ed25519.GenerateKey(rand.Reader)
	_ = pub
	if e != nil {
		t.Fatal(e)
	}
	signer, e := ssh.NewSignerFromKey(priv)
	if e != nil {
		t.Fatal(e)
	}
	conf := &ssh.ServerConfig{PasswordCallback: func(meta ssh.ConnMetadata, p []byte) (*ssh.Permissions, error) {
		if meta.User() == "mock-user" && string(p) == "mock-password" {
			return nil, nil
		}
		return nil, fmt.Errorf("denied")
	}}
	conf.AddHostKey(signer)
	file := filepath.Join(t.TempDir(), "meters.csv")
	if e = os.WriteFile(file, []byte(csvData), 0600); e != nil {
		t.Fatal(e)
	}
	ln, e := net.Listen("tcp", "127.0.0.1:0")
	if e != nil {
		t.Fatal(e)
	}
	defer ln.Close()
	go func() {
		for {
			c, e := ln.Accept()
			if e != nil {
				return
			}
			go func(c net.Conn) {
				defer c.Close()
				conn, chans, reqs, e := ssh.NewServerConn(c, conf)
				if e != nil {
					return
				}
				defer conn.Close()
				go ssh.DiscardRequests(reqs)
				for ch := range chans {
					if ch.ChannelType() != "session" {
						ch.Reject(ssh.UnknownChannelType, "unsupported")
						continue
					}
					session, requests, e := ch.Accept()
					if e != nil {
						return
					}
					go func() {
						defer session.Close()
						for req := range requests {
							if req.Type == "subsystem" && strings.HasSuffix(string(req.Payload), "sftp") {
								req.Reply(true, nil)
								server, e := sftp.NewServer(session)
								if e == nil {
									_ = server.Serve()
									server.Close()
								}
								return
							}
							req.Reply(false, nil)
						}
					}()
				}
			}(c)
		}
	}()
	cfg := fcfg(ln.Addr().String(), "sftp", file)
	cfg["host_key_sha256"] = "SHA256:wrong"
	if _, e = Collect(context.Background(), cfg); e == nil {
		t.Fatal("incorrect host key accepted")
	}
	cfg["host_key_sha256"] = ssh.FingerprintSHA256(signer.PublicKey())
	m, e := Collect(context.Background(), cfg)
	if e != nil {
		t.Fatal(e)
	}
	verifyRows(t, m)
}
func TestParseCSVFailures(t *testing.T) {
	for _, s := range []string{"id,x\na,1\na,2\n", "id,x\na,NaN\n", "id,x\n,1\n", "id,x,x\na,1,2\n", "id,x\na\n"} {
		if _, e := parseCSV([]byte(s), "id", "x"); e == nil {
			t.Fatal("expected error")
		}
	}
}
