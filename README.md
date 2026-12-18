# Raspberry Pi Honeypot with OpenCanary and Wazuh

> **TL;DR**
> * **Built:** a fake Synology NAS on a 1 GB Raspberry Pi 5 (OpenCanary), running without root, feeding my Wazuh SIEM.
> * **Detected:** every decoy login I attempted, plus a level 12 correlation alert when one host kept probing it, all mapped to MITRE ATT&CK.
> * **Skills:** detection engineering (custom Wazuh rules), Linux hardening, and troubleshooting five real problems, including a false positive I caught in my own leak check.

## Why I Built This

I've been building my own homelab. I interviewed for a couple of jobs that asked very specific questions about how Active Directory worked. I've taken certifications, and plan on taking more, but hands-on learning is what matters for real-world applications. The homelab is my attempt to build an enterprise network at home with things I already have. A honeypot is something I'd expect a real enterprise network to use to curb a growing hostile internet. My build is simple, but the idea is there.

## Project Overview

This project turns a 1 GB Raspberry Pi 5 into a network honeypot that pretends to be a Synology NAS called `nas01`. It runs fake SSH, FTP, Telnet and web login services with OpenCanary. Nothing legitimate on my network ever talks to it, so any connection is worth an alert.

OpenCanary's JSON log is shipped to my Wazuh SIEM by a Wazuh agent. I wrote custom Wazuh rules that turn each honeypot event into an alert tagged with MITRE ATT&CK, plus a level 12 correlation rule that fires when the same source keeps poking the honeypot. I then attacked it from another machine and watched the alerts come in.

The build did not go cleanly. A missed save, a password prompt that swallowed a pasted command, an enrollment password that ended up in a screenshot, and a leak check that fooled itself all turned into troubleshooting (and one small incident response) that is documented below.

## Goals

* Build a lightweight honeypot that fits comfortably in 1 GB of RAM
* Make it believable: a fake NAS with a real-looking login page and plausible service banners
* Run the honeypot with least privilege (no root, sandboxed service)
* Keep real admin access hidden and locked down
* Ship honeypot events into Wazuh and write custom detection rules mapped to MITRE ATT&CK
* Test the rules offline before generating real traffic
* Attack it and prove every alert fires

## Lab Environment

| Item | Details |
|---|---|
| Honeypot | Raspberry Pi 5 (1 GB), 32 GB microSD, wired |
| OS | Raspberry Pi OS Lite 64-bit (Debian 13 "trixie"), hostname `nas01`, static IP 192.168.0.204 |
| Honeypot software | OpenCanary 0.9.10 in a Python virtual environment |
| Decoy services | SSH 22, FTP 21, Telnet 23, HTTP 80 (Synology "DiskStation" login skin) |
| SIEM | Wazuh 4.14.11 all-in-one on a repurposed 2011 MacBook Pro (192.168.0.203) |
| Agents | `nas01` (group `honeypots`) and `DC01`, a Windows Server 2019 domain controller (group `domain-controllers`) |
| Admin access | Real SSH on port 2222, key-only (SSH key stored in Bitwarden), allowed only from my own devices |

## Skills Demonstrated

* Deception and honeypot design
* Linux hardening: SSH, ufw, systemd sandboxing, Linux capabilities, dedicated service accounts
* Static addressing with NetworkManager (`nmcli`)
* Wazuh agent deployment with centralized group configuration
* Custom Wazuh rules and frequency-based correlation
* MITRE ATT&CK mapping
* Log pipeline validation with `wazuh-logtest`
* Responding to exposed secrets: password rotation, SSH key rotation, clearing logs
* Spotting a false positive and tracing it to its cause
* SSH host key verification

---

## Final Result

Every decoy service I touched raised an alert in Wazuh, and the correlation rule fired at level 12 on the sixth hit from my test machine.

<img src="screenshots/12-wazuh-opencanary-alerts.png" width="900">

The fake NAS login page an intruder would see:

<img src="screenshots/10-fake-nas-login.png" width="700">

---

## Architecture

```
 attacker (any LAN host)
        │  SSH 22 / FTP 21 / Telnet 23 / HTTP 80
        ▼
 ┌──────────────── nas01 (Pi 5, 192.168.0.204) ────────────────┐
 │ OpenCanary (user: opencanary, CAP_NET_BIND_SERVICE only)    │
 │   └─ /var/log/opencanary/opencanary.log (one JSON per line) │
 │ Wazuh agent 4.14.11 (group: honeypots) reads the log        │
 │ Real sshd on 2222, key-only, ufw: admin devices only        │
 └──────────────────────────────┬──────────────────────────────┘
                                │ 1514/1515 (ufw: only from .204)
                                ▼
 ┌──────────── wazuh (192.168.0.203) ────────────┐
 │ JSON decoder → opencanary_rules.xml           │
 │ 100300-100310, MITRE tags, level 12 burst     │
 └───────────────────────────────────────────────┘
```

---

## Step 1: Flash and First Boot

I flashed Raspberry Pi OS Lite (64-bit) with Raspberry Pi Imager and set everything up front: hostname `nas01`, public-key-only SSH, no Wi-Fi (the Pi is wired), and Raspberry Pi Connect off, because a honeypot should have as few ways in as possible.

<img src="screenshots/01a-imager-hostname.png" width="420"> <img src="screenshots/01b-imager-ssh-pubkey-only.png" width="420">

## Step 2: Static IP

My home network keeps lab devices in the .200 range with static IPs set on the device itself.

```bash
CON=$(nmcli -g GENERAL.CONNECTION device show eth0)
sudo nmcli con mod "$CON" ipv4.method manual ipv4.addresses 192.168.0.204/24 \
  ipv4.gateway 192.168.0.1 ipv4.dns 192.168.0.201
sudo nmcli con up "$CON"
```

<img src="screenshots/02-static-ip-204.png" width="800">

## Step 3: Hide the Real SSH

Port 22 is going to belong to the fake SSH service, so the real `sshd` moves to 2222 with passwords and root login turned off ([`pi/10-hardening.conf`](pi/10-hardening.conf)). I tested a new login on 2222 in a second window before closing the first one.

<img src="screenshots/03a-sshd-moved-to-2222.png" width="800">
<img src="screenshots/03b-ssh-2222-key-login.png" width="800">

## Step 4: Firewall the Pi

Default deny. The decoy ports are open to the LAN (that's the point), but the real SSH port only accepts my three admin devices.

```bash
sudo ufw default deny incoming && sudo ufw default allow outgoing
for ip in 101 102 103; do sudo ufw allow from 192.168.0.$ip to any port 2222 proto tcp; done
sudo ufw allow from 192.168.0.0/24 to any port 21,22,23,80 proto tcp
sudo ufw enable
```

<img src="screenshots/04-ufw-pi.png" width="700">

## Step 5: Install OpenCanary with Least Privilege

OpenCanary goes into a root-owned virtual environment, and runs as its own system user with no login shell. That user can read the code but can't change it.

```bash
sudo useradd --system --home-dir /opt/opencanary --shell /usr/sbin/nologin opencanary
sudo python3 -m venv /opt/opencanary/env
sudo /opt/opencanary/env/bin/pip install opencanary
```

<img src="screenshots/05-opencanary-installed.png" width="900">

I then turned the default config into a fake NAS with [`pi/configure-opencanary.py`](pi/configure-opencanary.py): node name `nas01`, four decoy services with believable banners, the Synology login skin, and a JSON log file.

### Running it as a sandboxed service

Most OpenCanary guides start it as root. Instead, my systemd unit ([`pi/opencanary.service`](pi/opencanary.service)) runs it as the `opencanary` user and grants exactly one privilege, `CAP_NET_BIND_SERVICE`, so it can listen on ports below 1024. It also gets `NoNewPrivileges`, a read-only filesystem except its log folder, and a 200 MB memory cap.

<img src="screenshots/06-opencanary-running-as-opencanary.png" width="900">
<img src="screenshots/06b-fake-services-listening.png" width="800">

---

## Step 6: Wazuh Server Side

On the Wazuh server I:

1. Opened the agent ports to the honeypot only: `ufw allow from 192.168.0.204 to any port 1514:1515 proto tcp`
2. Created an agent group `honeypots` whose shared config ([`wazuh/agent.conf`](wazuh/agent.conf)) tells every honeypot agent to read the OpenCanary log as JSON. Any future honeypot just joins the group.

<img src="screenshots/07-wazuh-ufw-group-agentconf.png" width="800">
<img src="screenshots/07b-ufw-wazuh-204-added.png" width="800">

### Detection rules

Because OpenCanary writes JSON, Wazuh's built-in JSON decoder already splits every field (`data.src_host`, `data.logtype`, `data.logdata.USERNAME`...). No custom decoder was needed, only rules ([`wazuh/opencanary_rules.xml`](wazuh/opencanary_rules.xml)):

| Rule | Level | Trigger (OpenCanary logtype) | MITRE |
|---|---|---|---|
| 100300 | 6 | Any event from node `nas01` (base rule) | |
| 100301 | 8 | SSH connection (4000) | T1021.004 Remote Services: SSH |
| 100302 | 3 | SSH client version (4001) | |
| 100303 | 10 | SSH login attempt (4002) | T1110 Brute Force |
| 100304 | 6 | HTTP request (3000) | T1595 Active Scanning |
| 100305 | 10 | HTTP login on the fake NAS (3001) | T1110 Brute Force |
| 100306 | 10 | FTP login attempt (2000) | T1110 Brute Force |
| 100307 | 10 | Telnet login attempt (6001) | T1110 Brute Force |
| 100308 | 8 | Port scan (5001-5005, for a later portscan module) | T1046 Network Service Discovery |
| 100309 | 2 | OpenCanary's own status messages, kept out of the alert group | |
| **100310** | **12** | **6 honeypot events from the same `src_host` within 120 s** | **T1046, T1110** |

Rule 100310 is the correlation rule. It uses `if_matched_group opencanary` with `same_field src_host`, then stays quiet for 300 seconds so one noisy scanner produces one high alert instead of dozens.

### Testing the rules before going live

I fed a sample OpenCanary SSH login event to `wazuh-logtest`. It decoded every field and matched rule 100303 at level 10 with the MITRE Brute Force tag.

<img src="screenshots/08-logtest-100303.png" width="900">

## Step 7: Wazuh Agent on the Pi

I installed agent 4.14.11 (matching the manager) from the Wazuh apt repository, pinned it with `apt-mark hold` so an update can't put it ahead of the manager, and enrolled it into the `honeypots` group. After enrolling, I deleted the enrollment password file from the Pi.

<img src="screenshots/09-agents-dc01-nas01-active.png" width="900">

---

## Step 8: Attacking the Honeypot

From my Mac I tried to log in to the fake SSH three times, tried to log in to the fake NAS web page, and tried the fake FTP server. Every attempt was refused, as it should be.

<img src="screenshots/10a-fake-ftp-denied.png" width="700">

OpenCanary recorded everything, including the usernames and passwords I typed:

<img src="screenshots/11-opencanary-json-log.png" width="900">

## Step 9: The Alerts

Wazuh raised an alert for every stage: the SSH connection (100301), client version (100302), three SSH logins (100303), the NAS web login (100305), the FTP login (100306), and the level 12 burst rule (100310) on the sixth hit (see the screenshot under [Final Result](#final-result)).

The burst alert carries both MITRE techniques, and its `previous_output` field holds the earlier events that built up to it, so an analyst can see the whole chain from one alert.

<img src="screenshots/13a-burst-alert-mitre-ids.png" width="700">
<img src="screenshots/13-rule-100310-definition.png" width="800">

Every OpenCanary field is searchable in Wazuh, down to the attacker's browser:

<img src="screenshots/13b-http-request-alert-fields.png" width="700">

## Step 10: Does It Fit in 1 GB?

Yes. After 22 hours running OpenCanary and the Wazuh agent, the Pi used 346 MiB with 644 MiB available, and that includes the operating system.

<img src="screenshots/14-pi-memory-and-uptime.png" width="800">

## If This Alert Fired for Real

Nothing legitimate talks to `nas01`, so a level 12 burst alert means a device on my network is scanning or guessing passwords. My response would be:

1. **Identify the source.** Take `data.src_host` from the alert and look it up in the router's DHCP list and the Pi-hole query log to find which device it is and what it has been contacting.
2. **Check what it tried.** The OpenCanary fields show which services and which usernames and passwords it used. Real usernames from my network would point to stolen credentials, not a random bot.
3. **Look for other activity.** Search Wazuh for the same IP on the domain controller (failed logons, new accounts).
4. **Contain it.** Block the device at the router or pull it off the network, then rebuild or investigate it before letting it back on.
5. **Tune.** If it turns out to be something harmless (for example a network scanner app), document it and exclude that one host instead of raising the threshold for everyone.

---

## Problems Encountered

### 1. Logtest stopped at Phase 2

**Problem:** `wazuh-logtest` decoded the test event but showed no Phase 3, meaning no rule matched at all, not even the base rule.

<img src="screenshots/troubleshooting/00-logtest-no-phase3.png" width="800">

**Investigation:** Listing the rules folder showed the rules file didn't exist. I had edited it in nano but exited without saving.

<img src="screenshots/troubleshooting/01-rules-file-never-saved.png" width="800">

**Resolution:** I wrote the file with `sudo tee` and a heredoc instead of an editor, so the whole file lands in one step. Logtest then matched rule 100303.

<img src="screenshots/troubleshooting/02-rules-file-created-with-tee.png" width="800">

### 2. Agent couldn't reach the manager

**Problem:** The agent was installed and running but logged `ERROR: (1208): Unable to connect to enrollment service at 192.168.0.203:1515` every few minutes, and the dashboard showed no new agent.

<img src="screenshots/troubleshooting/03-agent-cant-reach-1515.png" width="900">

**Investigation:** `ufw status` on the server had no rule for 192.168.0.204. I had pasted a multi-line block that started with `sudo ufw allow ...`. sudo asked for my password partway through the paste, and the password prompt consumed the next pasted line, so the firewall command never ran.

**Resolution:** I added the rule by itself and checked it. From then on, I ran `sudo -v` (validate: ask for the password once, run nothing) before pasting any block, so a prompt can never swallow a line.

### 3. "Invalid password" on enrollment

**Problem:** Once the port was open, the error changed to `Invalid password. Unable to add agent`.

<img src="screenshots/troubleshooting/04-invalid-enrollment-password.png" width="900">

**Investigation:** The enrollment password stored on the Pi didn't match the one on the Wazuh server. A quick `grep -c` showed it wasn't the placeholder text from my notes, so it was a wrong or mistyped value.

**Resolution:** I wrote the enrollment password from my password manager into the agent's `authd.pass` and restarted the agent, and it connected.

<img src="screenshots/troubleshooting/06-agent-connected-cropped.png" width="900">

The screenshot I took of that fix showed the enrollment password in the command line (the version above is cropped). I treated it as exposed and rotated it on the server (`openssl rand -base64 24`). Agents that are already enrolled don't need it again, so nothing broke. I also deleted `authd.pass` from the Pi once it had enrolled.

### 4. A leak check that found itself

**Problem:** While cleaning up, I wanted to be sure no SSH private key had ended up on the Pi by mistake. I checked without printing anything secret: `wc -c` on the password file, then `grep -c "PRIVATE KEY"` on the file and on the sudo log (`journalctl _COMM=sudo`). The file was clean, but the sudo log returned **1** match.

<img src="screenshots/troubleshooting/05-leak-check-false-positive.png" width="700">

**Investigation:** I treated it as a real leak and rotated first: a new SSH key in Bitwarden, `authorized_keys` replaced on the Pi, the new key tested in a separate window, the old key deleted, and the journal rotated and vacuumed.

<img src="screenshots/15-ssh-with-new-honeypot-key.png" width="800">
<img src="screenshots/16-journal-wiped-old-key-gone.png" width="900">

A day later, while proofreading this write-up, something didn't add up: I knew I had never pasted a private key anywhere. My password manager doesn't even make that easy. So I went back to where the match came from. sudo logs every command it runs, and one of those commands was my own check: `sudo grep -c "PRIVATE KEY" /var/ossec/etc/authd.pass`. The search had found its own footprint in the audit log. It was a false positive.

**Resolution:** No harm done, since rotating a key costs a few minutes, and I corrected this write-up. The lesson is the useful part: when you search a log for a string, make sure your own search (or anything you ran with that string) can't be what matches. Searching for something that only a real key contains (for example `-----BEGIN OPENSSH`), or excluding lines with `COMMAND=.*grep`, would have avoided it.

### 5. "REMOTE HOST IDENTIFICATION HAS CHANGED!"

**Problem:** When I SSHed to port 22 to attack the honeypot, my Mac refused with a possible man-in-the-middle warning.

<img src="screenshots/17-host-key-changed-warning.png" width="800">

**Investigation:** On first boot, the real `sshd` was on port 22, and my Mac saved its host key. Port 22 now belongs to OpenCanary, which presents a different key. SSH host key checking did exactly its job: a different server was answering on the same address.

**Resolution:** I removed the stale entry with `ssh-keygen -R 192.168.0.204`. The entry for the real SSH on 2222 is stored separately and stayed. It's also a good reminder that a decoy can't perfectly impersonate a host someone has already connected to.

---

## Security Notes

* No real credentials are in this repo or its screenshots. The passwords visible in the OpenCanary log are junk I typed at the honeypot.
* The enrollment password was rotated after it appeared in a screenshot (Problem 3). The SSH key was rotated as a precaution (Problem 4).
* The honeypot's real SSH is unreachable from anything but my admin devices, and the honeypot service has no root access.

## Lessons Learned

* **Check each step's output before moving on.** Two failures (the unsaved file and the missing firewall rule) were silent until a later step depended on them.
* **Screenshots and logs leak secrets.** A leading space keeps a command out of shell history, but sudo still logs it, and a screenshot captures whatever is on screen.
* **Make sure a check can't match itself.** My leak search hit the audit log entry of the search itself. Verify a surprising result before acting on it, even when acting is cheap.
* **Rotate anything that touched a screenshot or a log.** It takes minutes and closes the question for good.
* **Test detections offline first.** `wazuh-logtest` proved the rules before any real traffic, which made the later agent problems easier to isolate.
* **Least privilege costs almost nothing.** The sandboxed service took a few extra lines over running it as root.

## Next Steps

* Turn on OpenCanary's port scan module (needs rsyslog and legacy iptables on Debian 13) so `nmap` sweeps trigger rule 100308.
* Plant honeytokens on the domain controller (fake credentials or shares that point at `nas01`).
* Feed honeypot alerts into a local LLM triage and daily SOC briefing.
* Move the honeypot onto its own VLAN once the dedicated OPNsense firewall is in place.

## Files

| Path | What it is |
|---|---|
| [`pi/10-hardening.conf`](pi/10-hardening.conf) | Real SSH on 2222, key-only |
| [`pi/configure-opencanary.py`](pi/configure-opencanary.py) | Turns the default OpenCanary config into the fake NAS |
| [`pi/opencanary.service`](pi/opencanary.service) | Sandboxed systemd unit |
| [`wazuh/agent.conf`](wazuh/agent.conf) | Shared config for the `honeypots` agent group |
| [`wazuh/opencanary_rules.xml`](wazuh/opencanary_rules.xml) | Detection rules 100300-100310 |
