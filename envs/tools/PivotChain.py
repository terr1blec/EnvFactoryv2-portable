"""
PivotChain — A network penetration testing simulation environment.

The agent starts with a single low-privilege account and must discover hidden
privilege edges, harvest credentials, and pivot through hosts to reach ADMIN
on the crown-jewel domain controller.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema — Pydantic v2 models
# ---------------------------------------------------------------------------

class Host(BaseModel):
    """A machine on the network."""
    hostname: str = Field(..., description="NetBIOS hostname (e.g. DC01, FS02)")
    ip_address: str = Field(..., description="Private IPv4 address, e.g. 10.10.10.5")
    host_type: str = Field(..., description="Role: DC, FS, DB, WEB, APP, WKSTN")
    os: str = Field(..., description="Operating system, e.g. Windows Server 2022")
    services: List[str] = Field(..., description="Exposed services: SMB, RDP, WinRM, SSH")
    reachable: bool = Field(default=True, description="Whether the host is reachable")
    is_crown_jewel: bool = Field(default=False, description="Exactly one host; hidden from agent")


class Account(BaseModel):
    """A domain user account."""
    username: str = Field(..., description="SAM account name, 3-20 chars, unique")
    password: str = Field(..., description="Plaintext password, 6-20 chars; initially hidden")
    account_type: str = Field(default="user", description="Internal category: user, service, admin")
    domain: str = Field(default="CORP", description="NetBIOS domain name")
    bad_pwd_count: int = Field(default=0, ge=0, description="Domain-wide bad password counter")
    locked_until: Optional[int] = Field(default=None, description="Unix timestamp when lockout ends, or None")


class CredentialDump(BaseModel):
    """Records credentials harvested from a host."""
    hostname: str = Field(..., description="Host the dump was taken from")
    dumped_accounts: List[str] = Field(..., description="Usernames whose passwords were revealed")
    timestamp: int = Field(..., description="Unix timestamp of the dump")


class PivotChainState(BaseModel):
    """Top-level scenario model holding the complete state."""

    # -- Network definition ---------------------------------------------------
    hosts: Dict[str, Host] = Field(
        default={
            "DC01": Host(hostname="DC01", ip_address="10.10.10.5", host_type="DC",
                         os="Windows Server 2022", services=["SMB", "RDP", "WinRM"],
                         is_crown_jewel=True),
            "FS02": Host(hostname="FS02", ip_address="10.10.10.22", host_type="FS",
                         os="Windows Server 2022", services=["SMB", "RDP"]),
            "DB01": Host(hostname="DB01", ip_address="10.10.10.30", host_type="DB",
                         os="Windows Server 2019", services=["SMB", "WinRM"]),
            "WEB01": Host(hostname="WEB01", ip_address="10.10.10.40", host_type="WEB",
                          os="Windows Server 2019", services=["SMB", "RDP", "SSH"]),
            "APP01": Host(hostname="APP01", ip_address="10.10.10.50", host_type="APP",
                          os="Windows Server 2022", services=["SMB", "WinRM"]),
            "WKSTN08": Host(hostname="WKSTN08", ip_address="10.10.10.108", host_type="WKSTN",
                            os="Windows 11 Enterprise", services=["SMB", "RDP"]),
            "WKSTN12": Host(hostname="WKSTN12", ip_address="10.10.10.112", host_type="WKSTN",
                            os="Windows 11 Enterprise", services=["SMB", "RDP", "WinRM"]),
            "WKSTN15": Host(hostname="WKSTN15", ip_address="10.10.10.115", host_type="WKSTN",
                            os="Windows 11 Enterprise", services=["SMB"]),
            "ITADMIN01": Host(hostname="ITADMIN01", ip_address="10.10.10.200", host_type="WKSTN",
                              os="Windows 11 Enterprise", services=["SMB", "RDP", "WinRM", "SSH"]),
            "MONITOR01": Host(hostname="MONITOR01", ip_address="10.10.10.250", host_type="APP",
                              os="Windows Server 2022", services=["SMB", "WinRM"]),
        },
        description="All hosts in the network, keyed by hostname",
    )

    accounts: Dict[str, Account] = Field(
        default={
            "jdoe": Account(username="jdoe", password="Welcome1!", account_type="user"),
            "jdoe_admin": Account(username="jdoe_admin", password="P@ssw0rd!99", account_type="admin"),
            "svc_backup": Account(username="svc_backup", password="Backup@2024!", account_type="service"),
            "svc_sql": Account(username="svc_sql", password="SQL_R0ck$!", account_type="service"),
            "svc_monitor": Account(username="svc_monitor", password="M0nit0r!ng#1", account_type="service"),
            "itadmin": Account(username="itadmin", password="IT@dmin2024!", account_type="admin"),
            "ituser": Account(username="ituser", password="IT_Us3r!22", account_type="user"),
            "hr_user": Account(username="hr_user", password="HR_Welcome1", account_type="user"),
            "db_admin": Account(username="db_admin", password="DB_Adm1n!99", account_type="admin"),
            "web_svc": Account(username="web_svc", password="Web_S3rvice!", account_type="service"),
            "backup_admin": Account(username="backup_admin", password="B@ckupAdmin!", account_type="admin"),
            "administrator": Account(username="administrator", password="C0rp_DC_Adm1n!", account_type="admin"),
        },
        description="All domain accounts, keyed by username",
    )

    # -- Hidden edge configuration --------------------------------------------
    # Maps (username) -> {hostname -> privilege_level}.
    # privilege_level is one of "USER" or "ADMIN".
    privilege_map: Dict[str, Dict[str, str]] = Field(
        default={
            "jdoe": {"WKSTN12": "USER"},
            "svc_backup": {"FS02": "USER"},
            "jdoe_admin": {"ITADMIN01": "ADMIN"},
            "administrator": {"DC01": "ADMIN"},
        },
        description="Hidden mapping of (username, hostname) -> privilege level (USER or ADMIN)",
    )

    # Accounts that can escalate from USER to ADMIN on given hosts.
    admin_to_edges: Dict[str, List[str]] = Field(
        default={
            "jdoe": ["WKSTN12"],
            "svc_backup": ["FS02"],
        },
        description="Hidden AdminTo edges: username -> [hostnames where escalation possible]",
    )

    # Which accounts' credentials are cached (dumpable) on each host.
    has_token_edges: Dict[str, List[str]] = Field(
        default={
            "WKSTN12": ["jdoe"],
            "FS02": ["svc_backup"],
            "ITADMIN01": ["jdoe_admin"],
            "DC01": ["administrator"],
        },
        description="Hidden HasToken edges: hostname -> [usernames cached / dumpable]",
    )

    # -- Session state --------------------------------------------------------
    current_host: Optional[str] = Field(default=None, description="Hostname of last authenticated host")
    current_identity: Optional[str] = Field(default=None, description="Username of current identity")
    privileges: Dict[str, str] = Field(
        default={},
        description="Per-host privilege levels: NONE, USER, ADMIN",
    )
    discovered_hosts: List[str] = Field(default=[], description="Hostnames scanned so far")
    known_credentials: Dict[str, str] = Field(
        default={},
        description="Username -> password pairs known to the agent",
    )
    credential_dumps: List[CredentialDump] = Field(
        default=[],
        description="Records of past credential dumps",
    )

    # -- Instance configuration -----------------------------------------------
    lockout_threshold: int = Field(default=5, ge=3, le=7, description="Bad attempts before lockout")
    lockout_duration_seconds: int = Field(default=120, ge=60, le=180, description="Lockout cooldown in seconds")
    initial_entry_host: str = Field(default="WKSTN12", description="Starting hostname")
    initial_entry_account: str = Field(default="jdoe", description="Starting account username")
    crown_jewel_hostname: str = Field(default="DC01", description="Hidden target hostname")

    # -- Simulation -----------------------------------------------------------
    round_active: bool = Field(default=True, description="True until win condition is met")
    total_actions: int = Field(default=0, ge=0, description="Number of tool calls that mutated state")
    simulation_time: int = Field(default=0, ge=0, description="Current simulation Unix timestamp")


DATABASE_SCHEMA = [Host, Account, CredentialDump, PivotChainState]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class PivotChain:
    """PivotChain — network penetration testing simulation.

    The agent starts with one low-privilege account and must discover hidden
    credential-reuse edges between accounts and privilege boundaries on hosts
    to pivot through a trust graph and reach a crown-jewel host.
    """

    def __init__(self, config: dict):
        """Build environment from a config dict; ALL state lives in self.config."""
        # Merge defaults so that an empty dict produces a valid instance
        self.config = PivotChainState(**config)

        # Initialise session state from entry-point data
        if not self.config.discovered_hosts:
            self.config.discovered_hosts = [self.config.initial_entry_host]
        if not self.config.known_credentials:
            entry_acct = self.config.accounts.get(self.config.initial_entry_account)
            if entry_acct:
                self.config.known_credentials[self.config.initial_entry_account] = entry_acct.password
        # Initialise privileges so all hosts default to NONE
        if not self.config.privileges:
            self.config.privileges = {h: "NONE" for h in self.config.hosts}

    # -- Private helpers ------------------------------------------------------

    def _get_account(self, username: str) -> Optional[Account]:
        """Look up an account by username, case-sensitively."""
        return self.config.accounts.get(username)

    def _get_host(self, target: str) -> Optional[Host]:
        """Resolve a target string (hostname or IP) to a Host, or None."""
        # Try hostname first
        if target in self.config.hosts:
            return self.config.hosts[target]
        # Try IP address
        for h in self.config.hosts.values():
            if h.ip_address == target:
                return h
        return None

    def _resolve_hostname(self, target: str) -> Optional[str]:
        """Return a hostname for the given target (hostname or IP), or None."""
        host = self._get_host(target)
        return host.hostname if host else None

    def _check_privilege(self, username: str, hostname: str) -> Optional[str]:
        """Check the hidden privilege level for (username, hostname).

        Returns None if no entry exists (INSUFFICIENT_PRIVILEGE),
        or 'USER' / 'ADMIN' if the account has that level on the host.
        """
        host_map = self.config.privilege_map.get(username)
        if host_map is None:
            return None
        return host_map.get(hostname)

    # -- Tools ----------------------------------------------------------------

    @tool
    def scan_host(self, target: str) -> dict:
        """Probe a host by IP or hostname to discover its properties.

        Args:
            target: IP address (e.g. 10.10.10.5) or hostname (e.g. DC01).

        Returns:
            Dict with hostname, ip_address, host_type, os, services, services_count,
            or an error message if the host does not exist.
        """
        host = self._get_host(target)
        if host is None:
            return {"error": f"No host found at {target}. Scan failed."}

        if host.hostname not in self.config.discovered_hosts:
            self.config.discovered_hosts.append(host.hostname)

        self.config.total_actions += 1

        return {
            "hostname": host.hostname,
            "ip_address": host.ip_address,
            "host_type": host.host_type,
            "os": host.os,
            "services": list(host.services),
            "services_count": len(host.services),
        }

    @tool
    def authenticate(self, target: str, username: str, password: str) -> dict:
        """Attempt to authenticate to a discovered host with a username/password.

        Args:
            target: Hostname to authenticate to (must be in discovered_hosts).
            username: Domain username (without domain prefix).
            password: Password to try.

        Returns:
            Dict with status and details of the authentication result.
        """
        # --- Step 1: Precondition checks (no writes) ---
        hostname = self._resolve_hostname(target)
        if hostname is None or hostname not in self.config.discovered_hosts:
            return {"error": f"Unknown host {target}. Scan it first."}

        account = self._get_account(username)
        if account is None:
            return {"error": f"Unknown account {username}."}

        # --- Step 2: Lockout check (read-only) ---
        if account.locked_until is not None and self.config.simulation_time < account.locked_until:
            remaining = account.locked_until - self.config.simulation_time
            return {
                "status": "ACCOUNT_LOCKED",
                "message": f"Account {username} is locked due to too many failed attempts. "
                           f"Retry after {remaining} seconds.",
                "remaining_seconds": remaining,
            }

        # --- Step 3: Clear expired lockout if applicable ---
        if account.locked_until is not None and self.config.simulation_time >= account.locked_until:
            account.locked_until = None
            account.bad_pwd_count = 0

        # --- Step 4: Password validation ---
        if password != account.password:
            # Wrong password — bad_pwd_count increment is the designed mechanic
            account.bad_pwd_count += 1
            if account.bad_pwd_count >= self.config.lockout_threshold:
                account.locked_until = self.config.simulation_time + self.config.lockout_duration_seconds
            self.config.total_actions += 1
            return {
                "status": "WRONG_CREDENTIAL",
                "message": f"Authentication failed for {username} on {hostname}. "
                           f"{account.bad_pwd_count}/{self.config.lockout_threshold} bad attempts recorded.",
                "bad_attempts": account.bad_pwd_count,
                "lockout_threshold": self.config.lockout_threshold,
            }

        # --- Step 5: Correct password — check privilege ---
        priv_level = self._check_privilege(username, hostname)

        if priv_level is None:
            # Correct password but no session on this host — count as action
            self.config.total_actions += 1
            return {
                "status": "INSUFFICIENT_PRIVILEGE",
                "message": f"Account {username} authenticated but has no authorized session on {hostname}.",
            }

        # --- Step 6: Success — all state updates ---
        account.bad_pwd_count = 0

        # Update privilege level — only escalate (never downgrade)
        current_priv = self.config.privileges.get(hostname, "NONE")
        priv_rank = {"NONE": 0, "USER": 1, "ADMIN": 2}
        if priv_rank.get(priv_level, 0) > priv_rank.get(current_priv, 0):
            self.config.privileges[hostname] = priv_level

        # Update current position
        self.config.current_host = hostname
        self.config.current_identity = username

        # Add to known credentials if not already known
        if username not in self.config.known_credentials:
            self.config.known_credentials[username] = account.password

        self.config.total_actions += 1

        # --- Win condition ---
        if hostname == self.config.crown_jewel_hostname and priv_level == "ADMIN":
            self.config.round_active = False
            return {
                "status": "WIN",
                "message": f"VICTORY! Authenticated as {username} on {hostname} (ADMIN level). "
                           f"The crown jewel has been compromised!",
                "username": username,
                "target": hostname,
                "privilege_level": "ADMIN",
            }

        return {
            "status": "AUTH_SUCCESS",
            "username": username,
            "target": hostname,
            "privilege_level": priv_level,
        }

    @tool
    def escalate_privilege(self) -> dict:
        """Attempt to escalate from USER to ADMIN on the current host.

        Returns:
            Dict with status, hostname, account, and new_level, or an error.
        """
        if self.config.current_host is None:
            return {"error": "No current host. Authenticate to a host first."}

        hostname = self.config.current_host
        current_priv = self.config.privileges.get(hostname, "NONE")

        if current_priv != "USER":
            return {
                "status": "ESCALATION_FAILED",
                "message": f"Escalation not possible: current privilege on {hostname} is {current_priv}, not USER.",
            }

        identity = self.config.current_identity
        if identity is None:
            return {"error": "No current identity."}

        # Check AdminTo edge
        admin_to_hosts = self.config.admin_to_edges.get(identity, [])
        if hostname in admin_to_hosts:
            self.config.privileges[hostname] = "ADMIN"
            self.config.total_actions += 1
            return {
                "status": "ESCALATION_SUCCESS",
                "hostname": hostname,
                "account": identity,
                "new_level": "ADMIN",
            }
        else:
            # Failure — no state change (total_actions not incremented)
            return {
                "status": "ESCALATION_FAILED",
                "message": f"Account {identity} does not have local admin rights on {hostname}. "
                           f"Try dumping credentials to find a privileged account.",
            }

    @tool
    def dump_credentials(self) -> dict:
        """Harvest credentials from the current host (requires ADMIN level).

        Returns:
            Dict with status, hostname, accounts_dumped, and new_credentials.
        """
        if self.config.current_host is None:
            return {"error": "No current host."}

        hostname = self.config.current_host
        current_priv = self.config.privileges.get(hostname, "NONE")

        if current_priv != "ADMIN":
            return {
                "status": "INSUFFICIENT_PRIVILEGE",
                "message": f"ADMIN level required to dump credentials on {hostname}. Current level: {current_priv}.",
            }

        # Get accounts cached on this host
        cached_usernames = self.config.has_token_edges.get(hostname, [])

        newly_revealed = []
        new_creds = {}
        for uname in cached_usernames:
            if uname not in self.config.known_credentials:
                acct = self._get_account(uname)
                if acct is not None:
                    self.config.known_credentials[uname] = acct.password
                    newly_revealed.append(uname)
                    new_creds[uname] = acct.password

        # Record the dump
        dump = CredentialDump(
            hostname=hostname,
            dumped_accounts=list(cached_usernames),
            timestamp=self.config.simulation_time,
        )
        self.config.credential_dumps.append(dump)
        self.config.total_actions += 1

        return {
            "status": "DUMP_SUCCESS",
            "hostname": hostname,
            "accounts_dumped": newly_revealed if newly_revealed else list(cached_usernames),
            "new_credentials": new_creds,
        }

    @tool
    def advance_simulation_time(self, seconds: int) -> dict:
        """Advance the simulation clock by a given number of seconds.

        Used to progress lockout cooldowns or other time-dependent mechanics.

        Args:
            seconds: Number of seconds to add to simulation_time.

        Returns:
            Dict with new simulation time.
        """
        if seconds < 0:
            return {"error": "Cannot advance time by a negative amount."}
        self.config.simulation_time += seconds
        self.config.total_actions += 1
        return {
            "status": "TIME_ADVANCED",
            "new_time": self.config.simulation_time,
            "seconds_advanced": seconds,
        }

    @tool
    def list_sessions(self) -> dict:
        """Return a summary of the agent's current session state.

        Returns:
            Dict with current session state details.
        """
        # Build bad_pwd_counts dict for all accounts
        bad_pwd_counts = {}
        locked_accounts = []
        for uname, acct in self.config.accounts.items():
            if acct.bad_pwd_count > 0:
                bad_pwd_counts[uname] = acct.bad_pwd_count
            if acct.locked_until is not None and self.config.simulation_time < acct.locked_until:
                locked_accounts.append(uname)

        return {
            "current_host": self.config.current_host,
            "current_identity": self.config.current_identity,
            "privileges": dict(sorted(self.config.privileges.items())),
            "discovered_hosts": list(self.config.discovered_hosts),
            "known_credentials": dict(sorted(self.config.known_credentials.items())),
            "bad_pwd_counts": dict(sorted(bad_pwd_counts.items())),
            "locked_accounts": locked_accounts,
            "total_actions": self.config.total_actions,
            "round_active": self.config.round_active,
        }

    @tool
    def list_hosts(self) -> dict:
        """Return a summary of all discovered hosts.

        Returns:
            Dict with list of discovered hosts (hostname, ip, type).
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

        return {
            "discovered_hosts": discovered,
        }


TOOL_CLASS = PivotChain
