# Raspberry Pi Honeypot with OpenCanary and Wazuh

Nothing on my network has a reason to talk to this Raspberry Pi. It pretends to be a Synology NAS, so every login attempt is worth an alert. I attacked it from my own Mac, and Wazuh caught every login I tried and tied the activity together into one level 12 alert.

<img src="screenshots/01-alert-list.png" width="900">

## Why I Built This

I've been building my own homelab as an attempt to make an enterprise network at home with things I already have. I've taken certifications, and plan on taking more, but hands-on learning is what matters for real-world work. A honeypot is something I'd expect a real enterprise network to use: nothing legitimate should ever touch it, so anyone who does is either lost or looking for something to break into. My build is simple, but the idea is there.

## How It Works

```
 attacker on my LAN
     │  tries SSH, FTP, Telnet or the web login
     ▼
 nas01: Raspberry Pi 5 running OpenCanary
     │  Wazuh agent ships every event
     ▼
 Wazuh SIEM: my custom rules raise the alerts
```

This is what an intruder would find:

<img src="screenshots/02-fake-nas-login.png" width="700">

I wrote the [Wazuh rules](wazuh/opencanary_rules.xml) that turn each event into an alert tagged with MITRE ATT&CK. One login attempt is a level 10. Six events from the same address within two minutes become a level 12, and that alert carries the earlier events with it, so an analyst can see what led up to it in one place. (The password in it is junk I typed at the honeypot.)

<img src="screenshots/03-level-12-alert.png" width="650">

A honeypot is a machine you expect someone to attack, so I didn't want it running as root. OpenCanary runs as [its own limited user](pi/opencanary.service) with one extra privilege, which lets it listen on the low port numbers that real services use. The real SSH is on a different port, accepts keys only, and is open only to my own devices.

<img src="screenshots/04-running-without-root.png" width="800">

## The Honeypot That Went Quiet

I installed the Wazuh agent on the Pi and it started normally, but the honeypot never showed up in the dashboard. A honeypot that can't raise an alert is just a computer with bad passwords, so nothing else mattered until this worked.

The agent's log showed where it was stuck. It couldn't reach the Wazuh server on port 1515, the port new agents use to sign up:

<img src="screenshots/05-agent-cant-connect.png" width="850">

The agent was running and the address was right, so I checked the firewall on the server. The rule to let the Pi in wasn't there, even though I had pasted it in earlier.

I had pasted several commands at once, starting with one that used `sudo`. It stopped to ask for my password, and **the password prompt swallowed the next line I'd pasted**, which was the firewall rule. It never ran, and nothing told me so.

I added the rule on its own, checked that it was there, and the Pi could reach the server. After I fixed a wrong sign-up password too, it appeared in the dashboard. Now I run `sudo -v` first, which asks for the password up front, so there's no prompt waiting to eat a command.

## If This Alert Fired for Real

1. **Identify the source.** Look up the address from the alert in the router's device list and the Pi-hole query log, to find out which device it is and what else it has been contacting.
2. **Check what it tried.** The alert shows the usernames and passwords used. Real usernames from my network would point to stolen credentials, not a random bot.
3. **Look for other activity.** Search Wazuh for the same address on the domain controller, such as failed logons or new accounts.
4. **Contain it.** Take the device off the network, then investigate or rebuild it before letting it back on.
5. **Tune.** If it was harmless, exclude that one device instead of raising the threshold for everyone.

## What I Learned

* **Check each step before moving on.** The missing firewall rule wasn't the only quiet failure. I also closed a rules file without saving it, and only found out when a test didn't match anything.
* **Test a detection before trusting it.** Feeding Wazuh a sample event first proved the rule worked, so when the agent wouldn't connect, I knew the rules weren't the problem.
* **A match isn't proof.** While checking my logs, I got a hit that turned out to be my own search command. Look at what matched before deciding what it means.
* **Security warnings can be right for a harmless reason.** My Mac refused to connect to the fake SSH because the server's identity had changed. It had, because I'd put a decoy where the real one used to be.

## What's Next

* Test the Telnet and port scan rules. They're written, but I haven't fired them yet.
* Plant fake credentials on my domain controller that lead to the honeypot.
* Move the honeypot onto its own VLAN once my dedicated firewall is in place.

## Under the Hood

Raspberry Pi 5 (1 GB), OpenCanary 0.9.10, and Wazuh 4.14.11 on a repurposed 2011 MacBook Pro. After 22 hours, the whole Pi was using 346 MiB of memory.

| File | What it does |
|---|---|
| [`wazuh/opencanary_rules.xml`](wazuh/opencanary_rules.xml) | My detection rules |
| [`wazuh/agent.conf`](wazuh/agent.conf) | Tells Wazuh to collect the honeypot log |
| [`pi/configure-opencanary.py`](pi/configure-opencanary.py) | Turns OpenCanary into the fake NAS |
| [`pi/opencanary.service`](pi/opencanary.service) | Runs it without root |
| [`pi/10-hardening.conf`](pi/10-hardening.conf) | Locks down the real SSH |
