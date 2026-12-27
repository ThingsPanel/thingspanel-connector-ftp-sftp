package main

// Test-only, bound to a dedicated Docker network. No access to real data.
import (
  "crypto/ed25519"
  "crypto/rand"
  "fmt"
  "log"
  "net"
  "os"
  "strings"
  "golang.org/x/crypto/ssh"
  "github.com/pkg/sftp"
)
func main() {
  if len(os.Args)!=2 { log.Fatal("expected fixture directory") }
  if err:=os.Chdir(os.Args[1]);err!=nil {log.Fatal(err)}
  _,priv,err:=ed25519.GenerateKey(rand.Reader); if err!=nil {log.Fatal(err)}
  key,err:=ssh.NewSignerFromKey(priv); if err!=nil {log.Fatal(err)}
  conf:=&ssh.ServerConfig{PasswordCallback:func(m ssh.ConnMetadata,p []byte)(*ssh.Permissions,error){
    if m.User()=="synthetic" && string(p)=="fixture-only" {return nil,nil};return nil,fmt.Errorf("denied")
  }}
  conf.AddHostKey(key)
  ln,err:=net.Listen("tcp",":2022");if err!=nil {log.Fatal(err)}
  fmt.Println(ssh.FingerprintSHA256(key.PublicKey()))
  for { c,err:=ln.Accept(); if err!=nil {log.Fatal(err)}; go handle(c,conf) }
}
func handle(c net.Conn,conf *ssh.ServerConfig) {
  defer c.Close()
  conn,chans,reqs,err:=ssh.NewServerConn(c,conf); if err!=nil{return};defer conn.Close();go ssh.DiscardRequests(reqs)
  for ch:=range chans {
    if ch.ChannelType()!="session" {ch.Reject(ssh.UnknownChannelType,"unsupported");continue}
    session,requests,e:=ch.Accept(); if e!=nil{return}
    go func(){
      defer session.Close()
      for r:=range requests {
        if r.Type=="subsystem"&&strings.HasSuffix(string(r.Payload),"sftp"){
          r.Reply(true,nil)
          srv,e:=sftp.NewServer(session,sftp.ReadOnly());if e==nil{defer srv.Close();_ = srv.Serve()};return
        }
        r.Reply(false,nil)
      }
    }()
  }
}
