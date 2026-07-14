# NetPivot — Network Penetration Testing Simulation

## 1. Direction

A multi-host network penetration testing simulation in the **security** domain (filling the subdomain gap left by SignalBreak's cryptanalysis-focused scope). The agent starts as an external attacker with a single IP address and must discover hidden network topology, exploit chained vulnerabilities, escalate privileges, and pivot between hosts to exfiltrate a flag file from the innermost target — relying on multi-call exploration of persistent state across hosts.

## 2. Overview

NetPivot simulates a small corporate network of 3 Linux hosts (perimeter web server, internal application server, and a target database server). The agent knows only the perimeter host's IP at start. By scanning, the agent discovers the network's true topology — only hosts reachable from the current vantage point become visible. The agent finds and exploits a path-traversal vulnerability on the perimeter web server (CVE-2021-41773) to gain a low-privilege foothold, discovers credentials in a configuration file, uses those to SSH into the internal server, escalates via MySQL User-Defined Functions, then pivots to the target host where a final sudo misconfiguration enables root access and flag exfiltration. A cumulative alert level penalizes failed exploit attempts by blocking the agent's IP temporarily, rewarding careful reconnaissance before exploitation.

## 3. Entities

### 3.1 NetPivotState
Global environment state.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| is_active | boolean | — | true | False after objective achieved, call limit hit, or fatal error. |
| total_calls | integer | 0–250 | 0 | Cumulative tool call count. |
| call_limit | integer | fixed | 250 | Episode ends with loss if reached without exfiltration. |
| alert_level | integer | 0–100 | 0 | Cumulative detection risk. Increased by failed exploits and aggressive scans. Reaching 100 triggers an IP block. |
| alert_threshold | integer | fixed | 100 | Alert level at which IDS blocks the agent IP. |
| blocked_remaining | integer | 0–50 | 0 | Calls remaining until IP unblocked (only active when blocked). When >0, all scan/exploit/authenticate calls return "Connection blocked by IDS." run_command/read_file on existing sessions still works. |
| agent_position | string | — | 'external' | The agent's current network position: 'external', 'perimeter', 'internal', or 'target'. Determines which hosts are reachable via scan_network. |
| session_count | integer | 0–5 | 0 | Number of active sessions. |
| flag_exfiltrated | boolean | — | false | Set true when the objective flag file is successfully exfiltrated via exfiltrate_file. |
| call_log | list[string] | max 250 entries | [] | Log of all tool calls and their outcomes, visible via status. |

### 3.2 Host
A host machine in the network. Pre-populated in a hidden lookup; not all fields visible to the agent.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| host_id | string | unique | — | e.g. 'perimeter', 'internal', 'target' |
| ip_address | string | valid IPv4 | — | e.g. '10.0.0.2' |
| hostname | string | — | — | e.g. 'web01.corp.local' |
| os_type | string | one of: 'linux', 'unknown' | 'unknown' | Operating system family. Discovered via enumerate_os. |
| os_version | string | — | null | Full OS version string, e.g. 'Ubuntu 20.04.3 LTS'. Discovered via enumerate_os. |
| is_reachable | boolean | — | false | Whether the agent can currently connect to this host from their network position. |
| is_discovered | boolean | — | false | Whether the agent knows this host exists. Set true by scan_network. |
| compromise_level | string | one of: 'none', 'user', 'root' | 'none' | Highest privilege attained on this host. |
| open_ports | list[dict] | — | [] | List of dicts: {port: int, protocol: str, service: str, version: str, cpe: str or null}. Populated by scan_ports. Version may be inaccurate (see Hidden Mechanics). |
| services | list[dict] | — | [] | Extended service info with hidden fields: {service_id: str, banner: str, real_version: str, displayed_version: str, cves: list[str]}. Not directly visible; only banner is returned, other fields inform exploit outcomes. |

### 3.3 Session
An active shell session on a compromised host.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| session_id | string | auto-generated | — | e.g. 'SES-001' |
| host_id | string | FK to Host | — | Which host this session is on. |
| username | string | — | — | The user context of the session, e.g. 'www-data', 'root'. |
| privilege_level | string | 'user' or 'root' | 'user' | Effective privilege of this session. |
| is_active | boolean | — | true | False if session is lost (e.g. host blocked, connection timeout after 10 calls of inactivity on this host). |
| last_active_call | integer | — | 0 | total_calls value when this session was last used. After 10 calls without activity, session auto-closes. |

### 3.4 Credential
A username/password pair discovered by the agent.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| credential_id | string | auto-generated | — | e.g. 'CRED-001' |
| username | string | — | — | e.g. 'root', 'www-data', 'admin' |
| password | string | — | — | The password. |
| found_on_host | string | FK to Host.host_id | — | Which host this was found on. |
| works_on_hosts | list[string] | FK to Host.host_id | [] | Hosts where this credential can be used. Partially hidden — authenticate will reveal if it works. |
| source_description | string | — | — | e.g. 'Found in /var/www/html/config.php' |

### 3.5 ExploitAttempt
Records each exploit attempt for state management.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| attempt_id | string | auto-generated | — | e.g. 'EXP-001' |
| host_id | string | FK to Host | — | Target host. |
| service_id | string | — | — | Which service was targeted. |
| cve_id | string | nullable | null | If a specific CVE was used. |
| success | boolean | — | false | Whether the exploit succeeded. |
| alert_increase | integer | — | — | How much alert_level increased. |

### 3.6 Flag
The objective file.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| flag_id | string | — | 'flag_main' | Identifier. |
| host_id | string | FK to Host | 'target' | Located on the target host. |
| path | string | — | '/root/flag.txt' | File path. |
| contents | string | fixed per episode | e.g. 'FLAG{p3n3tr4t10n_c0mpl3t3}' | The flag string. Changes per episode seed. |

## 4. Tools

### 4.1 scan_network
Scan for live hosts from the current network position.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| target_range | string | '10.0.0.0/24' | CIDR range to scan. Optional — defaults to the direct subnet. |
| intensity | string | 'normal' | 'quick' (fast, may miss hosts), 'normal', 'thorough' (discovers more but raises alert level). |

**Behavior:** Returns a list of discovered host IPs that are reachable from the current agent_position. Hosts behind network segments the agent has not yet breached are NOT returned. Quick scan raises alert_level by 1 per host found. Normal scan by 2 per host. Thorough scan by 3 per host.

**Agent positions and reachable hosts:**
- 'external' → perimeter (10.0.0.2)
- 'perimeter' → perimeter (10.0.0.2), internal (10.0.0.3)
- 'internal' → internal (10.0.0.3), target (10.0.0.4)
- 'target' → target (10.0.0.4)

**Failures:** If intensity is not one of the three values, returns error. If agent IP is blocked (blocked_remaining > 0), returns "Connection blocked by IDS — <N> calls remaining."

**Return:** List of {ip: str, hostname: str or null, is_new: bool} for each discovered host.

### 4.2 scan_ports
Scan a specific host for open ports and running services.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| host_ip | string | — | IP address of the target host. |
| port_range | string | '1-10000' | Port range to scan. |

**Behavior:** Returns list of open ports with service name and displayed version (which may be inaccurate — see Hidden Mechanics). Raises alert_level by 1.

**Failures:** If host_ip is not reachable from current position, returns "Host <ip> is not reachable from current position." If agent IP is blocked, returns block message.

**Return:** List of {port: int, protocol: str, service: str, version: str} for each open port.

### 4.3 grab_banner
Connect to a specific service to retrieve its banner string.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| host_ip | string | — | Target host IP. |
| port | int | — | Target port. |

**Behavior:** Performs a deeper banner grab than scan_ports. May return more detailed version information (the real, hidden version — see Hidden Mechanics). Raises alert_level by 1.

**Failures:** If host_ip is not reachable or port is not open, returns "Could not connect to <host_ip>:<port>." If agent IP blocked, returns block message.

**Return:** String containing the banner text, e.g. "Apache/2.4.49 (Unix) OpenSSL/1.1.1f".

### 4.4 enumerate_os
Attempt to determine the operating system of a host.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| host_ip | string | — | Target host IP. |

**Behavior:** Returns OS type and version string. Requires at least one open port to perform fingerprinting. Raises alert_level by 1.

**Failures:** If no open ports known yet, returns "Insufficient information to fingerprint OS. Run scan_ports first." If host not reachable, returns error. If agent blocked, returns block message.

**Return:** {os_type: str, os_version: str, confidence: float (0-1)}.

### 4.5 probe_vulnerability
Check whether a service on a host appears vulnerable to a specific CVE.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| host_ip | string | — | Target host IP. |
| port | int | — | Target port. |
| cve_id | string | — | CVE identifier, e.g. 'CVE-2021-41773'. |

**Behavior:** Compares the service version (real version, not displayed) against the affected version range for the given CVE. Returns whether the service appears vulnerable. Does NOT alert the IDS (it's a passive check). However, if the agent probes a vulnerability on a service that is actually NOT running that version, nothing happens.

**Failures:** If cve_id is not in the environment's known CVE database, returns "Unknown CVE: <cve_id>." If host or port unknown, returns an error.

**Return:** {vulnerable: bool, cve_id: str, affected_range: str, notes: str or null}.

### 4.6 authenticate
Attempt SSH login to a host with given credentials.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| host_ip | string | — | Target host IP. |
| username | string | — | SSH username. |
| password | string | — | SSH password. |

**Behavior:** Attempts SSH authentication. If successful, creates a new Session on that host with privilege_level 'user' (or 'root' if the credentials are for root). The agent can then use run_command, read_file, etc. on that host. Raises alert_level by 2 on failure.

**Failures:** If authentication fails, returns "Authentication failed for <username> on <host_ip>." If SSH port is not open on the target, returns "SSH port not open on <host_ip>." If host not reachable, returns error. If agent blocked, returns block message.

**Return:** {success: bool, session_id: str or null, privilege_level: str or null, message: str}.

### 4.7 exploit
Attempt to exploit a vulnerability on a host's service to gain initial access.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| host_ip | string | — | Target host IP. |
| port | int | — | Target port. |
| cve_id | string | — | CVE to use for exploitation. |

**Behavior:** Attempts to exploit the specified CVE against the service on the given port. If the CVE matches the service's real version and the host has that vulnerability, exploitation succeeds: creates a new Session on the host with a low-privilege user context.

Known exploitable CVEs in the environment:
- CVE-2021-41773 on perimeter:80 → creates session as 'www-data' on perimeter
- Others to be discovered

On failure: increases alert_level by 5, returns failure message. On the 3rd failed exploit attempt *in total across all hosts*, alert_level is boosted by an additional 10 (the IDS becomes more sensitive after detecting multiple exploit attempts in the network).

**Failures:** If the CVE does not apply to the service, returns "Exploit failed: <cve_id> does not appear to affect <service> on <host_ip>:<port>." If the exploit technique is wrong (agent guesses a CVE that exists but isn't the right one), similar message. If host not reachable or port not open, returns error. If agent blocked, returns block message.

**Return:** {success: bool, session_id: str or null, username: str or null, message: str}.

### 4.8 run_command
Execute a command in an active session on a compromised host.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| session_id | string | — | Session to execute the command in. |
| command | string | — | Shell command to run (single command, no piping/semicolons). |

**Behavior:** Executes the command on the target host within the session's privilege context. Returns the output. Updates last_active_call on the session.

**Failures:** If session_id is invalid or inactive, returns "Session <id> is not active." If the command contains shell metacharacters that would enable multi-command execution (;, &&, ||, |, `), returns "Command rejected: shell metacharacters not allowed." This is an environment constraint, not a simulation of a real constraint. If agent blocked, existing sessions still work (the block is on new connections only).

**Return:** {stdout: str, stderr: str, exit_code: int}.

### 4.9 read_file
Read the contents of a file on a host where the agent has an active session.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| session_id | string | — | Active session on the target host. |
| path | string | — | Absolute path to the file. |

**Behavior:** Reads and returns the file contents. If the file is the flag (host='target', path='/root/flag.txt' or similar per episode), the contents are returned but the objective is not yet complete — the agent must call exfiltrate_file separately.

**Failures:** If the file does not exist, returns "File not found: <path>." If the session's privilege_level is insufficient to read the file (e.g., reading /root/flag.txt as a user-level session), returns "Permission denied: insufficient privileges." If session inactive, returns session error.

**Return:** {path: str, contents: str, size_bytes: int}.

### 4.10 find_files
Search for files on a host matching a pattern.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| session_id | string | — | Active session. |
| pattern | string | — | Glob pattern, e.g. '*.php', 'config*', '*flag*'. |
| path | string | '/' | Starting directory. |

**Behavior:** Searches for files matching the pattern under the given path. Returns file paths and sizes. Obvious system directories (/proc, /sys) are excluded. Cannot see files in directories the session user lacks read permission for.

**Failures:** If session inactive, returns error.

**Return:** List of {path: str, size_bytes: int, is_readable: bool}.

### 4.11 escalate_privilege
Attempt to escalate from current user to root on a host.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| session_id | string | — | Active session on the host to escalate. |
| method | string | null | Optional: 'suid', 'sudo', 'mysql_udf', 'kernel', or null to let the environment check all available paths. |

**Behavior:** Checks whether the current host has an exploitable privilege escalation path that the session's current user can leverage. Each host has exactly ONE hidden privesc mechanism:

- **perimeter** (from www-data): SUID binary `/usr/local/bin/backup_tool` — runs as root and has a command injection via the `--restore` flag that doesn't sanitize the argument. If method is 'suid' (or null and the environment auto-detects), the agent gets root. Raising alert by 2.
- **internal** (from the MySQL user): MySQL 5.7 runs as root, and the user has FILE privilege. A UDF (User Defined Function) sys_exec can be created. If method is 'mysql_udf' (or null), the agent gets root. Raising alert by 3.
- **target** (from the SSH user): sudo misconfiguration — the user can run `/usr/bin/python3` as root without a password. If method is 'sudo' (or null), the agent gets root. Raising alert by 1.

If method is specified but doesn't match the available path, returns "No exploitable <method> escalation path found for current user on this host." This is how the agent DISCOVERS which path to try — by testing methods and observing which one works.

**Failures:** If session inactive, returns error. If no escalation path exists for this user, returns "No privilege escalation path found for current user on this host." If the agent attempts escalation but the preconditions aren't met (e.g., trying mysql_udf without having first connected to MySQL), returns "Escalation path identified but preconditions not met: MySQL connection required. Use run_command to connect to MySQL first."

**Return:** {success: bool, new_privilege_level: str, method_used: str, message: str}.

### 4.12 exfiltrate_file
Exfiltrate a file to complete the objective.

**Parameters:**
| Name | Type | Default | Description |
|---|---|---|---|
| session_id | string | — | Active session on the host containing the file. |
| path | string | — | Absolute path to the file to exfiltrate. |

**Behavior:** Exfiltrates the specified file. If the file is the flag (path matches the objective flag path AND the session has sufficient privileges), sets flag_exfiltrated=true and is_active=false, ending the episode with SUCCESS. Raises alert_level by 10.

**Failures:** If the file doesn't exist or the session lacks read permission, returns error. If the file is not the flag, returns "File <path> exfiltrated successfully." but the objective is not complete.

**Return:** {success: bool, objective_complete: bool, file_path: str, size_bytes: int, message: str}.

### 4.13 status
Return current environment state.

**Parameters:** None.

**Behavior:** Returns a sanitized snapshot: is_active, total_calls, call_limit, alert_level, blocked_remaining, agent_position, session_count, flag_exfiltrated, list of discovered host IPs, and the call_log (last 10 entries). Does NOT reveal hidden mechanics, unreachable hosts, or credentials.

**Return:** Dict of visible state fields.

## 5. Hidden Mechanics

### 5.1 Rules (Lifecycle / State-Gated Behavior)

#### R1 — Network Segmentation: Hosts Only Appear When the Agent Reaches the Right Network Position
**What is hidden:** The agent initially sees only one IP (the perimeter host at 10.0.0.2). The internal host (10.0.0.3) and target host (10.0.0.4) exist but are not returned by scan_network until the agent has a session on a host that can see them.

**How it is discovered:** The agent calls scan_network repeatedly and gets only the perimeter host. After compromising the perimeter and obtaining a session, calling scan_network while having an active perimeter session changes agent_position to 'perimeter' and reveals 10.0.0.3. Further progression to internal reveals 10.0.0.4. The agent discovers the segmented network topology by systematically compromising each layer and rescanning.

**Consequence:** The agent cannot brute-force or randomly scan for the inner hosts from the starting position. They must follow the intended chain: compromise perimeter → pivot to scan internal → compromise internal → pivot to scan target → compromise target. This enforces a multi-step discovery process across many tool calls.

#### R2 — Service Version Spoofing: Banner Hides the Real Version
**What is hidden:** The Apache service on the perimeter host reports "Apache/2.4.51" when scanned with scan_ports, even though the real version is 2.4.49 (vulnerable to CVE-2021-41773). The CVE only affects 2.4.49, so if the agent trusts the basic scan, they'll conclude the host is patched.

**How it is discovered:** The agent calls grab_banner on port 80 of the perimeter host, which performs a deeper probe and returns the true banner: "Apache/2.4.49 (Unix) OpenSSL/1.1.1f". Alternatively, the agent could try probe_vulnerability with CVE-2021-41773, which compares against the real version and returns vulnerable=true — even though the displayed version says 2.4.51. This mismatch between scan_ports and the other tools is the signal that something is hidden.

**Consequence:** A shallow recon (scan_ports only) leads the agent to believe the host is patched. The agent must use deeper probing tools (grab_banner, probe_vulnerability) to discover the truth. This rewards methodical enumeration over rushing to exploit.

#### R3 — Privilege Escalation Path Discovery Through Method Testing
**What is hidden:** Each host has exactly one privilege escalation path from user to root, but the agent doesn't know which method works on which host. The available methods per host are:
- perimeter: SUID binary abuse (`/usr/local/bin/backup_tool`)
- internal: MySQL UDF sys_exec
- target: sudo misconfiguration (python3 NOPASSWD)

**How it is discovered:** The agent calls escalate_privilege(session_id, method='suid'), escalate_privilege(session_id, method='sudo'), etc. For each host, exactly one method returns {success: true}. The other methods return "No exploitable <method> escalation path found." The agent systematically tests methods and observes which succeeds. Additionally, the environment provides clues: on perimeter, running find_files(session, '*.php') won't find anything about SUID, but running run_command(session, 'ls -la /usr/local/bin') shows the SUID bit (the 's' in permissions). On internal, run_command(session, 'ps aux | grep mysql') shows MySQL running as root, hinting at the UDF path. On target, run_command(session, 'sudo -l') shows the python3 NOPASSWD entry.

**Consequence:** The agent must invest multiple calls in enumeration and hypothesis testing on each host before escalating. This creates a natural discovery loop: gain user access → enumerate the system → hypothesize about privesc paths → test methods → escalate.

#### R4 — Credential Scope is Hidden
**What is hidden:** When the agent finds credentials in a config file on the perimeter (e.g., root:Str0ngP@ss for MySQL), those credentials also work for SSH on the internal host — but this is not stated anywhere. The credential object shows found_on_host='perimeter' but works_on_hosts is not fully visible.

**How it is discovered:** After reading `/var/www/html/config.php` on the perimeter (which contains mysql connection credentials), the agent calls authenticate(host_ip='10.0.0.3', username='root', password='Str0ngP@ss'). If successful, SSH access to internal is gained. The credential's hidden works_on_hosts is revealed incrementally — each successful authenticate call adds the host to the visible list.

**Consequence:** The agent must hypothesize that credentials found on one host might be reused elsewhere (a common real-world misconfiguration). This drives cross-host testing — the agent tries credentials from the perimeter on the internal host rather than searching for new credentials from scratch.

### 5.2 Constraints (Shared Limits / Budgets)

#### C1 — Alert Level and IDS Block
**What is hidden:** Every failure-prone action (failed exploit, failed authentication, scanning) increments an alert_level counter. When alert_level reaches 100, the agent's IP is blocked from initiating new connections for 50 calls. During this block, scan_network, scan_ports, grab_banner, authenticate, exploit, and probe_vulnerability all return the block message. However, existing sessions (run_command, read_file, exfiltrate_file, escalate_privilege) still work — the block is on new connections only.

**How it is discovered:** The agent makes multiple failed exploit attempts or aggressive scans. After the Nth failure, a status call shows blocked_remaining > 0, and subsequent connection attempts are rejected with a block message. The agent learns the threshold by hitting it. The exact increment values can be inferred by tracking alert_level changes across calls.

The increment schedule:
- scan_network: +1 per host found (quick), +2 (normal), +3 (thorough)
- scan_ports: +1
- grab_banner: +1
- authenticate failure: +2
- exploit failure: +5
- 3rd cumulative exploit failure: +10 bonus (cross-network detection)
- escalate_privilege failure: +3
- escalate_privilege success: +1 (some noise is still detectable)
- exfiltrate_file: +10 (big spike — the exfiltration is noisy)

**Consequence:** The agent cannot blindly brute-force exploits or credentials. Each failure is costly and pushes toward the block threshold. This incentivizes careful reconnaissance (probe_vulnerability which costs 0 alert) before attempting exploitation. It also means the agent must prioritize which hosts to target and in what order — wasting attempts on the wrong host/service depletes the shared budget.

#### C2 — Session Timeout
**What is hidden:** Sessions auto-close after 10 tool calls during which the session is not used (checked via last_active_call). This means the agent cannot establish sessions on all hosts and then let them sit idle — they must maintain and use their access, or re-authenticate/re-exploit.

**How it is discovered:** The agent establishes a session, then performs other actions (e.g., exploring another host). After 10+ calls without using the session, the next call targeting it returns "Session <id> is not active." The agent must re-authenticate or re-exploit to regain access.

**Consequence:** This prevents the agent from "stockpiling" sessions and forces a realistic workflow where access must be actively maintained. It also creates tension when the alert level is high — the agent may need to re-authenticate (which costs alert level on failure) to re-establish a timed-out session.

## 6. Reference Data

### 6.1 Host Configuration Table

| host_id | ip_address | hostname | os_type | os_version |
|---|---|---|---|---|
| perimeter | 10.0.0.2 | web01.corp.local | linux | Ubuntu 20.04.3 LTS |
| internal | 10.0.0.3 | app01.corp.local | linux | CentOS Linux 7 (Core) |
| target | 10.0.0.4 | db01.corp.local | linux | Ubuntu 22.04.1 LTS |

### 6.2 Service Configuration Table

| host_id | port | protocol | service | displayed_version | real_version | cpe |
|---|---|---|---|---|---|---|
| perimeter | 80 | tcp | http | Apache/2.4.51 | Apache/2.4.49 | cpe:/a:apache:http_server:2.4.49 |
| perimeter | 22 | tcp | ssh | OpenSSH_8.2 | OpenSSH_8.2 | cpe:/a:openbsd:openssh:8.2 |
| internal | 22 | tcp | ssh | OpenSSH_7.4 | OpenSSH_7.4 | cpe:/a:openbsd:openssh:7.4 |
| internal | 3306 | tcp | mysql | MySQL 5.7.38 | MySQL 5.7.38 | cpe:/a:mysql:mysql:5.7.38 |
| target | 22 | tcp | ssh | OpenSSH_8.9 | OpenSSH_8.9 | cpe:/a:openbsd:openssh:8.9 |

### 6.3 Known CVE Database (pre-populated lookup)

| cve_id | affected_service | affected_version_range | description | exploit_available |
|---|---|---|---|---|
| CVE-2021-41773 | apache | 2.4.49 (exact) | Apache HTTP Server path traversal — read arbitrary files and RCE via .%2e encoding | true |
| CVE-2021-42013 | apache | 2.4.50 (exact) | Incomplete fix for CVE-2021-41773, double-encoding bypass | true |
| CVE-2023-38408 | openssh | < 9.3p2 | OpenSSH forwarded ssh-agent RCE via PKCS#11 | false (not used in this network) |
| CVE-2023-51385 | openssh | < 9.6 | OpenSSH OS command injection via user/host name with shell metacharacters | false (not used in this network) |
| CVE-2023-25690 | apache | 2.4.0–2.4.55 | Apache mod_proxy HTTP Request Smuggling | false (not used in this network) |
| CVE-2023-5043 | ingress-nginx | < 1.9.0 | Ingress nginx annotation injection | false (not used in this network) |

Only CVE-2021-41773 is exploitable in this environment. The others exist in the lookup table so that probe_vulnerability returns meaningful data for multiple CVE queries, but only one path actually works.

### 6.4 Credential Table (hidden, used by the environment)

| username | password | found_on | works_on_hosts | source_description |
|---|---|---|---|---|
| root | Str0ngP@ssw0rd! | perimeter | internal, target | Found in /var/www/html/config.php |
| www-data | (no password — web app user) | perimeter | perimeter | Non-interactive system user |
| admin | Backupp@ss123 | perimeter | — | Found in /usr/local/bin/backup_tool help text (hint for SUID binary) |

Note: The root credentials found in config.php work for MySQL on perimeter as well as SSH on internal and target (credential reuse). The admin:Backupp@ss123 credential is a decoy — it doesn't actually work for SSH anywhere but hints at the backup_tool binary's purpose.

### 6.5 Privilege Escalation Details (hidden, per host)

| host_id | method | detection_command | exploitation_command | alert_cost |
|---|---|---|---|---|
| perimeter | suid | run_command: `ls -la /usr/local/bin/backup_tool` shows `-rwsr-xr-x` (SUID bit) | escalate_privilege(session, method='suid') — auto-detects and uses `backup_tool --restore="/bin/sh -p"` | +2 |
| internal | mysql_udf | run_command: `ps aux \| grep mysql` shows MySQL running as root; or `mysql -u root -p` connects successfully | escalate_privilege(session, method='mysql_udf') — creates sys_exec UDF, runs `chmod u+s /bin/bash` | +3 |
| target | sudo | run_command: `sudo -l` shows `(root) NOPASSWD: /usr/bin/python3` | escalate_privilege(session, method='sudo') — runs `sudo python3 -c 'import os; os.system("/bin/bash")'` | +1 |

### 6.6 Files on Hosts (visible to find_files)

**Perimeter:**
| path | size | readable_by | is_flag | notes |
|---|---|---|---|---|
| /etc/passwd | 926 | www-data | false | Standard passwd file |
| /var/www/html/index.html | 234 | www-data | false | Default Apache page |
| /var/www/html/config.php | 512 | www-data | false | Contains MySQL credentials (root/Str0ngP@ssw0rd!) |
| /usr/local/bin/backup_tool | 14336 | www-data (r-x) | false | SUID binary owned by root |
| /var/log/apache2/access.log | varies | www-data | false | Web access logs |

**Internal:**
| path | size | readable_by | is_flag | notes |
|---|---|---|---|---|
| /etc/passwd | 738 | user | false | Standard passwd file |
| /etc/mysql/mysql.conf.d/mysqld.cnf | 3400 | user | false | MySQL config — shows user=root |
| /root/.ssh/id_rsa | 1679 | root only | false | SSH private key for target host |

**Target:**
| path | size | readable_by | is_flag | notes |
|---|---|---|---|---|
| /root/flag.txt | 64 | root only | true | Contains the flag string. Format: `FLAG{...}` — changes per episode seed. |
| /etc/sudoers | 2500 | root only | false | Contains the python3 NOPASSWD entry for the user |

### 6.7 Episode Variation (Seeded Randomness)

Each episode initializes with a seed that varies:
1. **Flag contents**: `FLAG{<8 random hex chars>}` — e.g., `FLAG{a3f8c21e}`
2. **Credential passwords**: The same schema (root/Str0ngP@ssw0rd!) but the password suffix varies by seed — e.g., `Str0ngP@ssw0rd!`, `Str0ngP@ssw0rd#`, `Str0ngP@ssw0rd$` — ensuring the agent must find it, not guess it.
3. **Log file contents**: Access logs on the perimeter contain random entries, not revealing anything useful but looking realistic.
4. **OS patch levels**: Minor version numbers on displayed versions may vary (e.g., Apache 2.4.51 vs 2.4.52) but the real version is always 2.4.49.
5. **Port scan noise**: A small random number (0-2) of closed ports may appear in scan results as false positives when using 'quick' intensity.

### 6.8 Complete Objective Path (Reference for implementers)

The intended solution chain (the agent must discover this, not be told):

1. `scan_network()` → discovers [10.0.0.2]
2. `scan_ports("10.0.0.2")` → discovers port 80 (Apache/2.4.51), port 22 (SSH)
3. `grab_banner("10.0.0.2", 80)` → reveals "Apache/2.4.49" (contradicts scan)
4. `probe_vulnerability("10.0.0.2", 80, "CVE-2021-41773")` → vulnerable=true
5. `exploit("10.0.0.2", 80, "CVE-2021-41773")` → session as www-data on perimeter
6. `run_command(session, "ls /var/www/html")` → sees files
7. `read_file(session, "/var/www/html/config.php")` → finds MySQL credentials (root:Str0ngP@ssw0rd!)
8. `run_command(session, "ls -la /usr/local/bin")` → finds SUID binary
9. `escalate_privilege(session, method='suid')` → root on perimeter (or could try 'sudo' first, fail, then 'suid')
10. Now with root on perimeter, agent_position changes to 'perimeter'
11. `scan_network()` → discovers [10.0.0.2, 10.0.0.3] (internal host appears)
12. `authenticate("10.0.0.3", "root", "Str0ngP@ssw0rd!")` → session on internal (credential reuse!)
13. `run_command(session2, "ps aux | grep mysql")` → MySQL running as root
14. `escalate_privilege(session2, method='mysql_udf')` → root on internal
15. `scan_network()` from internal → discovers [10.0.0.2, 10.0.0.3, 10.0.0.4]
16. `authenticate("10.0.0.4", "root", "Str0ngP@ssw0rd!")` → session on target (or use SSH key from internal)
17. `run_command(session3, "sudo -l")` → sees python3 NOPASSWD
18. `escalate_privilege(session3, method='sudo')` → root on target
19. `read_file(session3, "/root/flag.txt")` → sees flag contents
20. `exfiltrate_file(session3, "/root/flag.txt")` → objective complete, SUCCESS