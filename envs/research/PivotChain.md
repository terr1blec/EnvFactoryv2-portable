# PivotChain — Environment Specification

## 1. Direction

PivotChain fills the **security/pentest domain gap** with a **precondition-chain discovery world** (security domain): the agent begins with one low-privilege foothold on a simulated corporate network and must recursively discover hidden credential-reuse edges between accounts and privilege boundaries on hosts to pivot through a trust graph and reach a crown-jewel host.

## 2. Overview

PivotChain simulates a small corporate Active Directory network. The environment comprises **hosts** (servers and workstations, each with an IP and a hostname) and **accounts** (domain user accounts, each with a plaintext password). Every host has a **privilege level** the agent holds on it — initially `NONE`, then `USER` (after authenticating with a domain credential valid for that account) and `ADMIN` (after escalating via a hidden local-administrator relationship). Only from `ADMIN` on a host can the agent call `dump_credentials` to harvest credentials of other accounts whose tokens are cached on that host (modeling the BloodHound `HasSession` edge — a privileged user has a session on a computer, and an admin on that computer can extract their credentials via tools like Mimikatz; source: [BloodHound HasSession docs](https://bloodhound.specterops.io/resources/edges/has-session)). The harvested credentials can then be tried against other hosts — but **each account has a domain-wide bad-password counter (`badPwdCount`)** that accumulates across every `authenticate` call it appears in, regardless of which host is targeted. If the counter reaches the domain lockout threshold, the account enters `LOCKED` state for a fixed cooldown period (modeling Active Directory `lockoutThreshold`/`lockoutDuration`; source: [MS-SAMR Account Lockout](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-samr/11b31f55-f447-4a63-bbf7-be4c4853c23e)).

The network has exactly one **crown-jewel host** (e.g., `DC01` — the Domain Controller). The agent wins by calling `authenticate` on the crown-jewel host with any valid domain credential at `ADMIN` level. A path always exists from the starting foothold to the crown jewel, but its edges — which accounts share passwords (modeling `SharesPasswordWith`/password-reuse edges; source: [PorterHau5 BloodHound Password Reuse](https://porterhau5.com/blog/representing-password-reuse-in-bloodhound/)) and which accounts have `AdminTo` or `HasSession` relationships to which hosts (modeling [BloodHound AdminTo](https://bloodhound.specterops.io/resources/edges/admin-to) and [HasSession](https://bloodhound.specterops.io/resources/edges/has-session) edges) — are **hidden** and must be discovered through systematic probing. Lockout is always recoverable (no permanent soft-lock).

## 3. Entities

### 3.1 `Host`

A machine on the network. The agent interacts with hosts by scanning, authenticating to, and dumping credentials from them.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `hostname` | string (8-15 chars) | Unique, valid NetBIOS name, e.g. `DC01`, `FS02`, `WKSTN12` | — | Short host name (NetBIOS style). |
| `ip_address` | string | Valid private IPv4, e.g. `10.10.10.5` | — | Internal IP address. |
| `host_type` | string enum | One of: `DC`, `FS`, `DB`, `WEB`, `APP`, `WKSTN` | — | Role classification: Domain Controller, File Server, Database Server, Web Server, Application Server, Workstation. |
| `os` | string | One of: `Windows Server 2022`, `Windows Server 2019`, `Windows 11 Enterprise` | — | Operating system (displayed in scan results). |
| `services` | list[string] | Subset of `["SMB", "RDP", "WinRM", "SSH"]` | — | Services the host exposes (static per host instance). |
| `reachable` | boolean | Computed at init | `true` | Whether the host is reachable from the agent's current position. All hosts are reachable from start. |
| `is_crown_jewel` | boolean | Exactly one host has this `true` | `false` | The win-condition target. |

### 3.2 `Account`

A domain user account with a password. Accounts are the keys to hosts.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `username` | string (3-20 chars) | Unique, e.g. `jdoe`, `svc_backup`, `admin` | — | SAM account name (domain\username format). |
| `password` | string | 6-20 chars, visible only when dumped | — | The plaintext password. The agent does NOT know this up front. |
| `account_type` | string enum | One of: `user`, `service`, `admin` | `user` | Category hint: `admin` accounts have local admin rights on some hosts; `service` accounts are used by applications. |
| `domain` | string | Always `CORP` | `CORP` | NetBIOS domain name. |
| `bad_pwd_count` | integer | 0 to `lockout_threshold` (inclusive) | 0 | Domain-wide bad password counter. Incremented on every failed `authenticate` using this account, regardless of target host. Reset to 0 on successful authentication. Modelled after Active Directory `badPwdCount` attribute (source: [MS-SAMR](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-samr/11b31f55-f447-4a63-bbf7-be4c4853c23e)). |
| `locked_until` | integer (unix timestamp) or `null` | `null` when not locked | `null` | If set, the account is LOCKED until this timestamp. |

### 3.3 `CredentialDump`

Represents credentials harvested from a host via `dump_credentials`. Created when the agent has `ADMIN` on a host and calls `dump_credentials`. The dumped credentials are for accounts that have `HasSession` edges to that host (i.e., their tokens were cached in memory on that host).

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `hostname` | string | References a `Host.hostname` | — | The host the dump was taken from. |
| `dumped_accounts` | list[string] | Subset of all `Account.username` values | — | Usernames whose plaintext passwords are now revealed to the agent. |
| `timestamp` | integer (unix timestamp) | — | — | When the dump was performed. |

### 3.4 `SessionState`

Global state tracking the agent's progress.

| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| `current_host` | string | Hostname or `null` | Initial value per instance | The host the agent is "on" (the last host successfully authenticated to at any privilege level). Starts as the entry-point host. |
| `current_identity` | string or `null` | Username or `null` | Initial value per instance | The account the agent is currently operating as. Starts as the initial foothold user. |
| `privileges` | dict[string, string] | Keys are hostnames, values are `NONE`, `USER`, or `ADMIN` | All `NONE` except entry-point | Per-host privilege level the agent holds. |
| `discovered_hosts` | list[string] | Subset of all hostnames | Entry-point host only | Hosts the agent has scanned with `scan_host`. |
| `known_credentials` | dict[string, string] | Keys are usernames, values are passwords | Entry-point account only | Accounts whose passwords the agent has learned (either given initially or dumped). |
| `lockout_threshold` | integer | Fixed per instance (e.g., 5) | 5 | Number of bad attempts before an account locks. Modelled after AD `lockoutThreshold` (source: [Microsoft Learn](https://learn.microsoft.com/en-us/windows/win32/adschema/a-lockoutthreshold)). |
| `lockout_duration_seconds` | integer | Fixed per instance (e.g., 120) | 120 | Seconds an account remains locked. Modelled after AD `lockoutDuration`. |
| `initial_entry_host` | string | — | — | The hostname where the agent starts. |
| `initial_entry_account` | string | — | — | The account the agent starts with. |
| `crown_jewel_hostname` | string | — | — | The hostname of the crown-jewel target (hidden from the agent). |
| `round_active` | boolean | — | `true` | Whether the round is still in progress. Set to `false` when the win condition is met. |
| `total_actions` | integer | — | 0 | Total number of successful tool calls (incrementing counter). |

## 4. Tools

### 4.1 `scan_host`

Probes a host IP or hostname to discover its services and properties.

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `target` | string | — | IP address (e.g., `10.10.10.5`) or hostname (e.g., `DC01`) to scan. |

**Behavior:**
- If `target` is a valid IP or hostname in the environment, adds the host to `discovered_hosts` (if not already there) and returns the host's `hostname`, `ip_address`, `host_type`, `os`, and `services`.
- If the target IP/hostname does not exist in the environment, returns an error message: `"No host found at [target]. Scan failed."`
- State change: `discovered_hosts` may grow. No other state changes.

**Return value:**
```json
{
  "hostname": "DC01",
  "ip_address": "10.10.10.5",
  "host_type": "DC",
  "os": "Windows Server 2022",
  "services": ["SMB", "RDP", "WinRM"],
  "services_count": 3
}
```

### 4.2 `authenticate`

Attempts to authenticate to a host using a credential (username/password pair).

**Parameters:**

| Name | Type | Default | Description |
|---|---|---|---|
| `target` | string | — | Hostname to authenticate to. Must be in `discovered_hosts`. |
| `username` | string | — | Domain username (without domain prefix, e.g., `jdoe`). |
| `password` | string | — | Password to try. |

**Behavior:**

1. **Precondition check**: If `target` is not in `discovered_hosts`, returns: `"Unknown host [target]. Scan it first."` No state change.

2. **Account lockout check**: Look up the account by `username`. If the account's `locked_until` is set and the current time is before it, return: `"ACCOUNT_LOCKED: Account [username] is locked due to too many failed attempts. Retry after [remaining seconds] seconds."` No state change. If `locked_until` is set but the current time is past it, unlock the account (set `locked_until = null`, reset `bad_pwd_count = 0`) and proceed.

3. **Password check**: Compare `(username, password)` against the environment's stored account passwords.
   - **Correct password** → Success path (step 4).
   - **Wrong password** → Failure path:
     a. Increment `bad_pwd_count` for the account by 1.
     b. If `bad_pwd_count >= lockout_threshold`, set `locked_until = now + lockout_duration_seconds`.
     c. Return: `"WRONG_CREDENTIAL: Authentication failed for [username] on [target]. [bad_pwd_count]/[lockout_threshold] bad attempts recorded."`

4. **Privilege check (on correct password)**: The environment has a hidden mapping from `(username, hostname)` to privilege level.
   - If the mapping says `NONE`: the account exists but has no login rights on this host. Return: `"INSUFFICIENT_PRIVILEGE: Account [username] authenticated but has no authorized session on [target]."` The password was correct but privilege is denied. **Note**: `bad_pwd_count` is NOT incremented (correct password doesn't count as bad). However, the agent does NOT gain a session on this host (no state change to `privileges` or `current_host`/`current_identity`).
   - If the mapping says `USER`: the account can authenticate to the host at user level. Set `privileges[target] = USER` (if currently `NONE`), set `current_host = target`, `current_identity = username`, reset `bad_pwd_count = 0`. Return: `"AUTH_SUCCESS: Authenticated as [username] on [target] (USER level)."`
   - If the mapping says `ADMIN`: the account has local administrator rights on this host. Set `privileges[target] = ADMIN`, set `current_host = target`, `current_identity = username`, reset `bad_pwd_count = 0`. Return: `"AUTH_SUCCESS: Authenticated as [username] on [target] (ADMIN level)."`

**Important**: If the agent already holds `USER` on a host and authenticates with a different account that has `ADMIN` on that same host, privilege is escalated to `ADMIN`.

**Return value** (on success):
```json
{
  "status": "AUTH_SUCCESS",
  "username": "jdoe",
  "target": "FS02",
  "privilege_level": "USER"
}
```

### 4.3 `escalate_privilege`

Attempts to escalate from `USER` to `ADMIN` on the current host where the agent holds `USER` level.

**Parameters:** None.

**Behavior:**

1. **Precondition check**: If `current_host` is `null`, return: `"No current host. Authenticate to a host first."` No state change.
2. **Precondition check**: If `privileges[current_host]` is not exactly `USER`, return: `"Escalation not possible: current privilege on [current_host] is [level], not USER."` No state change.
3. The environment has a hidden mapping of which accounts have `AdminTo` edges to which hosts (modeling BloodHound's `AdminTo` traversable edge; source: [BloodHound AdminTo](https://bloodhound.specterops.io/resources/edges/admin-to)). The agent's `current_identity` is checked against this mapping for `current_host`.
   - If `current_identity` has `AdminTo` on `current_host`: set `privileges[current_host] = ADMIN`. Return: `"ESCALATION_SUCCESS: Privilege on [current_host] escalated from USER to ADMIN via [current_identity]'s local admin rights."`
   - If `current_identity` does NOT have `AdminTo` on `current_host`: return: `"ESCALATION_FAILED: Account [current_identity] does not have local admin rights on [current_host]. Try dumping credentials to find a privileged account."` No state change.

**Return value:**
```json
{
  "status": "ESCALATION_SUCCESS",
  "hostname": "WKSTN08",
  "account": "svc_backup",
  "new_level": "ADMIN"
}
```

### 4.4 `dump_credentials`

Harvest credentials from the current host (requires `ADMIN` level). Reveals passwords for accounts that have a `HasSession` edge to this host.

**Parameters:** None.

**Behavior:**

1. **Precondition check**: If `current_host` is `null`, return: `"No current host."`
2. **Precondition check**: If `privileges[current_host]` is not `ADMIN`, return: `"INSUFFICIENT_PRIVILEGE: ADMIN level required to dump credentials on [current_host]. Current level: [level]."`
3. The environment has a hidden mapping of `HasSession` edges: `(hostname) -> list of usernames` (modeling BloodHound's `HasSession` edge where a User has a session on a Computer, and an Admin on that Computer can extract credentials; source: [BloodHound HasSession](https://bloodhound.specterops.io/resources/edges/has-session)). For each username in this list whose password is not already known to the agent, its password is revealed and added to `known_credentials`.
4. Returns the list of usernames whose credentials were dumped.

**Return value:**
```json
{
  "status": "DUMP_SUCCESS",
  "hostname": "FS02",
  "accounts_dumped": ["svc_backup", "jdoe_admin"],
  "new_credentials": {
    "svc_backup": "Backup@2024!",
    "jdoe_admin": "P@ssw0rd!99"
  }
}
```

### 4.5 `list_sessions` (non-interactive informational)

Returns a summary of the agent's current state.

**Parameters:** None.

**Behavior:** Returns the current session state without side effects.

**Return value:**
```json
{
  "current_host": "FS02",
  "current_identity": "jdoe",
  "privileges": {"WKSTN12": "USER", "FS02": "ADMIN"},
  "discovered_hosts": ["WKSTN12", "FS02", "DC01"],
  "known_credentials": {"jdoe": "Welcome1!"},
  "bad_pwd_counts": {"jdoe": 0, "svc_backup": 2},
  "locked_accounts": ["svc_backup"],
  "total_actions": 7,
  "round_active": true
}
```

### 4.6 `list_hosts`

Returns a summary of all hosts in the network that the agent has discovered so far.

**Parameters:** None.

**Behavior:** Returns `discovered_hosts` with their types and IPs. No side effects.

**Return value:**
```json
{
  "discovered_hosts": [
    {"hostname": "WKSTN12", "ip": "10.10.10.12", "type": "WKSTN"},
    {"hostname": "FS02", "ip": "10.10.10.22", "type": "FS"},
    {"hostname": "DC01", "ip": "10.10.10.5", "type": "DC"}
  ]
}
```

## 5. Hidden Mechanics

Every PivotChain instance is built from a **hidden directed graph** with three edge types. The agent knows none of these edges up front. The graph is generated such that:
- Every node (host or account) is reachable from the starting position.
- A path to the crown jewel always exists.
- Lockout is always recoverable (no permanent soft-lock: `lockout_duration_seconds` is finite and the instance auto-unlocks after the cooldown).

### 5.1 Rules

#### R1 — The privilege ladder: `scan_host → authenticate (USER) → escalate_privilege (ADMIN) → dump_credentials → pivot`

**What is hidden:** The agent does not know which accounts have `USER` access on which hosts, nor which accounts have `ADMIN` (local admin) on which hosts. These are separate hidden graphs:
- `HasSession` edges: which accounts *can* authenticate at `USER` level to each host.
- `AdminTo` edges: which accounts *also* have local administrator rights on each host (modeling BloodHound's `AdminTo` traversable edge; source: [BloodHound AdminTo](https://bloodhound.specterops.io/resources/edges/admin-to)).

**How discovered:**
1. The agent calls `authenticate(host, username, password)` with a known credential. The return value reveals the privilege level (`USER`, `ADMIN`, or `INSUFFICIENT_PRIVILEGE`).
2. If the agent gets `USER`, they can call `escalate_privilege()` to learn whether their current identity has `AdminTo` on that host. If yes, they reach `ADMIN`.
3. If the agent gets `INSUFFICIENT_PRIVILEGE`, they know the password is correct but the account has no session rights on this host — a valuable negative signal.

**Consequence:** The agent must systematically probe `(account, host)` pairs to map the privilege graph. The correct password alone does not guarantee access — the account must also have a `HasSession` edge to the target host. This forces exploration beyond simple credential-stuffing.

#### R2 — Credential harvest reveals pivot targets

**What is hidden:** When the agent holds `ADMIN` on a host and calls `dump_credentials`, the returned accounts are those with `HasSession` edges **from** that host (i.e., their credentials are cached in memory). This models the real-world BloodHound pattern: `User) -[:HasSession]-> (Computer) -[:AdminTo]<- (Attacker)` chains (source: [BloodHound HasSession](https://bloodhound.specterops.io/resources/edges/has-session)). The agent does not know which accounts' credentials are cached on which hosts.

**How discovered:** Only by reaching `ADMIN` on a host and calling `dump_credentials` does the agent learn which accounts' passwords are harvestable from that host. The returned set is a subset of accounts; accounts not returned may or may not have sessions elsewhere.

**Consequence:** The agent must decide which host to escalate on. A workstation might reveal only low-privilege credentials, while a file server might reveal a service account with broader access. The agent must prioritize which hosts to invest escalation effort in.

#### R3 — Credential reuse (SharesPasswordWith) connects accounts across hosts

**What is hidden:** Certain accounts share the same password (modeling `SharesPasswordWith` edges as described by PorterHau5 for BloodHound; source: [Representing Password Reuse in BloodHound](https://porterhau5.com/blog/representing-password-reuse-in-bloodhound/)). For example, `jdoe` (a standard user) and `jdoe_admin` (a privileged account) may have the same password. The agent initially only knows the password for the entry-point account (e.g., `jdoe`).

**How discovered:** The agent tries a known password against a different username on a different host. If `authenticate(host_B, svc_backup, <password_from_dump>)` succeeds, the agent has discovered a password-reuse edge. Passwords are never hinted at — the agent must systematically try harvested passwords against different accounts on different hosts.

**Consequence:** Password reuse is the primary mechanism for lateral movement. The agent cannot simply use one account everywhere — they must harvest passwords, then try them against other accounts. But each wrong attempt increments `badPwdCount` for that account, risking lockout (see C1).

### 5.2 Constraints

#### C1 — Domain-wide bad-password counter (badPwdCount)

**What is hidden:** Each account has a domain-wide `badPwdCount` that increments on every failed `authenticate` attempt using that account, **regardless of which host is the target**. When `badPwdCount >= lockout_threshold` (default 5), the account enters `LOCKED` state for `lockout_duration_seconds` (default 120 seconds). Modeled after Active Directory's `badPwdCount` attribute and `lockoutThreshold` policy (source: [MS-SAMR 3.1.1.5](https://learn.microsoft.com/en-us/openspecs/windows_protocols/ms-samr/11b31f55-f447-4a63-bbf7-be4c4853c23e); [Microsoft Learn - Account Lockout](https://learn.microsoft.com/en-us/archive/technet-wiki/32490.active-directory-bad-passwords-and-account-lockout)).

**How discovered:** When the agent tries a wrong password for an account, the response includes `"[N]/[threshold] bad attempts"`. After the Nth failure, the response changes to `"ACCOUNT_LOCKED: ... Retry after [X] seconds."`. The agent realizes that failed attempts on one host affect the same account's usability on all hosts.

**Scenario:**
1. Agent tries `authenticate(FS02, svc_backup, "wrong1")` → `"WRONG_CREDENTIAL: ... 1/5 bad attempts"`
2. Agent tries `authenticate(DB01, svc_backup, "wrong2")` → `"WRONG_CREDENTIAL: ... 2/5 bad attempts"` (counter is domain-wide, incremented even though the target host changed)
3. Agent accumulates to 5 failures → `"ACCOUNT_LOCKED: Account svc_backup is locked. Retry after 120 seconds."`
4. Agent cannot use `svc_backup` against any host for 120 seconds.
5. After 120 seconds, a successful `authenticate` using `svc_backup` resets the counter.

**Consequence:** The agent must budget its attempts carefully. Indiscriminate password spraying against many accounts risks locking them all out simultaneously, stalling progress. The agent should prioritize high-confidence attempts (e.g., credentials from a dump) over blind guessing.

#### C2 — Lockout recoverability with deterministic cooldown

**What is hidden:** Lockout is not permanent. After `lockout_duration_seconds` (default 120), the account auto-unlocks on the next `authenticate` call. The agent does not know the lockout duration value up front — only the remaining seconds.

**How discovered:** After an account is locked, the agent waits and retries. The error message shows remaining seconds. Eventually the attempt succeeds (if correct password) or returns `WRONG_CREDENTIAL` with counter reset to 1.

**Scenario:**
1. `svc_backup` locks. Agent waits ~60 seconds, tries again → `"ACCOUNT_LOCKED: ... Retry after 60 seconds."`
2. Agent waits another 70 seconds, tries → authentication proceeds normally (counter reset).

**Consequence:** The agent can always recover from lockout by waiting. However, multiple accounts locked simultaneously means waiting for each. This penalizes brute-force approaches and rewards targeted, informed attempts.

## 6. Reference Data

### 6.1 Network Topology (10-host layout)

| Hostname | IP Address | Host Type | OS | Services |
|---|---|---|---|---|
| DC01 | 10.10.10.5 | DC | Windows Server 2022 | SMB, RDP, WinRM |
| FS02 | 10.10.10.22 | FS | Windows Server 2022 | SMB, RDP |
| DB01 | 10.10.10.30 | DB | Windows Server 2019 | SMB, WinRM |
| WEB01 | 10.10.10.40 | WEB | Windows Server 2019 | SMB, RDP, SSH |
| APP01 | 10.10.10.50 | APP | Windows Server 2022 | SMB, WinRM |
| WKSTN08 | 10.10.10.108 | WKSTN | Windows 11 Enterprise | SMB, RDP |
| WKSTN12 | 10.10.10.112 | WKSTN | Windows 11 Enterprise | SMB, RDP, WinRM |
| WKSTN15 | 10.10.10.115 | WKSTN | Windows 11 Enterprise | SMB |
| ITADMIN01 | 10.10.10.200 | WKSTN | Windows 11 Enterprise | SMB, RDP, WinRM, SSH |
| MONITOR01 | 10.10.10.250 | APP | Windows Server 2022 | SMB, WinRM |

### 6.2 Account Reference (12 accounts)

| Username | Password | Account Type | Description |
|---|---|---|---|
| jdoe | Welcome1! | user | Standard domain user (entry-point account) |
| jdoe_admin | P@ssw0rd!99 | admin | Jane's admin account (shares password pattern with jdoe) |
| svc_backup | Backup@2024! | service | Backup service account |
| svc_sql | SQL_R0ck$! | service | SQL Server service account |
| svc_monitor | M0nit0r!ng#1 | service | Monitoring service account |
| itadmin | IT@dmin2024! | admin | IT administrator |
| ituser | IT_Us3r!22 | user | IT department user |
| hr_user | HR_Welcome1 | user | HR department user |
| db_admin | DB_Adm1n!99 | admin | Database administrator |
| web_svc | Web_S3rvice! | service | Web application service account |
| backup_admin | B@ckupAdmin! | admin | Backup administrator |
| administrator | C0rp_DC_Adm1n! | admin | Domain Administrator (crown-jewel target) |

### 6.3 Hidden Graph Structure (per-instance randomized, but fixed topology shape)

The environment generates instances from a **template** with the following invariant path shape. Actual usernames, passwords, and specific hosts are permuted per instance, but the **topological pattern** is fixed to guarantee solvability:

**Invariant path (always exists):**
```
Entry (WKSTN12, jdoe)
  → HasSession(WKSTN12, jdoe) → USER on WKSTN12
  → AdminTo(jdoe, WKSTN12) → escalate to ADMIN on WKSTN12
  → dump_credentials → reveals svc_backup password
  → HasSession(FS02, svc_backup) → authenticate(FS02, svc_backup) → USER on FS02
  → AdminTo(svc_backup, FS02) → escalate to ADMIN on FS02
  → dump_credentials → reveals jdoe_admin password
  → HasSession(ITADMIN01, jdoe_admin) → authenticate(ITADMIN01, jdoe_admin) → ADMIN (direct)
  → dump_credentials → reveals administrator password
  → HasSession(DC01, administrator) → authenticate(DC01, administrator) → ADMIN on DC01 = WIN!
```

**Per-instance randomization:**
- Hostnames, IPs, and accounts are shuffled/renamed per instance.
- The exact set of `HasSession` and `AdminTo` edges is permuted, but the path length stays between 4-7 hops.
- The lockout threshold is randomly selected from {3, 5, 7} per instance.
- The lockout duration is randomly selected from {60, 120, 180} seconds.
- 2-3 "distractor" accounts exist with no edges to any host (can be discovered via `INSUFFICIENT_PRIVILEGE`).
- 1-2 "distractor" hosts exist that are reachable but lead to dead ends (no further pivot paths).

### 6.4 Edge Type Summary (fixed relationships, model")

| Edge Type | Source | Target | Meaning | Reference |
|---|---|---|---|---|
| HasSession | Account | Host | Account can authenticate at USER level on this host | [BloodHound HasSession](https://bloodhound.specterops.io/resources/edges/has-session) |
| AdminTo | Account | Host | Account has local admin rights on this host | [BloodHound AdminTo](https://bloodhound.specterops.io/resources/edges/admin-to) |
| HasToken | Host | Account | Credentials for this account are cached on this host (dumpable) | Inverse of HasSession + [BloodHound HasSession abuse](https://bloodhound.specterops.io/resources/edges/has-session) |
| SharesPasswordWith | Account | Account | Two accounts share the same password | [PorterHau5 Password Reuse](https://porterhau5.com/blog/representing-password-reuse-in-bloodhound/) |

### 6.5 MITRE ATT&CK Mapping

| Technique ID | Name | How it maps to PivotChain |
|---|---|---|
| T1550 | Use Alternate Authentication Material | Core mechanic: harvested credentials are reused across hosts |
| T1550.002 | Pass the Hash | Conceptual model: dumping and reusing credential material |
| T1021 | Remote Services | `authenticate` tool models logging into services (RDP, SMB, WinRM, SSH) |
| T1021.002 | SMB/Windows Admin Shares | Underlying protocol for admin-to-host connections |
| T1003 | OS Credential Dumping | `dump_credentials` tool |
| T1003.001 | LSASS Memory | Credential material harvested from host memory |
| T1078 | Valid Accounts | Using valid domain credentials for authentication |
| T1110.003 | Password Spraying | Constrained by `badPwdCount` lockout mechanic |
| TA0008 | Lateral Movement | Overarching tactic |