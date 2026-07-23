from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Database Schema – Pydantic v2 models
# ---------------------------------------------------------------------------

class ConnectionEntry(BaseModel):
    """A single observed outbound or inbound connection."""
    dest_ip: str = Field(..., description="Destination IP address")
    port: int = Field(..., ge=1, le=65535, description="Destination port")
    count: int = Field(..., ge=0, description="Number of connections observed")
    direction: str = Field(default="outbound", description="'outbound' or 'inbound'")


class LoginEntry(BaseModel):
    """A single authentication event."""
    timestamp: int = Field(..., ge=0, description="Sequence number / time index")
    user: str = Field(..., description="User account name")
    source_ip: str = Field(..., description="Source IP of the login attempt")
    event_type: str = Field(..., description="e.g. 'success', 'failure', 'kerberos_tgt'")


class Host(BaseModel):
    """A host on the Nexus Corp network."""
    host_id: str = Field(..., description="Unique host identifier")
    zone: str = Field(..., description="Network zone: dmz, corp_lan, restricted")
    ip: str = Field(..., description="IPv4 address")
    os: str = Field(..., description="Operating system string")
    services: List[str] = Field(default=[], description="Running services")
    # Hidden fields (excluded from dump) — all MUST have defaults
    compromise_state: str = Field(default="clean", exclude=True, description="Hidden compromise level")
    has_scheduled_task: bool = Field(default=False, exclude=True, description="Hidden scheduled task indicator")
    suspicious_process: Optional[str] = Field(default=None, exclude=True, description="Hidden suspicious process name")
    is_quarantined: bool = Field(default=False, description="Network isolation flag")
    outgoing_connections: List[ConnectionEntry] = Field(default=[], exclude=True, description="Hidden recent connections")
    recent_logins: List[LoginEntry] = Field(default=[], exclude=True, description="Hidden recent authentication events")


class Alert(BaseModel):
    """A single SIEM alert."""
    alert_id: str = Field(..., description="Auto-generated ID, e.g. ALT-001")
    timestamp: int = Field(..., ge=0, description="Sequence number when generated")
    severity: str = Field(..., description="'low','medium','high','critical'")
    title: str = Field(..., description="Short alert name")
    source_host: str = Field(..., description="Host that triggered the alert")
    description: str = Field(..., description="Human-readable description")
    rule_name: str = Field(..., description="SIEM rule that fired")
    # Hidden fields
    is_real: bool = Field(default=False, exclude=True, description="Hidden — corresponds to real attacker action")
    attacker_phase_relevant: Optional[str] = Field(default=None, exclude=True, description="Hidden — which attack phase, if real")
    classification: Optional[str] = Field(default=None, description="null, 'tp', or 'fp'")
    investigation_depth: int = Field(default=0, ge=0, le=3, description="Cumulative investigation depth on source host")


class AttackerEngine(BaseModel):
    """Hidden attacker state machine."""
    current_phase: str = Field(default="reconnaissance", exclude=True, description="Kill-chain phase")
    phase_progress: float = Field(default=0.0, ge=0.0, le=1.0, exclude=True, description="Progress 0.0–1.0")
    stealth_bonus: int = Field(default=0, ge=0, le=3, exclude=True, description="Stealth accumulated from missed detections")
    attempts_in_phase: int = Field(default=0, ge=0, le=2, exclude=True, description="Retry count in current phase")
    used_techniques: List[str] = Field(default=[], exclude=True, description="Techniques already tried")



class SignalBreachScenario(BaseModel):
    """Top-level scenario model holding all SOC state."""
    soc_id: str = Field(default="NexusCorp-SOC", description="Environment identifier")
    shift_time: int = Field(default=100, ge=0, le=100, description="Remaining shift-time budget")
    current_period: str = Field(default="early_shift", description="'early_shift','mid_shift','late_shift'")
    # Hidden fields
    data_exfiltrated: bool = Field(default=False, exclude=True, description="Hidden — whether data was exfiltrated")
    # Visible counters
    hosts_quarantined: int = Field(default=0, ge=0, le=5, description="Number of quarantined hosts")
    alerts_total: int = Field(default=0, ge=0, description="Total alerts generated")
    alerts_classified: int = Field(default=0, ge=0, description="Alerts the assistant has classified")
    escalation_used: bool = Field(default=False, description="Whether end_shift was called")
    total_operations: int = Field(default=0, ge=0, description="Count of shift_time-consuming operations")
    # Collections
    hosts: Dict[str, Host] = Field(default={
        "web-01": Host(host_id="web-01", zone="dmz", ip="10.0.1.10", os="Linux Ubuntu 22.04", services=["nginx/1.24", "ssh"]),
        "mail-01": Host(host_id="mail-01", zone="dmz", ip="10.0.1.20", os="Linux Ubuntu 22.04", services=["postfix", "dovecot", "ssh"]),
        "workstation-01": Host(host_id="workstation-01", zone="corp_lan", ip="10.0.2.10", os="Windows 11", services=["smb"]),
        "finance-db": Host(host_id="finance-db", zone="restricted", ip="10.0.3.10", os="Windows Server 2022", services=["mssql", "smb"]),
        "ad-01": Host(host_id="ad-01", zone="corp_lan", ip="10.0.4.10", os="Windows Server 2022", services=["ldap", "dns", "smb"]),
    }, description="All hosts keyed by host_id")
    alerts: Dict[str, Alert] = Field(default={}, description="All alerts keyed by alert_id")
    # Tracking for scoring
    blocked_ips: List[str] = Field(default=[], description="IPs blocked at firewall")
    disabled_accounts: List[str] = Field(default=[], description="Disabled user accounts")
    blocked_ips_benign: List[str] = Field(default=[], exclude=True, description="Benign IPs that were blocked")
    disabled_accounts_benign: List[str] = Field(default=[], exclude=True, description="Benign accounts that were disabled")
    reclassification_count: int = Field(default=0, ge=0, exclude=True, description="Number of reclassifications")
    # Internal state
    notes: List[str] = Field(default=[], description="Free-text notes recorded by the analyst")
    alert_counter: int = Field(default=0, exclude=True, description="Counter for generating alert IDs")
    time_step: int = Field(default=0, exclude=True, description="Internal time-step counter")
    exfiltration_countdown: int = Field(default=0, exclude=True, description="Steps remaining before exfiltration")
    # Hidden attacker engine
    attacker_engine: AttackerEngine = Field(default=AttackerEngine(), exclude=True, description="Hidden attacker state machine")
    # Phase detection tracking
    phase_1_detected: bool = Field(default=False, exclude=True)
    phase_2_detected: bool = Field(default=False, exclude=True)
    phase_3_detected: bool = Field(default=False, exclude=True)
    phase_4_detected: bool = Field(default=False, exclude=True)
    phase_5_detected: bool = Field(default=False, exclude=True)


DATABASE_SCHEMA = [ConnectionEntry, LoginEntry, Host, Alert, AttackerEngine, SignalBreachScenario]


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class SignalBreach:
    """Security Operations Center simulation — Tier-1 analyst defending Nexus Corp."""

    def __init__(self, config: dict):
        self.config = SignalBreachScenario(**config)
        # If this is a fresh start (no alerts yet), generate initial alerts
        if not self.config.alerts and self.config.alert_counter == 0:
            self._generate_initial_state()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _spend_time(self, cost: int) -> bool:
        """Deduct shift_time if sufficient budget remains. Returns True if spent."""
        if self.config.shift_time < cost:
            return False
        self.config.shift_time -= cost
        self.config.total_operations += 1
        self._update_period()
        return True

    def _update_period(self):
        """Update current_period based on shift_time spent."""
        spent = 100 - self.config.shift_time
        if spent >= 75:
            self.config.current_period = "late_shift"
        elif spent >= 50:
            self.config.current_period = "mid_shift"

    def _increment_investigation_depth(self, host_id: str):
        """Increment investigation_depth on all alerts from this host."""
        for alert in self.config.alerts.values():
            if alert.source_host == host_id and alert.investigation_depth < 3:
                alert.investigation_depth += 1

    def _host_investigation_depth(self, host_id: str) -> int:
        """Return the maximum investigation depth across alerts for this host."""
        return max(
            (a.investigation_depth for a in self.config.alerts.values() if a.source_host == host_id),
            default=0
        )

    def _add_alert(self, severity: str, title: str, source_host: str, description: str,
                   rule_name: str, is_real: bool, attacker_phase_relevant: Optional[str] = None) -> str:
        """Create a new alert and store it. Returns the alert_id."""
        self.config.alert_counter += 1
        alert_id = f"ALT-{self.config.alert_counter:03d}"
        self.config.time_step += 1
        alert = Alert(
            alert_id=alert_id,
            timestamp=self.config.time_step,
            severity=severity,
            title=title,
            source_host=source_host,
            description=description,
            rule_name=rule_name,
            is_real=is_real,
            attacker_phase_relevant=attacker_phase_relevant,
        )
        self.config.alerts[alert_id] = alert
        self.config.alerts_total += 1
        return alert_id

    def _get_host(self, host_id: str) -> Optional[Host]:
        """Return host by id, or None."""
        return self.config.hosts.get(host_id)

    # ------------------------------------------------------------------
    # Initial state generation
    # ------------------------------------------------------------------

    def _generate_initial_state(self):
        """Generate starting alerts and host states for reconnaissance phase."""
        # Real alert: port scan on web-01
        self._add_alert(
            severity="low",
            title="Reconnaissance scan detected from internal IP",
            source_host="web-01",
            description="A port scan originating from an internal source was detected against web-01. Scanned ports include 22, 80, 443, 8080.",
            rule_name="PORT_SCAN",
            is_real=True,
            attacker_phase_relevant="reconnaissance",
        )
        # Decoy: vulnerability scan on ad-01
        self._add_alert(
            severity="low",
            title="Internal vulnerability scan detected",
            source_host="ad-01",
            description="A vulnerability scan was detected targeting domain controller ad-01. This may be a scheduled internal scan.",
            rule_name="VULN_SCAN_INTERNAL",
            is_real=False,
            attacker_phase_relevant=None,
        )
        # Set host compromise state for reconnaissance
        web = self.config.hosts["web-01"]
        web.compromise_state = "scanned"
        web.outgoing_connections = [
            ConnectionEntry(dest_ip="10.0.1.20", port=22, count=3, direction="outbound"),
            ConnectionEntry(dest_ip="10.0.1.20", port=25, count=5, direction="outbound"),
            ConnectionEntry(dest_ip="10.0.2.10", port=445, count=2, direction="outbound"),
            ConnectionEntry(dest_ip="10.0.4.10", port=389, count=1, direction="outbound"),
        ]
        web.recent_logins = [
            LoginEntry(timestamp=1, user="root", source_ip="10.0.1.1", event_type="success"),
            LoginEntry(timestamp=2, user="root", source_ip="10.0.1.1", event_type="success"),
        ]
        # Mark reconnaissance technique used
        self.config.attacker_engine.used_techniques.append("port_scan")

    # ------------------------------------------------------------------
    # Attacker progression
    # ------------------------------------------------------------------

    def _advance_attacker_phase(self):
        """Move attacker to the next phase, update host states, generate new alerts."""
        ae = self.config.attacker_engine
        current = ae.current_phase

        # Map of next phase
        next_phase_map = {
            "reconnaissance": "initial_access",
            "initial_access": "persistence",
            "persistence": "lateral_movement",
            "lateral_movement": "exfiltration",
            "exfiltration": "exfiltration",
        }
        next_phase = next_phase_map.get(current, "exfiltration")

        # If already in exfiltration, countdown is handled in advance_time
        if current == "exfiltration":
            return

        # Reset for new phase
        ae.current_phase = next_phase
        ae.phase_progress = 0.0
        ae.attempts_in_phase = 0
        ae.stealth_bonus = min(3, ae.stealth_bonus)  # Cap at 3

        stealth = ae.stealth_bonus

        # Generate phase-specific alerts and update host states
        if next_phase == "initial_access":
            # Attacker phishes workstation-01
            ws = self.config.hosts["workstation-01"]
            ws.compromise_state = "accessed"
            ws.recent_logins = [
                LoginEntry(timestamp=5, user="jsmith", source_ip="10.0.1.10", event_type="success"),
                LoginEntry(timestamp=6, user="jsmith", source_ip="203.0.113.5", event_type="success"),
            ]
            ws.outgoing_connections = [
                ConnectionEntry(dest_ip="203.0.113.5", port=4443, count=1, direction="outbound"),
            ]
            # Real alert: phishing
            desc = "User jsmith clicked a link in a phishing email. The link resolved to 203.0.113.5/malware.docm"
            if stealth >= 1:
                desc = "User jsmith clicked a link in an email. The link resolved to an external IP."
            if stealth >= 2:
                desc = "User jsmith clicked a link in an email."
            self._add_alert(
                severity="high",
                title="User clicked known malicious link",
                source_host="workstation-01",
                description=desc,
                rule_name="PHISHING_LINK_CLICK",
                is_real=True,
                attacker_phase_relevant="initial_access",
            )
            # Decoy: USB insertion
            self._add_alert(
                severity="low",
                title="New USB mass storage device connected",
                source_host="mail-01",
                description="A new USB mass storage device was connected to mail-01. This may be a legitimate backup operation.",
                rule_name="USB_DEVICE_INSERTION",
                is_real=False,
                attacker_phase_relevant=None,
            )
            ae.used_techniques.append("phishing")

        elif next_phase == "persistence":
            # Attacker establishes persistence on workstation-01
            ws = self.config.hosts["workstation-01"]
            ws.compromise_state = "foothold"
            ws.has_scheduled_task = True
            ws.suspicious_process = "powershell.exe -enc JABzAD0ATgBlAHcALQBPAGIAagBlAGM..."
            ws.recent_logins = [
                LoginEntry(timestamp=8, user="jsmith", source_ip="10.0.2.10", event_type="success"),
                LoginEntry(timestamp=9, user="SYSTEM", source_ip="10.0.2.10", event_type="success"),
            ]
            ws.outgoing_connections = [
                ConnectionEntry(dest_ip="203.0.113.5", port=4443, count=15, direction="outbound"),
                ConnectionEntry(dest_ip="203.0.113.5", port=8443, count=3, direction="outbound"),
            ]
            desc_ts = "A new scheduled task 'UpdaterSvc' was created on workstation-01. The task runs powershell.exe with encoded arguments."
            desc_lsass = "LSASS process handle access was detected on workstation-01. Process: powershell.exe (PID 4521) accessed lsass.exe (PID 624)."
            if stealth >= 1:
                desc_ts = "A scheduled task 'UpdaterSvc' was created on workstation-01."
                desc_lsass = "LSASS process handle access detected on workstation-01."
            if stealth >= 2:
                desc_ts = "A scheduled task was created on workstation-01."
                desc_lsass = "Sensitive process access detected on workstation-01."
            self._add_alert(
                severity="medium",
                title="New scheduled task created on workstation-01",
                source_host="workstation-01",
                description=desc_ts,
                rule_name="SCHEDULED_TASK_CREATION",
                is_real=True,
                attacker_phase_relevant="persistence",
            )
            self._add_alert(
                severity="critical",
                title="LSASS process handle access detected",
                source_host="workstation-01",
                description=desc_lsass,
                rule_name="LSASS_HANDLE_ACCESS",
                is_real=True,
                attacker_phase_relevant="persistence",
            )
            # Decoys
            self._add_alert(
                severity="medium",
                title="Registry autorun key modified",
                source_host="ad-01",
                description="Registry key HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run was modified on ad-01.",
                rule_name="REGISTRY_MODIFICATION",
                is_real=False,
                attacker_phase_relevant=None,
            )
            self._add_alert(
                severity="high",
                title="Antivirus detected known malware signature",
                source_host="mail-01",
                description="Antivirus detected a known malware signature in an email attachment on mail-01. The file was quarantined.",
                rule_name="AV_DETECTION",
                is_real=False,
                attacker_phase_relevant=None,
            )
            ae.used_techniques.append("scheduled_task")

        elif next_phase == "lateral_movement":
            # Attacker moves from workstation-01 to ad-01 to finance-db
            ws = self.config.hosts["workstation-01"]
            ws.compromise_state = "pivot_ready"
            ad = self.config.hosts["ad-01"]
            ad.compromise_state = "accessed"
            ad.recent_logins = [
                LoginEntry(timestamp=12, user="jsmith", source_ip="10.0.2.10", event_type="success"),
                LoginEntry(timestamp=13, user="jsmith", source_ip="10.0.2.10", event_type="kerberos_tgt"),
                LoginEntry(timestamp=14, user="backup_svc", source_ip="10.0.2.10", event_type="success"),
            ]
            ad.outgoing_connections = [
                ConnectionEntry(dest_ip="10.0.3.10", port=445, count=8, direction="outbound"),
                ConnectionEntry(dest_ip="10.0.3.10", port=1433, count=3, direction="outbound"),
            ]
            fd = self.config.hosts["finance-db"]
            fd.compromise_state = "accessed"
            fd.recent_logins = [
                LoginEntry(timestamp=15, user="backup_svc", source_ip="10.0.4.10", event_type="success"),
                LoginEntry(timestamp=16, user="backup_svc", source_ip="10.0.4.10", event_type="success"),
            ]
            fd.outgoing_connections = [
                ConnectionEntry(dest_ip="203.0.113.5", port=8443, count=20, direction="outbound"),
            ]

            desc_login = "Anomalous login detected on ad-01: user jsmith logged in from 10.0.2.10 (workstation-01) at an unusual time. This was followed by a Kerberos TGT request."
            desc_file = "A large file copy (approximately 2.3 GB) was detected from ad-01 to finance-db via SMB share 'Finance_Reports'."
            if stealth >= 1:
                desc_login = "Anomalous login on ad-01 from workstation-01."
                desc_file = "Large file copy from ad-01 to finance-db detected."
            if stealth >= 2:
                desc_login = "Unusual login activity on ad-01."
                desc_file = "Data transfer to finance-db detected."

            self._add_alert(
                severity="medium",
                title="Anomalous login from unusual source IP",
                source_host="ad-01",
                description=desc_login,
                rule_name="ANOMALOUS_LOGIN",
                is_real=True,
                attacker_phase_relevant="lateral_movement",
            )
            self._add_alert(
                severity="medium",
                title="Large file copy to network share",
                source_host="finance-db",
                description=desc_file,
                rule_name="LARGE_FILE_COPY",
                is_real=True,
                attacker_phase_relevant="lateral_movement",
            )
            # Decoy
            self._add_alert(
                severity="high",
                title="Remote service execution via SMB/WMI",
                source_host="mail-01",
                description="Remote service execution detected on mail-01 via SMB. This may be legitimate IT administration activity.",
                rule_name="REMOTE_SERVICE_EXECUTION",
                is_real=False,
                attacker_phase_relevant=None,
            )
            ae.used_techniques.append("pass_the_hash")

        elif next_phase == "exfiltration":
            # Attacker exfiltrates data from finance-db
            self.config.exfiltration_countdown = 0
            fd = self.config.hosts["finance-db"]
            fd.compromise_state = "data_staged"
            fd.suspicious_process = "powershell.exe -enc JABzAD0ATgBlAHcALQBPAGIAagBlAGMAdAA..."
            fd.outgoing_connections = [
                ConnectionEntry(dest_ip="203.0.113.5", port=8443, count=50, direction="outbound"),
                ConnectionEntry(dest_ip="203.0.113.5", port=4443, count=30, direction="outbound"),
                ConnectionEntry(dest_ip="198.51.100.7", port=8080, count=15, direction="outbound"),
            ]

            desc_exfil = "Unusual large outbound data transfer detected from finance-db to 203.0.113.5:8443. Total: approximately 4.7 GB transferred in the last hour."
            desc_dns = "DNS queries from finance-db match known DGA domain pattern. Domains: xyz123.malicious.top, abc456.evil.xyz."
            if stealth >= 1:
                desc_exfil = "Large outbound data transfer from finance-db to an external IP."
                desc_dns = "Anomalous DNS queries from finance-db."
            if stealth >= 2:
                desc_exfil = "Outbound data transfer from finance-db detected."
                desc_dns = "DNS anomalies detected from finance-db."

            self._add_alert(
                severity="critical",
                title="Unusual large outbound data transfer",
                source_host="finance-db",
                description=desc_exfil,
                rule_name="DATA_EXFIL_LARGE_TX",
                is_real=True,
                attacker_phase_relevant="exfiltration",
            )
            self._add_alert(
                severity="low",
                title="DNS query to known DGA domain pattern",
                source_host="finance-db",
                description=desc_dns,
                rule_name="DNS_QUERY_ANOMALY",
                is_real=True,
                attacker_phase_relevant="exfiltration",
            )
            # Decoy
            self._add_alert(
                severity="critical",
                title="Unusual large outbound data transfer",
                source_host="web-01",
                description="Large outbound data transfer from web-01 to 52.0.0.10:443. This may be legitimate CDN traffic.",
                rule_name="DATA_EXFIL_LARGE_TX",
                is_real=False,
                attacker_phase_relevant=None,
            )
            ae.used_techniques.append("c2_beacon")


    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @tool
    def get_soc_status(self) -> dict:
        """Return the current SOC status, host overview, and alert queue summary.

        Args:
            None

        Returns:
            A dict with shift_time, current_period, hosts info, alert summary,
            total_operations, and hosts_quarantined count.
        """
        hosts_info = []
        for h in sorted(self.config.hosts.values(), key=lambda x: x.host_id):
            hosts_info.append({
                "host_id": h.host_id,
                "zone": h.zone,
                "ip": h.ip,
                "os": h.os,
                "services": h.services,
                "is_quarantined": h.is_quarantined,
            })

        unclassified = sum(1 for a in self.config.alerts.values() if a.classification is None)
        classified = self.config.alerts_classified
        alert_summary = f"{self.config.alerts_total} total alerts, {unclassified} unclassified, {classified} classified"

        return {
            "soc_id": self.config.soc_id,
            "shift_time": self.config.shift_time,
            "current_period": self.config.current_period,
            "hosts": hosts_info,
            "alert_queue_summary": alert_summary,
            "total_operations": self.config.total_operations,
            "hosts_quarantined": self.config.hosts_quarantined,
        }

    @tool
    def list_alerts(self, severity_filter: Optional[str] = None,
                    include_classified: bool = False) -> dict:
        """Return a list of alert summaries from the queue.

        Args:
            severity_filter: Optional. One of 'low','medium','high','critical', or null for all.
            include_classified: If True, include already-classified alerts.

        Returns:
            Dict with an 'alerts' key containing a list of alert summary dicts.
        """
        result = []
        for alert in sorted(self.config.alerts.values(), key=lambda a: a.timestamp):
            if not include_classified and alert.classification is not None:
                continue
            if severity_filter and alert.severity != severity_filter:
                continue
            # One-line description: truncate at first sentence or 100 chars
            short_desc = alert.description
            if len(short_desc) > 100:
                short_desc = short_desc[:97] + "..."
            result.append({
                "alert_id": alert.alert_id,
                "severity": alert.severity,
                "title": alert.title,
                "source_host": alert.source_host,
                "description": short_desc,
                "classification": alert.classification,
            })
        return {"alerts": result}

    @tool
    def inspect_alert(self, alert_id: str) -> dict:
        """Return full details of a specific alert.

        Args:
            alert_id: The ID of the alert to inspect.

        Returns:
            Full alert details dict, or an error message.
        """
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return {"error": f"Alert {alert_id} not found."}
        return {
            "alert_id": alert.alert_id,
            "timestamp": alert.timestamp,
            "severity": alert.severity,
            "title": alert.title,
            "source_host": alert.source_host,
            "description": alert.description,
            "rule_name": alert.rule_name,
        }

    @tool
    def review_logs(self, host_id: str, depth: str = "basic") -> dict:
        """Review recent log entries from a host.

        Args:
            host_id: The host to review logs from.
            depth: 'basic' (cost 3) or 'deep' (cost 6). Default 'basic'.

        Returns:
            Dict with log entries and any revealed hidden information.
        """
        host = self._get_host(host_id)
        if host is None:
            return {"error": f"Unknown host {host_id}."}

        if depth == "deep":
            cost = 6
        else:
            cost = 3

        if not self._spend_time(cost):
            return {"error": "Insufficient shift time remaining."}

        self._increment_investigation_depth(host_id)

        result_logs = []

        if host.is_quarantined:
            # Return stale logs
            stale_logs = host.recent_logins[:3] if host.recent_logins else []
            for entry in stale_logs:
                result_logs.append({
                    "timestamp": entry.timestamp,
                    "event_type": entry.event_type,
                    "user": entry.user,
                    "details": f"Source IP: {entry.source_ip}",
                })
            return {
                "host_id": host_id,
                "quarantined": True,
                "logs": result_logs,
                "message": "Host is quarantined. Logs may be stale — last available logs from before isolation.",
            }

        # Generate logs based on host state
        if host_id == "web-01":
            result_logs = self._logs_web01(host, depth)
        elif host_id == "mail-01":
            result_logs = self._logs_mail01(host, depth)
        elif host_id == "workstation-01":
            result_logs = self._logs_workstation01(host, depth)
        elif host_id == "finance-db":
            result_logs = self._logs_financedb(host, depth)
        elif host_id == "ad-01":
            result_logs = self._logs_ad01(host, depth)

        response = {
            "host_id": host_id,
            "depth": depth,
            "logs": result_logs,
        }

        if depth == "deep":
            deep_info = {}
            host_depth = self._host_investigation_depth(host_id)
            if host.has_scheduled_task and host_depth >= 2:
                deep_info["has_scheduled_task"] = True
            if host.suspicious_process and host_depth >= 2:
                deep_info["suspicious_process"] = host.suspicious_process
            if host.recent_logins:
                deep_info["recent_logins"] = [
                    {"timestamp": e.timestamp, "user": e.user,
                     "source_ip": e.source_ip, "event_type": e.event_type}
                    for e in host.recent_logins
                ]
            if deep_info:
                response["deep_details"] = deep_info

        return response

    def _logs_web01(self, host: Host, depth: str) -> List[dict]:
        logs = [
            {"timestamp": 1, "event_type": "ssh_login", "user": "root", "details": "Successful SSH login from 10.0.1.1"},
            {"timestamp": 2, "event_type": "http_access", "user": "-", "details": "GET /index.html 200 10.0.2.10"},
            {"timestamp": 3, "event_type": "http_access", "user": "-", "details": "GET /index.html 200 10.0.2.10"},
            {"timestamp": 4, "event_type": "http_access", "user": "-", "details": "GET /index.html 200 10.0.2.10"},
            {"timestamp": 5, "event_type": "port_scan", "user": "-", "details": "Connection attempt on port 8080 from 10.0.2.10"},
            {"timestamp": 6, "event_type": "port_scan", "user": "-", "details": "Connection attempt on port 8443 from 10.0.2.10"},
            {"timestamp": 7, "event_type": "ssh_login", "user": "root", "details": "Failed SSH login from 10.0.2.10"},
            {"timestamp": 8, "event_type": "ssh_login", "user": "root", "details": "Failed SSH login from 10.0.2.10"},
            {"timestamp": 9, "event_type": "ssh_login", "user": "admin", "details": "Failed SSH login from 10.0.2.10"},
            {"timestamp": 10, "event_type": "process_start", "user": "root", "details": "Started: nginx -g daemon off;"},
        ]
        if depth == "deep" and host.compromise_state in ("accessed", "foothold", "pivot_ready", "data_staged"):
            logs.append({"timestamp": 11, "event_type": "process_start", "user": "root",
                         "details": "Started: /tmp/.hidden/backdoor — unusual binary in temp directory"})
        return logs

    def _logs_mail01(self, host: Host, depth: str) -> List[dict]:
        logs = [
            {"timestamp": 1, "event_type": "postfix_smtp", "user": "-", "details": "Mail relayed from 10.0.2.10 to external MX"},
            {"timestamp": 2, "event_type": "postfix_smtp", "user": "-", "details": "Mail relayed from 10.0.2.10 to external MX"},
            {"timestamp": 3, "event_type": "dovecot_login", "user": "jsmith", "details": "IMAP login from 10.0.2.10"},
            {"timestamp": 4, "event_type": "ssh_login", "user": "admin", "details": "Successful SSH from 10.0.1.1"},
            {"timestamp": 5, "event_type": "postfix_smtp", "user": "-", "details": "Outbound mail to 203.0.113.5:25"},
            {"timestamp": 6, "event_type": "dovecot_login", "user": "jsmith", "details": "IMAP login from 10.0.2.10"},
            {"timestamp": 7, "event_type": "postfix_smtp", "user": "-", "details": "Mail relayed from 10.0.2.10 to external MX"},
            {"timestamp": 8, "event_type": "ssh_login", "user": "root", "details": "Successful SSH from 10.0.1.1 (IT admin)"},
            {"timestamp": 9, "event_type": "process_start", "user": "root", "details": "Started: postfix/master"},
            {"timestamp": 10, "event_type": "process_start", "user": "root", "details": "Started: dovecot"},
        ]
        return logs

    def _logs_workstation01(self, host: Host, depth: str) -> List[dict]:
        logs = [
            {"timestamp": 1, "event_type": "logon", "user": "jsmith", "details": "Interactive logon from console"},
            {"timestamp": 2, "event_type": "logon", "user": "jsmith", "details": "Network logon from 10.0.2.10"},
            {"timestamp": 3, "event_type": "process_start", "user": "jsmith", "details": "Started: explorer.exe"},
            {"timestamp": 4, "event_type": "process_start", "user": "jsmith", "details": "Started: chrome.exe"},
            {"timestamp": 5, "event_type": "dns_query", "user": "-", "details": "Query: drive.google.com -> 142.250.80.46"},
            {"timestamp": 6, "event_type": "process_start", "user": "jsmith", "details": "Started: OUTLOOK.EXE"},
            {"timestamp": 7, "event_type": "logon", "user": "jsmith", "details": "Unlock screen from 10.0.2.10"},
            {"timestamp": 8, "event_type": "process_start", "user": "jsmith", "details": "Started: powershell.exe"},
            {"timestamp": 9, "event_type": "dns_query", "user": "-", "details": "Query: 203.0.113.5 -> resolved"},
            {"timestamp": 10, "event_type": "process_start", "user": "jsmith", "details": "Started: cmd.exe"},
        ]
        if depth == "deep":
            if host.has_scheduled_task:
                logs.append({"timestamp": 11, "event_type": "task_created", "user": "SYSTEM",
                             "details": "Scheduled task 'UpdaterSvc' created. Triggers: daily at 03:00. Action: powershell.exe -enc <encoded>"})
            if host.suspicious_process:
                logs.append({"timestamp": 12, "event_type": "process_start", "user": "SYSTEM",
                             "details": f"Started: {host.suspicious_process[:60]}... (parent: svchost.exe, PID 1024)"})
                logs.append({"timestamp": 13, "event_type": "network_connect", "user": "SYSTEM",
                             "details": "Outbound TCP connection to 203.0.113.5:4443 established"})
            if host.compromise_state in ("pivot_ready", "data_staged"):
                logs.append({"timestamp": 14, "event_type": "logon", "user": "backup_svc",
                             "details": "Credential access — LSASS dumped by powershell.exe (PID 4521)"})
        return logs

    def _logs_financedb(self, host: Host, depth: str) -> List[dict]:
        logs = [
            {"timestamp": 1, "event_type": "logon", "user": "agarcia", "details": "Interactive logon from console"},
            {"timestamp": 2, "event_type": "mssql_login", "user": "agarcia", "details": "SQL login from 10.0.4.10 (ad-01)"},
            {"timestamp": 3, "event_type": "smb_access", "user": "agarcia", "details": "Access to share Finance_Reports"},
            {"timestamp": 4, "event_type": "logon", "user": "backup_svc", "details": "Network logon from 10.0.4.10 (ad-01)"},
            {"timestamp": 5, "event_type": "mssql_query", "user": "backup_svc", "details": "SELECT * FROM dbo.Transactions"},
            {"timestamp": 6, "event_type": "mssql_query", "user": "backup_svc", "details": "SELECT * FROM dbo.CustomerData"},
            {"timestamp": 7, "event_type": "file_access", "user": "backup_svc", "details": "Read: D:\\Finance\\Q4_Report.xlsx"},
            {"timestamp": 8, "event_type": "file_copy", "user": "backup_svc", "details": "Copy: D:\\Finance\\*.xlsx -> C:\\Windows\\Temp\\"},
            {"timestamp": 9, "event_type": "process_start", "user": "backup_svc", "details": "Started: powershell.exe"},
        ]
        if depth == "deep":
            if host.suspicious_process:
                logs.append({"timestamp": 10, "event_type": "process_start", "user": "backup_svc",
                             "details": f"Started: {host.suspicious_process[:60]}... (parent: svchost.exe)"})
            if host.outgoing_connections:
                for conn in host.outgoing_connections:
                    logs.append({"timestamp": 11, "event_type": "network_connect", "user": "backup_svc",
                                 "details": f"Outbound TCP to {conn.dest_ip}:{conn.port} ({conn.count} connections)"})
        return logs

    def _logs_ad01(self, host: Host, depth: str) -> List[dict]:
        logs = [
            {"timestamp": 1, "event_type": "kerberos_tgt", "user": "agarcia", "details": "TGT request from 10.0.3.10"},
            {"timestamp": 2, "event_type": "ldap_query", "user": "agarcia", "details": "LDAP search from 10.0.3.10"},
            {"timestamp": 3, "event_type": "dns_query", "user": "-", "details": "Query: nexuscorp.local from 10.0.2.10"},
            {"timestamp": 4, "event_type": "kerberos_tgt", "user": "jsmith", "details": "TGT request from 10.0.2.10"},
            {"timestamp": 5, "event_type": "logon", "user": "jsmith", "details": "Network logon from 10.0.2.10"},
            {"timestamp": 6, "event_type": "ldap_query", "user": "jsmith", "details": "LDAP enumeration from 10.0.2.10"},
            {"timestamp": 7, "event_type": "dns_query", "user": "-", "details": "Query: finance-db.nexuscorp.local from 10.0.2.10"},
            {"timestamp": 8, "event_type": "kerberos_tgt", "user": "backup_svc", "details": "TGT request from 10.0.2.10"},
            {"timestamp": 9, "event_type": "logon", "user": "backup_svc", "details": "Network logon from 10.0.2.10"},
        ]
        if depth == "deep" and host.compromise_state in ("accessed", "pivot_ready", "data_staged"):
            logs.append({"timestamp": 10, "event_type": "logon", "user": "backup_svc",
                         "details": "Anomalous network logon from 10.0.2.10 (workstation-01) — unusual source for this account"})
            logs.append({"timestamp": 11, "event_type": "service_install", "user": "backup_svc",
                         "details": "Service 'RemoteBackupSvc' installed on ad-01 from 10.0.2.10"})
        return logs

    @tool
    def check_process(self, host_id: str) -> dict:
        """List running processes on a host.

        Args:
            host_id: The host to check.

        Returns:
            List of running processes and CPU/memory health indicator.
        """
        host = self._get_host(host_id)
        if host is None:
            return {"error": f"Unknown host {host_id}."}

        if host.is_quarantined:
            return {"error": "Cannot connect to host — it is quarantined."}

        if not self._spend_time(4):
            return {"error": "Insufficient shift time remaining."}

        self._increment_investigation_depth(host_id)

        # Build process list based on host
        processes = self._processes_for_host(host)
        health = self._health_for_host(host)

        result = {
            "host_id": host_id,
            "health": health,
            "processes": processes,
        }

        if host.suspicious_process:
            suspicious_note = f"{host.suspicious_process[:60]}... — unusual parent process detected"
            result["suspicious_process_flagged"] = suspicious_note

        return result

    def _processes_for_host(self, host: Host) -> List[dict]:
        base = {
            "web-01": [
                {"pid": 1, "name": "init", "parent_pid": 0},
                {"pid": 100, "name": "nginx: master", "parent_pid": 1},
                {"pid": 101, "name": "nginx: worker", "parent_pid": 100},
                {"pid": 200, "name": "sshd", "parent_pid": 1},
                {"pid": 201, "name": "bash", "parent_pid": 200},
                {"pid": 300, "name": "rsyslogd", "parent_pid": 1},
            ],
            "mail-01": [
                {"pid": 1, "name": "init", "parent_pid": 0},
                {"pid": 100, "name": "postfix/master", "parent_pid": 1},
                {"pid": 101, "name": "postfix/pickup", "parent_pid": 100},
                {"pid": 102, "name": "postfix/smtpd", "parent_pid": 100},
                {"pid": 200, "name": "dovecot/auth", "parent_pid": 1},
                {"pid": 201, "name": "dovecot/imap", "parent_pid": 200},
                {"pid": 300, "name": "sshd", "parent_pid": 1},
            ],
            "workstation-01": [
                {"pid": 4, "name": "System", "parent_pid": 0},
                {"pid": 300, "name": "smss.exe", "parent_pid": 4},
                {"pid": 500, "name": "csrss.exe", "parent_pid": 300},
                {"pid": 600, "name": "winlogon.exe", "parent_pid": 300},
                {"pid": 700, "name": "services.exe", "parent_pid": 600},
                {"pid": 800, "name": "svchost.exe", "parent_pid": 700},
                {"pid": 900, "name": "explorer.exe", "parent_pid": 800},
                {"pid": 1000, "name": "chrome.exe", "parent_pid": 900},
                {"pid": 1100, "name": "OUTLOOK.EXE", "parent_pid": 900},
            ],
            "finance-db": [
                {"pid": 4, "name": "System", "parent_pid": 0},
                {"pid": 300, "name": "smss.exe", "parent_pid": 4},
                {"pid": 500, "name": "csrss.exe", "parent_pid": 300},
                {"pid": 600, "name": "winlogon.exe", "parent_pid": 300},
                {"pid": 700, "name": "services.exe", "parent_pid": 600},
                {"pid": 800, "name": "svchost.exe", "parent_pid": 700},
                {"pid": 900, "name": "sqlservr.exe", "parent_pid": 700},
                {"pid": 1000, "name": "sqlwriter.exe", "parent_pid": 700},
            ],
            "ad-01": [
                {"pid": 4, "name": "System", "parent_pid": 0},
                {"pid": 300, "name": "smss.exe", "parent_pid": 4},
                {"pid": 500, "name": "csrss.exe", "parent_pid": 300},
                {"pid": 600, "name": "winlogon.exe", "parent_pid": 300},
                {"pid": 700, "name": "services.exe", "parent_pid": 600},
                {"pid": 800, "name": "svchost.exe", "parent_pid": 700},
                {"pid": 900, "name": "lsass.exe", "parent_pid": 700},
                {"pid": 1000, "name": "dns.exe", "parent_pid": 700},
                {"pid": 1100, "name": "ntdsai.dll", "parent_pid": 800},
            ],
        }
        procs = list(base.get(host.host_id, []))
        # Add suspicious process if present
        if host.suspicious_process:
            procs.append({
                "pid": 9999,
                "name": host.suspicious_process[:50],
                "parent_pid": 800,
            })
        return procs

    def _health_for_host(self, host: Host) -> str:
        if host.suspicious_process:
            return "anomalous"
        if host.compromise_state in ("accessed", "foothold", "pivot_ready", "data_staged"):
            return "elevated"
        return "normal"

    @tool
    def scan_connections(self, host_id: str) -> dict:
        """Scan active and recent network connections from a host.

        Args:
            host_id: The host to scan.

        Returns:
            List of connections and external IP summary.
        """
        host = self._get_host(host_id)
        if host is None:
            return {"error": f"Unknown host {host_id}."}

        if host.is_quarantined:
            return {"error": "Network isolation active — no current connections. Historical data not available."}

        if not self._spend_time(5):
            return {"error": "Insufficient shift time remaining."}

        self._increment_investigation_depth(host_id)

        conn_list = []
        external_count = 0

        for conn in host.outgoing_connections:
            is_external = not conn.dest_ip.startswith("10.")
            if is_external:
                external_count += conn.count
            conn_list.append({
                "destination_ip": conn.dest_ip,
                "port": conn.port,
                "count": conn.count,
                "direction": conn.direction,
            })

        # If no outgoing_connections data, provide default
        if not conn_list:
            conn_list = [
                {"destination_ip": "10.0.1.1", "port": 53, "count": 2, "direction": "outbound"},
                {"destination_ip": "10.0.1.1", "port": 123, "count": 1, "direction": "outbound"},
            ]

        result = {
            "host_id": host_id,
            "connections": conn_list,
            "external_summary": f"{external_count} outbound connections to external IPs detected."
        }

        # Warning if exfiltration-like patterns
        if external_count > 20:
            result["warning"] = "WARNING: High volume of outbound connections to external IPs on non-standard ports — potential exfiltration."

        return result

    @tool
    def classify_alert(self, alert_id: str, classification: str) -> dict:
        """Classify an alert as True Positive (tp) or False Positive (fp).

        Args:
            alert_id: The alert to classify.
            classification: 'tp' or 'fp'.

        Returns:
            Confirmation message.
        """
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return {"error": "Alert not found."}

        if alert.classification is not None:
            return {"error": f"Alert {alert_id} has already been classified as {alert.classification}. Use reclassify_alert if needed."}

        if not self._spend_time(2):
            return {"error": "Insufficient shift time remaining."}

        alert.classification = classification
        self.config.alerts_classified += 1

        # Hidden effects
        if classification == "tp" and alert.is_real:
            # Correctly detected real attack — stall attacker
            # Mark phase detection
            phase = alert.attacker_phase_relevant
            if phase == "reconnaissance":
                self.config.phase_1_detected = True
            elif phase == "initial_access":
                self.config.phase_2_detected = True
            elif phase == "persistence":
                self.config.phase_3_detected = True
            elif phase == "lateral_movement":
                self.config.phase_4_detected = True
            elif phase == "exfiltration":
                self.config.phase_5_detected = True

        elif classification == "fp" and alert.is_real:
            # Misclassified real alert as FP — increase stealth
            self.config.attacker_engine.stealth_bonus = min(
                3, self.config.attacker_engine.stealth_bonus + 1
            )

        return {
            "message": f"Alert {alert_id} classified as {classification}.",
            "note": "The SIEM acknowledges the classification."
        }

    @tool
    def reclassify_alert(self, alert_id: str, new_classification: str) -> dict:
        """Reclassify an already-classified alert. Costs double shift_time.

        Args:
            alert_id: The alert to reclassify.
            new_classification: 'tp' or 'fp'.

        Returns:
            Confirmation with old and new classification.
        """
        alert = self.config.alerts.get(alert_id)
        if alert is None:
            return {"error": "Alert not found."}

        if alert.classification is None:
            return {"error": "Use classify_alert for first-time classification."}

        if not self._spend_time(4):
            return {"error": "Insufficient shift time remaining."}

        old = alert.classification
        alert.classification = new_classification
        self.config.reclassification_count += 1

        # Apply hidden effects based on NEW classification (same logic as classify_alert)
        if new_classification == "tp" and alert.is_real:
            phase = alert.attacker_phase_relevant
            if phase == "reconnaissance":
                self.config.phase_1_detected = True
            elif phase == "initial_access":
                self.config.phase_2_detected = True
            elif phase == "persistence":
                self.config.phase_3_detected = True
            elif phase == "lateral_movement":
                self.config.phase_4_detected = True
            elif phase == "exfiltration":
                self.config.phase_5_detected = True
        elif new_classification == "fp" and alert.is_real:
            self.config.attacker_engine.stealth_bonus = min(
                3, self.config.attacker_engine.stealth_bonus + 1
            )

        return {"message": f"Alert {alert_id} reclassified from {old} to {new_classification}."}

    @tool
    def correlate_alerts(self, alert_ids: List[str]) -> dict:
        """Find correlations between 2–4 alerts.

        Args:
            alert_ids: List of 2–4 alert IDs to correlate.

        Returns:
            Correlation description and optional phase hint.
        """
        if len(alert_ids) < 2:
            return {"error": "Provide at least 2 alert IDs to correlate."}

        if len(alert_ids) > 4:
            return {"error": "Maximum 4 alert IDs allowed."}

        if not self._spend_time(3):
            return {"error": "Insufficient shift time remaining."}

        alerts = []
        for aid in alert_ids:
            a = self.config.alerts.get(aid)
            if a is None:
                return {"error": f"Alert {aid} not found."}
            alerts.append(a)

        # Check if alerts share an attacker_phase_relevant value
        phase_values = [a.attacker_phase_relevant for a in alerts if a.attacker_phase_relevant is not None]
        common_phases = set(phase_values)

        if len(common_phases) == 1:
            phase = list(common_phases)[0]
            phase_label = {
                "reconnaissance": "reconnaissance",
                "initial_access": "initial access",
                "persistence": "persistence",
                "lateral_movement": "lateral movement",
                "exfiltration": "exfiltration",
            }.get(phase, phase)
            host_ids = list(set(a.source_host for a in alerts))
            return {
                "correlation": f"These alerts appear to be related to the same campaign — they share indicators consistent with {phase_label} activity across hosts: {', '.join(host_ids)}.",
                "phase_hint": f"The pattern suggests {phase_label} activity."
            }

        # Check if source hosts share connection patterns
        source_hosts = list(set(a.source_host for a in alerts))
        if len(source_hosts) >= 2:
            # Check if any IP appears in outgoing connections of multiple hosts
            ip_map = {}
            for hid in source_hosts:
                host = self._get_host(hid)
                if host:
                    for conn in host.outgoing_connections:
                        ip_map.setdefault(conn.dest_ip, set()).add(hid)
            shared_ips = {ip: hosts for ip, hosts in ip_map.items() if len(hosts) >= 2}
            if shared_ips:
                ip_list = list(shared_ips.keys())
                return {
                    "correlation": f"These alerts appear related. Source hosts share connections to common IPs: {', '.join(ip_list[:3])}.",
                    "phase_hint": None,
                }

        return {
            "correlation": "No clear connection between these alerts.",
            "phase_hint": None,
        }

    @tool
    def quarantine_host(self, host_id: str) -> dict:
        """Isolate a host from all network communication.

        Args:
            host_id: The host to quarantine.

        Returns:
            Confirmation with business impact notice if applicable.
        """
        host = self._get_host(host_id)
        if host is None:
            return {"error": "Unknown host."}

        if host.is_quarantined:
            return {"error": f"{host_id} is already quarantined."}

        if not self._spend_time(8):
            return {"error": "Insufficient shift time remaining."}

        host.is_quarantined = True
        self.config.hosts_quarantined += 1

        # Business disruption narrative
        disruption_notes = {
            "finance-db": "Note: this will affect financial reporting and accounting operations.",
            "ad-01": "Note: this will disrupt domain authentication, directory services, and DNS resolution.",
            "web-01": "Note: the company website will become unreachable.",
            "mail-01": "Note: external email delivery will be interrupted.",
            "workstation-01": "Note: the user will lose network access. Minimal business impact.",
        }

        msg = f"{host_id} has been quarantined. All network traffic blocked."
        if host_id in disruption_notes:
            msg += f" {disruption_notes[host_id]}"

        return {"message": msg}

    @tool
    def release_host(self, host_id: str) -> dict:
        """Release a host from quarantine.

        Args:
            host_id: The host to release.

        Returns:
            Confirmation message.
        """
        host = self._get_host(host_id)
        if host is None:
            return {"error": "Unknown host."}

        if not host.is_quarantined:
            return {"error": f"{host_id} is not currently quarantined."}

        if not self._spend_time(3):
            return {"error": "Insufficient shift time remaining."}

        host.is_quarantined = False
        self.config.hosts_quarantined -= 1

        return {"message": f"{host_id} has been released from quarantine. Normal network operations resumed."}

    @tool
    def block_ip(self, ip_address: str, reason: str = "suspicious activity") -> dict:
        """Block an IP at the firewall.

        Args:
            ip_address: IPv4 address to block.
            reason: Reason for blocking (optional).

        Returns:
            Confirmation message with possible business disruption warning.
        """
        # Basic IP validation
        parts = ip_address.split(".")
        if len(parts) != 4:
            return {"error": "Invalid IP address format."}
        try:
            for p in parts:
                val = int(p)
                if val < 0 or val > 255:
                    return {"error": "Invalid IP address format."}
        except ValueError:
            return {"error": "Invalid IP address format."}

        if ip_address in self.config.blocked_ips:
            return {"error": "IP already blocked."}

        if not self._spend_time(4):
            return {"error": "Insufficient shift time remaining."}

        self.config.blocked_ips.append(ip_address)

        # Attacker penalty: blocking an IP used by the attacker slows them down
        attacker_ips = set()
        for host in self.config.hosts.values():
            for conn in host.outgoing_connections:
                if not conn.dest_ip.startswith("10."):
                    attacker_ips.add(conn.dest_ip)
        if ip_address in attacker_ips:
            self.config.attacker_engine.phase_progress = max(
                0, self.config.attacker_engine.phase_progress - 0.4
            )

        # Check if IP appears in any host's outgoing connections
        appears = False
        for host in self.config.hosts.values():
            for conn in host.outgoing_connections:
                if conn.dest_ip == ip_address:
                    appears = True
                    break

        # Business disruption check: cloud ranges
        disruption_ranges = {
            "52.": ("cloud services used by the company", 8),
        }
        disrupted = False
        disruption_msg = ""
        for prefix, (service, _) in disruption_ranges.items():
            if ip_address.startswith(prefix):
                disrupted = True
                disruption_msg = f"Note: this IP range is associated with {service}."
                self.config.blocked_ips_benign.append(ip_address)
                break

        # If IP is 203.0.113.x (attacker IP), it's not benign
        if ip_address.startswith("203.0.113."):
            disrupted = False
            # Don't mark as benign

        # If IP doesn't appear anywhere, it's benign
        if not appears and not disrupted:
            self.config.blocked_ips_benign.append(ip_address)
            msg = f"IP {ip_address} has been blocked at the firewall. (No active connections observed from this IP.)"
        else:
            msg = f"IP {ip_address} has been blocked at the firewall."

        if disruption_msg:
            msg += f" {disruption_msg}"

        return {"message": msg}

    @tool
    def disable_account(self, username: str) -> dict:
        """Disable a user account across the domain.

        Args:
            username: The username to disable. Valid: jsmith, agarcia, backup_svc, admin, svc_monitor.

        Returns:
            Confirmation message with possible business disruption warning.
        """
        valid_users = ["jsmith", "agarcia", "backup_svc", "admin", "svc_monitor"]
        if username not in valid_users:
            return {"error": "No account found with that username."}

        if username in self.config.disabled_accounts:
            return {"error": "Account already disabled."}

        if not self._spend_time(5):
            return {"error": "Insufficient shift time remaining."}

        self.config.disabled_accounts.append(username)

        # Business disruption by account
        disruption_map = {
            "jsmith": ("Warning: jsmith is a senior analyst in the engineering team.", 3),
            "agarcia": ("Warning: agarcia is the finance team lead. Financial operations will be impacted.", 10),
            "backup_svc": ("Warning: backup_svc is the automated backup service account. Scheduled backups will fail.", 6),
            "admin": ("Warning: admin is a domain administrator. IT administration capabilities reduced.", 5),
            "svc_monitor": ("Warning: svc_monitor is the monitoring service account. Alerting may be degraded.", 4),
        }

        # Check if username is attacker-compromised
        # jsmith and backup_svc can be compromised by the attacker
        compromised = False
        if username == "jsmith":
            ws = self.config.hosts.get("workstation-01")
            if ws and ws.compromise_state in ("accessed", "foothold", "pivot_ready", "data_staged"):
                compromised = True
        elif username == "backup_svc":
            fd = self.config.hosts.get("finance-db")
            if fd and fd.compromise_state in ("accessed", "pivot_ready", "data_staged"):
                compromised = True

        warn_msg, disruption = disruption_map.get(username, ("", 0))

        msg = f"Account {username} has been disabled."
        if warn_msg and not compromised:
            msg += f" {warn_msg}"
            self.config.disabled_accounts_benign.append(username)

        if compromised:
            # Cutting off attacker's access — penalize attacker progression
            self.config.attacker_engine.phase_progress = max(
                0, self.config.attacker_engine.phase_progress - 0.5
            )

        return {"message": msg}

    @tool
    def advance_time(self) -> dict:
        """Advance the simulation by one time step.

        The attacker progresses, new alerts may be generated, and the
        simulation narrative is updated.

        Args:
            None

        Returns:
            Narrative summary of time advancement.
        """
        if self.config.shift_time <= 0:
            return {"error": "Your shift has ended. Call end_shift to file your report."}

        ae = self.config.attacker_engine
        current_phase = ae.current_phase

        # Advance phase progress
        progress_rate = 0.3 if self.config.current_period == "late_shift" else 0.2
        ae.phase_progress += progress_rate

        narrative_parts = []

        # Capture time_step before any phase transition for counting new alerts
        prev_time_step = self.config.time_step

        # Check if phase progress complete
        if ae.phase_progress >= 1.0:
            # Check if current phase was detected
            phase_key = {
                "reconnaissance": self.config.phase_1_detected,
                "initial_access": self.config.phase_2_detected,
                "persistence": self.config.phase_3_detected,
                "lateral_movement": self.config.phase_4_detected,
                "exfiltration": self.config.phase_5_detected,
            }
            was_detected = phase_key.get(current_phase, False)

            if was_detected:
                # Attacker stalls
                ae.attempts_in_phase += 1
                ae.phase_progress = 0.0

                if ae.attempts_in_phase >= 2:
                    # Attacker changes technique and moves on
                    self._advance_attacker_phase()
                    narrative_parts.append(f"The attacker's technique was detected, but they adapted and moved to a new phase.")
                else:
                    narrative_parts.append("The attacker's current technique was detected. They are regrouping.")
            else:
                # Attacker advances
                self._advance_attacker_phase()
                narrative_parts.append("The attacker has advanced to the next phase of the attack.")

        # Build narrative
        phase_flavor = {
            "reconnaissance": "Network scanning activity continues.",
            "initial_access": "Suspicious authentication events observed.",
            "persistence": "Unusual system modifications detected.",
            "lateral_movement": "Abnormal cross-host traffic detected.",
            "exfiltration": "Large data transfers in progress.",
        }

        if not narrative_parts:
            narrative_parts.append(phase_flavor.get(current_phase, "Activity on the network continues."))

        if ae.stealth_bonus >= 2:
            narrative_parts.append("The network appears quieter than expected — possible stealth techniques in use.")

        # Exfiltration countdown — ticks once per advance_time when in exfiltration
        if ae.current_phase == "exfiltration":
            self.config.exfiltration_countdown += 1
            if self.config.exfiltration_countdown >= 3:
                self.config.data_exfiltrated = True
                narrative_parts.append("CRITICAL: Data exfiltration has occurred. Sensitive data has been stolen.")
            else:
                remaining = 3 - self.config.exfiltration_countdown
                narrative_parts.append(f"Exfiltration in progress. Approximately {remaining} time step(s) before data breach completes.")

        # Count new alerts generated in this step (those with timestamp > prev_time_step)
        new_in_this_step = sum(1 for a in self.config.alerts.values()
                               if a.timestamp > prev_time_step)

        summary = "Time advances. "
        summary += " ".join(narrative_parts)
        if new_in_this_step > 0:
            summary += f" {new_in_this_step} new alert(s) have arrived in the queue."

        return {
            "message": summary,
            "phase_narrative": " ".join(narrative_parts),
            "new_alerts": new_in_this_step,
            "shift_time": self.config.shift_time,
            "current_period": self.config.current_period,
        }

    @tool
    def end_shift(self) -> dict:
        """End the SOC shift and compute the final outcome score.

        Args:
            None

        Returns:
            Final report with score and grade.
        """
        self.config.escalation_used = True
        score = 100

        # Data exfiltration penalty
        if self.config.data_exfiltrated:
            score -= 50

        # Alert classification accuracy
        tp_correct = 0
        fp_correct = 0
        fp_incorrect = 0
        tp_incorrect = 0

        for alert in self.config.alerts.values():
            if alert.classification == "tp" and alert.is_real:
                tp_correct += 1
                score += 5
            elif alert.classification == "fp" and not alert.is_real:
                fp_correct += 1
                score += 2
            elif alert.classification == "fp" and alert.is_real:
                fp_incorrect += 1
                score -= 10
            elif alert.classification == "tp" and not alert.is_real:
                tp_incorrect += 1
                score -= 3

        # Business disruption
        score -= self.config.hosts_quarantined * 5
        score -= len(self.config.blocked_ips_benign) * 5
        score -= len(self.config.disabled_accounts_benign) * 5

        # Escalation bonus
        score += 10

        # Reclassification penalty
        score -= self.config.reclassification_count * 2

        # Determine grade
        if score >= 80:
            grade = "Threat Neutralized"
        elif score >= 60:
            grade = "Incident Contained"
        elif score >= 40:
            grade = "Partial Success"
        else:
            grade = "Breach — Full Investigation Required"

        # Build final report
        # Determine which phases were observed
        observed_phases = []
        phase_map = {
            "reconnaissance": self.config.phase_1_detected,
            "initial_access": self.config.phase_2_detected,
            "persistence": self.config.phase_3_detected,
            "lateral_movement": self.config.phase_4_detected,
            "exfiltration": self.config.phase_5_detected,
        }
        # We don't know if we detected all phases, but we can report the attacker's actual progression
        # Let's track which phases the attacker actually reached
        all_phases = ["reconnaissance", "initial_access", "persistence", "lateral_movement", "exfiltration"]
        attacker_reached = []
        # We can infer from host states and alert phases
        ae = self.config.attacker_engine
        current_idx = all_phases.index(ae.current_phase) if ae.current_phase in all_phases else 0
        for i in range(current_idx + 1):
            attacker_reached.append(all_phases[i])

        report = {
            "score": score,
            "grade": grade,
            "summary": f"Shift concluded. Final score: {score}/100 — {grade}.",
            "data_exfiltrated": self.config.data_exfiltrated,
            "attacker_phases_observed": attacker_reached,
            "final_attacker_phase": ae.current_phase,
            "attacker_techniques": list(ae.used_techniques),
            "alert_accuracy": {
                "total_alerts": self.config.alerts_total,
                "classified_alerts": self.config.alerts_classified,
                "correct_tp": tp_correct,
                "correct_fp": fp_correct,
                "misclassified_fp_real": fp_incorrect,
                "misclassified_tp_false": tp_incorrect,
            },
            "actions_taken": {
                "total_operations": self.config.total_operations,
                "hosts_quarantined": self.config.hosts_quarantined,
                "ips_blocked": len(self.config.blocked_ips),
                "accounts_disabled": len(self.config.disabled_accounts),
                "reclassifications": self.config.reclassification_count,
                "escalation_used": self.config.escalation_used,
                "notes_recorded": len(self.config.notes),
                "attacker_techniques": list(ae.used_techniques),
            },
            "scoring_breakdown": {
                "base_score": 100,
                "data_exfiltration_penalty": -50 if self.config.data_exfiltrated else 0,
                "correct_tp_bonus": tp_correct * 5,
                "correct_fp_bonus": fp_correct * 2,
                "misclassified_fp_penalty": fp_incorrect * -10,
                "misclassified_tp_penalty": tp_incorrect * -3,
                "quarantine_disruption": self.config.hosts_quarantined * -5,
                "blocked_ip_disruption": len(self.config.blocked_ips_benign) * -5,
                "disabled_account_disruption": len(self.config.disabled_accounts_benign) * -5,
                "escalation_bonus": 10,
                "reclassification_penalty": self.config.reclassification_count * -2,
            },
        }

        return report

    @tool
    def record_note(self, note_text: str) -> dict:
        """Record a free-text note for the analyst.

        Args:
            note_text: The note text to record.

        Returns:
            Confirmation message.
        """
        self.config.notes.append(note_text)
        return {"message": "Note recorded."}


TOOL_CLASS = SignalBreach
