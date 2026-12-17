# Run with the venv's python as root after `opencanaryd --copyconfig`:
#   sudo /opt/opencanary/env/bin/python configure-opencanary.py
# Turns the default config into a fake Synology NAS ("nas01") with 4 decoy services and a JSON log file.
import json

p = "/etc/opencanaryd/opencanary.conf"
c = json.load(open(p))
c.update({
    "device.node_id": "nas01",
    "ssh.enabled": True, "ssh.port": 22, "ssh.version": "SSH-2.0-OpenSSH_9.2p1 Debian-2+deb12u3",
    "ftp.enabled": True, "ftp.port": 21, "ftp.banner": "ProFTPD 1.3.8 Server (nas01)",
    "telnet.enabled": True, "telnet.port": 23, "telnet.banner": "nas01 login:",
    "http.enabled": True, "http.port": 80, "http.banner": "Apache/2.4.62 (Debian)", "http.skin": "nasLogin",
})
c["logger"]["kwargs"]["handlers"] = {
    "file": {"class": "logging.FileHandler", "filename": "/var/log/opencanary/opencanary.log"}
}
json.dump(c, open(p, "w"), indent=4)
