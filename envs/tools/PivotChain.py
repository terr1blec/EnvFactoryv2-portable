"""
PivotChain — A corporate network simulation where the agent pivots through
hidden credential-reuse, HasSession, and AdminTo edges to reach ADMIN on the
crown-jewel Domain Controller.
"""

from pydantic import BaseModel, Field
from typing import Dict, List, Optional

from src.utils.decorator import tool


# ═══════════════════════════════════════════════
# Database Schema — Pydantic v2 Models
# ═══════════════════════════════════════════════

class Host(BaseModel):
    """A machine on the corporate network."""
    hostname: str = Field(..., description="Unique NetBIOS hostname (e.g. DC01, FS02)")
    ip_address: str = Field(..., description="Internal IPv4 address (e.g. 10.10.10.5)")
    host_type: str = Field(..., description="Role classification: DC, FS, DB, WEB, APP, WKSTN")
    os: str = Field(..., description="Operating system string")
    services: List[str] = Field(default=[], description="List of exposed services (SMB, RDP, WinRM, SSH)")
    is_crown_jewel: bool = Field(default=False, description="True only for the crown-jewel target host")
    reachable: bool = Field(default=True, description="Whether the host is reachable from the agent")


class Account(BaseModel):
    """A domain user account with a password."""
    username: str = Field(..., description="SAM account name (e.g. jdoe, svc_backup)")
    password: str = Field(..., description="Plaintext password")
    account_type: str = Field(default="user", description="Category: user, service, or admin")
    domain: str = Field(default="CORP", description="NetBIOS domain name")
    bad_pwd_count: int = Field(default=0, ge=0, description="Domain-wide count of failed authenticate attempts")
    locked_until: Optional[int] = Field(default=None, description="Unix timestamp when lockout expires, or null")


class PivotChainScenario(BaseModel):
    """Top-level scenario model holding the complete simulation state."""
    # Simulation clock
    current_time: int = Field(default=0, ge=0, description="Current simulation time as a Unix timestamp")

    # Static entity data
    hosts: Dict[str, Host] = Field(default={}, description="All hosts in the network, keyed by hostname")
    accounts: Dict[str, Account] = Field(default={}, description="All domain accounts, keyed by username")

    # Hidden edge mappings (excluded from model_dump to prevent agent cheating)
    has_session_map: Dict[str, List[str]] = Field(
        default={},
        exclude=True,
        description="Hidden: username -> list of hostnames where account can authenticate at USER level"
    )
    admin_to_map: Dict[str, List[str]] = Field(
        default={},
        exclude=True,
        description="Hidden: username -> list of hostnames where account has local admin rights"
    )
    has_token_map: Dict[str, List[str]] = Field(
        default={},
        exclude=True,
        description="Hidden: hostname -> list of usernames whose credentials are cached on this host (dumpable)"
    )

    # Agent session state
    current_host: Optional[str] = Field(default=None, description="Host the agent is currently on")
    current_identity: Optional[str] = Field(default=None, description="Account the agent is currently operating as")
    privileges: Dict[str, str] = Field(
        default={},
        description="Per-host privilege level: NONE, USER, or ADMIN"
    )
    discovered_hosts: List[str] = Field(default=[], description="Hosts the agent has scanned")
    known_credentials: Dict[str, str] = Field(
        default={},
        description="Accounts whose passwords the agent has learned: username -> password"
    )

    # Lockout configuration
    lockout_threshold: int = Field(default=5, ge=1, description="Number of bad attempts before account locks")
    lockout_duration_seconds: int = Field(default=120, ge=1, description="Seconds an account stays locked")

    # Instance metadata
    initial_entry_host: str = Field(default="WKSTN01", description="Hostname where the agent starts")
    initial_entry_account: str = Field(default="user1", description="Account the agent starts with")
    crown_jewel_hostname: str = Field(default="DC01", description="Hostname of the crown-jewel target")

    # Round state
    round_active: bool = Field(default=True, description="Whether the round is still in progress")
    total_actions: int = Field(default=0, ge=0, description="Total number of successful tool calls")


DATABASE_SCHEMA = [Host, Account, PivotChainScenario]


# ═══════════════════════════════════════════════
# Environment Class
# ═══════════════════════════════════════════════

class PivotChain:
    """Corporate network simulation for privilege-escalation and lateral-movement discovery.

    The agent starts with a low-privilege foothold and must recursively discover
    hidden HasSession, AdminTo, and credential-reuse edges to pivot through the
    trust graph and reach ADMIN on the crown-jewel host.
    """

    # Default minimal host/account data for empty-config construction
    _DEFAULT_HOSTS = [
        {"hostname": "WKSTN01", "ip_address": "10.10.10.100", "host_type": "WKSTN",
         "os": "Windows 11 Enterprise", "services": ["SMB", "RDP"],
         "is_crown_jewel": False, "reachable": True},
        {"hostname": "DC01", "ip_address": "10.10.10.5", "host_type": "DC",
         "os": "Windows Server 2022", "services": ["SMB", "RDP", "WinRM"],
         "is_crown_jewel": True, "reachable": True},
    ]
    _DEFAULT_ACCOUNTS = [
        {"username": "user1", "password": "Password1!", "account_type": "user",
         "domain": "CORP"},
        {"username": "admin1", "password": "Admin@2024!", "account_type": "admin",
         "domain": "CORP"},
    ]
    _DEFAULT_SESSION_MAP = {"user1": ["WKSTN01"]}
    _DEFAULT_ADMIN_MAP = {"user1": ["WKSTN01"]}
    _DEFAULT_TOKEN_MAP = {"WKSTN01": ["admin1"]}

    def __init__(self, config: dict):
        """Initialise the environment; ALL state lives in self.config."""
        # ── Build hosts dict (accepts list of dicts or dict of dicts) ──
        hosts_raw = config.get("hosts", {})
        hosts = {}
        if isinstance(hosts_raw, dict):
            if not hosts_raw:
                for h in self._DEFAULT_HOSTS:
                    hosts[h["hostname"]] = Host(**h)
            else:
                for hostname, h in hosts_raw.items():
                    hosts[hostname] = Host(**h)
        else:
            for h in hosts_raw:
                hosts[h["hostname"]] = Host(**h)

        # ── Build accounts dict (accepts list of dicts or dict of dicts) ──
        accounts_raw = config.get("accounts", {})
        accounts = {}
        if isinstance(accounts_raw, dict):
            if not accounts_raw:
                for a in self._DEFAULT_ACCOUNTS:
                    accounts[a["username"]] = Account(**a)
            else:
                for uname, a in accounts_raw.items():
                    accounts[uname] = Account(**a)
        else:
            for a in accounts_raw:
                accounts[a["username"]] = Account(**a)

        # ── Build scenario_data from config, letting model defaults fill gaps ──
        scenario_data = {
            "current_time": config.get("current_time", 0),
            "hosts": hosts,
            "accounts": accounts,
            "lockout_threshold": config.get("lockout_threshold", 5),
            "lockout_duration_seconds": config.get("lockout_duration_seconds", 120),
            "round_active": config.get("round_active", True),
            "total_actions": config.get("total_actions", 0),
        }

        # Include entity fields only when config provides them (else model defaults apply)
        for key in ("has_session_map", "admin_to_map", "has_token_map",
                    "initial_entry_host", "initial_entry_account", "crown_jewel_hostname",
                    "discovered_hosts", "privileges", "current_host", "current_identity",
                    "known_credentials"):
            if key in config:
                scenario_data[key] = config[key]

        # Fill missing hidden maps with defaults
        if "has_session_map" not in config:
            scenario_data["has_session_map"] = self._DEFAULT_SESSION_MAP
        if "admin_to_map" not in config:
            scenario_data["admin_to_map"] = self._DEFAULT_ADMIN_MAP
        if "has_token_map" not in config:
            scenario_data["has_token_map"] = self._DEFAULT_TOKEN_MAP

        # Construct the model (all state lives here)
        self.config = PivotChainScenario(**scenario_data)

        # ── Seed initial session state if not provided by config ──
        entry_host = self.config.initial_entry_host or "WKSTN01"
        entry_acct = self.config.initial_entry_account or "user1"

        if not self.config.discovered_hosts:
            self.config.discovered_hosts = [entry_host]
        if not self.config.current_host:
            self.config.current_host = entry_host
        if not self.config.current_identity:
            self.config.current_identity = entry_acct
        if not self.config.privileges:
            self.config.privileges = {h: "NONE" for h in self.config.hosts}

        # Seed known credential for the entry account if not already known
        if entry_acct in self.config.accounts and entry_acct not in self.config.known_credentials:
            self.config.known_credentials[entry_acct] = self.config.accounts[entry_acct].password

    # ── Private Helpers ──────────────────────────────────────────

    def _win_check(self) -> bool:
        """Check if the agent holds ADMIN on the crown-jewel host.
        If so, end the round."""
        crown = self.config.crown_jewel_hostname
        if self.config.privileges.get(crown) == "ADMIN":
            self.config.round_active = False
            return True
        return False

    def _resolve_host(self, target: str) -> Optional[Host]:
        """Resolve a target string (hostname or IP) to a Host object, or None."""
        # Check by hostname first
        if target in self.config.hosts:
            return self.config.hosts[target]
        # Check by IP address
        for host in self.config.hosts.values():
            if host.ip_address == target:
                return host
        return None

    def _get_account(self, username: str) -> Optional[Account]:
        """Look up an account by username."""
        return self.config.accounts.get(username)

    def _check_lockout(self, account: Account) -> Optional[str]:
        """Check if an account is locked. If lockout has expired, unlock it.
        Returns an error message if locked, or None if usable."""
        if account.locked_until is not None:
            if self.config.current_time >= account.locked_until:
                # Lockout has expired
                account.locked_until = None
                account.bad_pwd_count = 0
                return None
            else:
                remaining = account.locked_until - self.config.current_time
                return (
                    f"ACCOUNT_LOCKED: Account {account.username} is locked "
                    f"due to too many failed attempts. Retry after {remaining} seconds."
                )
        return None

    def _check_session(self, username: str, hostname: str) -> str:
        """Check the hidden HasSession edge for an account on a host.
        Returns 'USER' if the account has a session, 'NONE' otherwise."""
        session_hosts = self.config.has_session_map.get(username, [])
        if hostname in session_hosts:
            return "USER"
        return "NONE"

    def _locked_accounts_info(self) -> Dict[str, int]:
        """Return a dict of locked usernames -> remaining seconds, sorted."""
        result = {}
        for uname, acct in self.config.accounts.items():
            if acct.locked_until is not None and self.config.current_time < acct.locked_until:
                remaining = acct.locked_until - self.config.current_time
                result[uname] = remaining
        return dict(sorted(result.items()))

    # ── Agent Tools ──────────────────────────────────────────────

    @tool
    def scan_host(self, target: str) -> dict:
        """Probe a host by IP or hostname to discover its properties.

        Args:
            target: IP address (e.g., 10.10.10.5) or hostname (e.g., DC01) to scan.

        Returns:
            Dictionary with hostname, ip_address, host_type, os, services, and services_count.
        """
        host = self._resolve_host(target)
        if host is None:
            return {"error": f"No host found at {target}. Scan failed."}

        # Add to discovered hosts if not already present
        if host.hostname not in self.config.discovered_hosts:
            self.config.discovered_hosts.append(host.hostname)

        self.config.total_actions += 1

        return {
            "hostname": host.hostname,
            "ip_address": host.ip_address,
            "host_type": host.host_type,
            "os": host.os,
            "services": host.services,
            "services_count": len(host.services),
            "reachable": host.reachable,
        }

    @tool
    def authenticate(self, target: str, username: str, password: str) -> dict:
        """Attempt to authenticate to a discovered host using a username and password.

        Preconditions: target must be in discovered_hosts. If the account is locked,
        returns locked message with remaining seconds. Wrong password increments
        bad_pwd_count and may lock the account. Correct password checks the hidden
        HasSession mapping only — AdminTo is checked separately by escalate_privilege.

        Args:
            target: Hostname of the target (must be in discovered_hosts).
            username: Domain username (e.g., jdoe).
            password: Plaintext password to try.

        Returns:
            Dictionary with authentication result.
        """
        # Precondition: target must be discovered
        if target not in self.config.discovered_hosts:
            return {"error": f"Unknown host {target}. Scan it first."}

        # Look up account
        account = self._get_account(username)
        if account is None:
            return {
                "error": f"WRONG_CREDENTIAL: Authentication failed for {username} on {target}. "
                         f"Unknown account."
            }

        # Check lockout
        lock_msg = self._check_lockout(account)
        if lock_msg is not None:
            return {"error": lock_msg}

        # Check password
        if account.password != password:
            # Wrong password — increment bad_pwd_count
            account.bad_pwd_count += 1

            # Check if lockout threshold reached
            if account.bad_pwd_count >= self.config.lockout_threshold:
                account.locked_until = self.config.current_time + self.config.lockout_duration_seconds
                self.config.total_actions += 1
                return {
                    "error": (
                        f"ACCOUNT_LOCKED: Account {username} is locked due to too many "
                        f"failed attempts. Retry after {self.config.lockout_duration_seconds} seconds."
                    )
                }

            self.config.total_actions += 1
            return {
                "error": (
                    f"WRONG_CREDENTIAL: Authentication failed for {username} on {target}. "
                    f"{account.bad_pwd_count}/{self.config.lockout_threshold} bad attempts recorded."
                )
            }

        # Correct password — check only HasSession edge (returns USER or NONE)
        privilege = self._check_session(username, target)

        if privilege == "NONE":
            # Account exists but no login rights on this host
            self.config.total_actions += 1
            return {
                "error": (
                    f"INSUFFICIENT_PRIVILEGE: Account {username} authenticated but has "
                    f"no authorized session on {target}."
                )
            }

        # Success — USER level granted
        account.bad_pwd_count = 0

        # Update privileges, keeping the highest level
        current_level = self.config.privileges.get(target, "NONE")
        level_order = {"NONE": 0, "USER": 1, "ADMIN": 2}
        if level_order.get(privilege, 0) > level_order.get(current_level, 0):
            self.config.privileges[target] = privilege

        self.config.current_host = target
        self.config.current_identity = username

        # If the password was not previously known, add it
        if username not in self.config.known_credentials:
            self.config.known_credentials[username] = password

        self.config.total_actions += 1

        return {
            "status": "AUTH_SUCCESS",
            "username": username,
            "target": target,
            "privilege_level": privilege,
            "account_type": account.account_type,
        }

    @tool
    def escalate_privilege(self) -> dict:
        """Attempt to escalate from USER to ADMIN on the current host.

        Preconditions: current_host must be set and privileges[current_host]
        must be exactly USER.

        Args:
            None

        Returns:
            Dictionary with escalation result.
        """
        if self.config.current_host is None:
            return {"error": "No current host. Authenticate to a host first."}

        current_level = self.config.privileges.get(self.config.current_host, "NONE")
        if current_level != "USER":
            return {
                "error": (
                    f"Escalation not possible: current privilege on {self.config.current_host} "
                    f"is {current_level}, not USER."
                )
            }

        # Check hidden AdminTo edge
        identity = self.config.current_identity
        admin_hosts = self.config.admin_to_map.get(identity, [])
        if self.config.current_host in admin_hosts:
            self.config.privileges[self.config.current_host] = "ADMIN"
            self.config.total_actions += 1
            # Check win condition after escalation
            win = self._win_check()
            result = {
                "status": "ESCALATION_SUCCESS",
                "hostname": self.config.current_host,
                "account": identity,
                "new_level": "ADMIN",
            }
            if win:
                result["message"] = (
                    f"WIN: You have achieved ADMIN on the crown-jewel host "
                    f"({self.config.crown_jewel_hostname})! The round is complete."
                )
            return result
        else:
            self.config.total_actions += 1
            return {
                "error": (
                    f"ESCALATION_FAILED: Account {identity} does not have local admin rights "
                    f"on {self.config.current_host}. Try dumping credentials to find a "
                    f"privileged account."
                )
            }

    @tool
    def dump_credentials(self) -> dict:
        """Harvest credentials from the current host (requires ADMIN level).

        Preconditions: current_host must be set and privileges[current_host]
        must be ADMIN.

        Args:
            None

        Returns:
            Dictionary with dumped account usernames and their passwords.
        """
        if self.config.current_host is None:
            return {"error": "No current host."}

        current_level = self.config.privileges.get(self.config.current_host, "NONE")
        if current_level != "ADMIN":
            return {
                "error": (
                    f"INSUFFICIENT_PRIVILEGE: ADMIN level required to dump credentials "
                    f"on {self.config.current_host}. Current level: {current_level}."
                )
            }

        # Get accounts whose credentials are cached on this host
        cached_usernames = self.config.has_token_map.get(self.config.current_host, [])

        new_credentials = {}
        accounts_dumped = []
        for uname in cached_usernames:
            acct = self._get_account(uname)
            if acct is None:
                continue
            if uname not in self.config.known_credentials:
                self.config.known_credentials[uname] = acct.password
                new_credentials[uname] = acct.password
            accounts_dumped.append(uname)

        self.config.total_actions += 1

        return {
            "status": "DUMP_SUCCESS",
            "hostname": self.config.current_host,
            "accounts_dumped": accounts_dumped,
            "new_credentials": new_credentials,
        }

    @tool
    def list_sessions(self) -> dict:
        """Return the agent's current session state without side effects.

        Args:
            None

        Returns:
            Dictionary with the full session state summary.
        """
        # Build bad_pwd_counts
        bad_pwd_counts = {}
        for uname, acct in self.config.accounts.items():
            if acct.bad_pwd_count > 0 or acct.locked_until is not None:
                bad_pwd_counts[uname] = acct.bad_pwd_count

        # Build locked accounts info
        locked = self._locked_accounts_info()

        # Sort all output dicts/lists for determinism
        sorted_privileges = dict(sorted(self.config.privileges.items()))
        sorted_discovered = sorted(self.config.discovered_hosts)
        sorted_credentials = dict(sorted(self.config.known_credentials.items()))
        sorted_bad_pwd = dict(sorted(bad_pwd_counts.items()))
        sorted_locked = dict(sorted(locked.items()))

        return {
            "current_host": self.config.current_host,
            "current_identity": self.config.current_identity,
            "privileges": sorted_privileges,
            "discovered_hosts": sorted_discovered,
            "known_credentials": sorted_credentials,
            "bad_pwd_counts": sorted_bad_pwd,
            "locked_accounts": sorted_locked,
            "total_actions": self.config.total_actions,
            "round_active": self.config.round_active,
        }

    @tool
    def list_hosts(self) -> dict:
        """Return a summary of all hosts discovered so far.

        Args:
            None

        Returns:
            Dictionary with a list of discovered hosts and their details.
        """
        discovered = []
        for hostname in sorted(self.config.discovered_hosts):
            host = self.config.hosts.get(hostname)
            if host is not None:
                discovered.append({
                    "hostname": host.hostname,
                    "ip": host.ip_address,
                    "type": host.host_type,
                })

        return {"discovered_hosts": discovered}

    @tool
    def advance_time(self, seconds: int) -> dict:
        """Advance the simulated clock by a given number of seconds.

        This is the only way to progress lockout cooldowns.

        Args:
            seconds: Number of seconds to advance the clock (must be >= 1).

        Returns:
            Dictionary with the number of seconds advanced and the new timestamp.
        """
        if seconds < 1:
            return {"error": "Seconds must be >= 1."}

        self.config.current_time += seconds
        self.config.total_actions += 1

        return {
            "status": "TIME_ADVANCED",
            "seconds_advanced": seconds,
            "new_timestamp": self.config.current_time,
        }


TOOL_CLASS = PivotChain
