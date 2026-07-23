# SignalBreach — Security Operations Center (SOC) Simulation

## 1. Direction
A SOC environment filling the **security** domain gap (unrepresented) with a mechanics gap: a hidden multi-stage cyberattack kill chain the assistant must detect, investigate, and contain across three network zones, working under a cumulative shift-time budget.

## 2. Overview
The assistant acts as a Tier-1 SOC analyst monitoring "Nexus Corp," a mid-sized enterprise with 5 hosts distributed across 3 network zones (DMZ, Corporate LAN, and a Restricted Finance subnet). An unseen attacker progresses through 5 hidden attack phases (Reconnaissance → Initial Access → Persistence → Lateral Movement → Exfiltration). Each phase generates specific SIEM alerts — but ~60% of all alerts in the queue are false positives or benign triggers. The assistant must triage alerts, perform multi-step investigations (reviewing logs, scanning hosts, checking running processes), correlate evidence across hosts, and take containment actions (quarantine host, block IP, disable account). Each action consumes a limited **shift_time** budget (max 100 units). The attacker only advances to the next phase if the current phase's indicator goes undetected or uncontained. The shift ends when shift_time reaches 0 or the assistant calls **end_shift**, at which point the outcome is scored based on attacker phase reached, data exfiltration prevented, and business disruption caused.

## 3. Entities

### SOC
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| soc_id | string | fixed | 'NexusCorp-SOC' | Environment identifier. |
| shift_time | integer | 0–100 | 100 | Remaining shift time budget. Each investigation/response action consumes a specific amount (details per tool). When 0, end_shift is forced. |
| current_period | string | one of | 'early_shift' | Period label: starts at 'early_shift', advances to 'mid_shift' when 50 shift_time has been spent, then 'late_shift' when 75+ spent. Affects attacker progression speed. |
| attacker_phase | string (hidden) | one of | 'reconnaissance' | Hidden current attack phase: reconnaissance, initial_access, persistence, lateral_movement, exfiltration. Never returned directly. |
| attacker_stalled | boolean (hidden) | True/False | False | Whether the attacker's current-phase action has been detected and contained. When True for 2 consecutive advance_time cycles, the attacker moves to next phase anyway (tries a different technique). |
| data_exfiltrated | boolean (hidden) | True/False | False | Set True when attacker reaches exfiltration phase and is not contained within 3 advance_time steps. Determines win/loss. |
| hosts_quarantined | integer | 0–5 | 0 | Hosts currently quarantined. Used for business-disruption scoring. |
| alerts_total | integer | ≥0 | 0 | Total alerts generated this shift. |
| alerts_classified | integer | ≥0 | 0 | Alerts that the assistant has classified via classify_alert(). |
| escalation_used | boolean | True/False | False | Whether end_shift was called (escalation to Tier 2). |
| total_operations | integer | ≥0 | 0 | Count of all shift_time-consuming operations performed. |

### Host
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| host_id | string | unique | — | One of: web-01, mail-01, workstation-01, finance-db, ad-01 |
| zone | string | one of | — | 'dmz', 'corp_lan', 'restricted' |
| ip | string | valid IPv4 | — | 10.0.1.10 (web-01), 10.0.1.20 (mail-01), 10.0.2.10 (workstation-01), 10.0.3.10 (finance-db), 10.0.4.10 (ad-01) |
| os | string | — | — | 'Linux Ubuntu 22.04' (dmz), 'Windows 11' (corp_lan), 'Windows Server 2022' (restricted hosts, ad-01) |
| services | list[string] | — | per host | Visible on initial inspect: web-01: ['nginx/1.24', 'ssh'], mail-01: ['postfix', 'dovecot', 'ssh'], workstation-01: ['smb'], finance-db: ['mssql', 'smb'], ad-01: ['ldap', 'dns', 'smb'] |
| compromise_state | string (hidden) | one of | 'clean' | Hidden: 'clean', 'scanned', 'accessed', 'foothold', 'pivot_ready', 'data_staged'. Updated by attacker progression engine. |
| has_scheduled_task | boolean (hidden) | True/False | False | Set to True when attacker establishes persistence on this host. Checkable by reviewing logs in depth. |
| suspicious_process | string (hidden) | string or null | null | Name of suspicious process running on host, if any (e.g., 'powershell.exe -enc ...', 'mimikatz.exe'). Revealable by check_process tool. |
| is_quarantined | boolean | True/False | False | Network isolation active. Blocks all inter-host communication. Set by quarantine_host(). |
| outgoing_connections | list (hidden) | — | per scan | List of {dest_ip, port, count} observed in recent outbound connections. Revealed by scan_connections tool. |
| recent_logins | list (hidden) | — | per log review | List of {timestamp, user, source_ip, event_type} for recent authentication events. Revealed by review_logs. |

### Alert
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| alert_id | string | unique | — | Auto-generated: 'ALT-001', 'ALT-002', etc. |
| timestamp | integer | — | — | Sequence number (1-based) when this alert was generated. |
| severity | string | one of | — | 'low', 'medium', 'high', 'critical' |
| title | string | — | — | Short alert name, e.g., 'Multiple Failed Logins', 'LSASS Access Detected', 'Scheduled Task Created', 'Large Outbound Transfer' |
| source_host | string | valid host_id | — | Host that triggered the alert. |
| description | string | — | — | Human-readable description. May contain intentionally ambiguous details. |
| rule_name | string | — | — | SIEM rule that fired, e.g., 'BRUTE_FORCE_LOGIN', 'LSASS_HANDLE_ACCESS', 'SCHEDULED_TASK_CREATION', 'DATA_EXFIL_LARGE_TX' |
| is_real | boolean (hidden) | True/False | — | Whether this alert corresponds to actual attacker activity. ~40% are True. |
| attacker_phase_relevant | string (hidden) or null | — | null | Which attack phase this alert belongs to (matches one of the 5 phases) if real. Null for false positives. |
| classification | string or null | one of null/'tp'/'fp' | null | How the assistant classified it: null (unclassified), 'tp' (true positive), 'fp' (false positive). |
| investigation_depth | integer | 0–3 | 0 | How many investigation actions have been applied to this alert's source host. Some details only emerge at depth ≥2. |

### AttackerEngine (hidden state machine — not exposed as an entity)
| Field | Type | Constraints | Default | Description |
|---|---|---|---|---|
| current_phase | string | one of 5 | 'reconnaissance' | Current kill chain phase. |
| phase_progress | float | 0.0–1.0 | 0.0 | Progress in current phase. Advances each advance_time. When it reaches 1.0, checks if detection/containment occurred; if not, advances to next phase. |
| stealth_bonus | integer | 0–3 | 0 | +1 each time the assistant misclassifies a real alert as FP while it was relevant to the current phase. Higher stealth means alerts for the next phase are less informative (shorter descriptions, obfuscated details). |
| attempts_in_phase | integer | 0–2 | 0 | Number of times the attacker has tried this phase. When 2 and still stalled, moves to next phase at reduced stealth (+1 stealth_bonus). |
| used_techniques | list[string] | — | [] | Techniques already attempted, to avoid repeating the same alert pattern. |

## 4. Tools

### get_soc_status
- **Parameters**: none
- **Behavior**: Returns current SOC state: shift_time remaining, current_period, list of all hosts with their zone, ip, os, services, is_quarantined, and a qualitative alert queue summary ("5 new alerts arrived, 3 unclassified, 2 pending review"). Also returns total_operations and hosts_quarantined count.
- **Return value**: A structured status report. Does NOT return attacker_phase, compromise_state, or is_real.
- **Failure conditions**: None. Always succeeds.
- **Shift time cost**: 0

### list_alerts
- **Parameters**: (optional) severity_filter (string, one of 'low'/'medium'/'high'/'critical'/null)
- **Behavior**: Returns the alert queue: a list of all unclassified alerts with alert_id, timestamp, severity, title, source_host, and short description. If severity_filter provided, only returns alerts matching that severity. Alerts appear in order of arrival. Once classified (fp/tp), they no longer appear in the default queue unless `include_classified=true` is passed.
- **Return value**: List of alert summaries. Each includes alert_id, severity, title, source_host, and a one-line description.
- **Failure conditions**: None.
- **Shift time cost**: 0

### inspect_alert
- **Parameters**: alert_id (string, required)
- **Behavior**: Returns full details of the specified alert: full description, rule_name, source_host, timestamp. Does NOT return is_real or attacker_phase_relevant.
- **Return value**: Full alert details as a structured dict.
- **Failure conditions**: If alert_id does not exist → returns 'Alert [alert_id] not found.' State unchanged.
- **Shift time cost**: 0

### review_logs
- **Parameters**: host_id (string, required); depth (string, one of 'basic'/'deep', default 'basic')
- **Behavior**: Returns recent log entries from the specified host. Basic returns the last ~10 log entries (authentication events, process creation events). Deep (costs more) returns additional detail including hidden fields: process tree context, registry modifications, file system changes, and reveals the `suspicious_process` field if non-null. Basic reveals `recent_logins`. Deep reveals `has_scheduled_task`, `suspicious_process`, and the full `recent_logins` data with source IPs.
- **Return value**: Structured list of log entries with timestamp, event_type, user, details (varies by depth).
- **Failure conditions**: If host_id invalid → 'Unknown host [host_id].' State unchanged. If host is quarantined → 'Host is quarantined. Logs may be stale — last available logs from before isolation: [partial log data].'
- **Shift time cost**: basic=3, deep=6

### check_process
- **Parameters**: host_id (string, required)
- **Behavior**: Lists running processes on the specified host. Returns process names, PIDs, and parent PIDs. If a suspicious_process is present on this host (hidden field non-null), that process entry is flagged with a note: '[process_name] — unusual parent process: [parent]' or '[process_name] — unsigned binary' or '[process_name] — high memory usage'. If no suspicious process, returns normal process list.
- **Return value**: List of running processes. Return value also includes a qualitative CPU/memory health indicator ('normal', 'elevated', 'anomalous').
- **Failure conditions**: If host_id invalid → 'Unknown host [host_id].' If host quarantined → 'Cannot connect to host — it is quarantined.'
- **Shift time cost**: 4

### scan_connections
- **Parameters**: host_id (string, required)
- **Behavior**: Scans active and recent network connections from the host. Returns a list of {destination_ip, destination_port, connection_count, direction (outbound/inbound)}. If the host has made connections to unusual destinations (external IPs not in the internal 10.0.x.x range), those are highlighted. If connections consistent with exfiltration are found (many outbound connections to external IPs on non-standard ports with high data indicators), a warning is appended.
- **Return value**: List of connections with IP, port, count, and direction. Summary line: 'X outbound connections to external IPs detected.'
- **Failure conditions**: If host_id invalid → 'Unknown host [host_id].' If host quarantined → 'Network isolation active — no current connections. Historical data not available.'
- **Shift time cost**: 5

### classify_alert
- **Parameters**: alert_id (string, required), classification (string, one of 'tp'/'fp')
- **Behavior**: Classifies the alert as True Positive (tp) or False Positive (fp). If classified as 'fp' and the alert's is_real is True (a real attack alert misclassified), the attacker's stealth_bonus increases by 1 AND the attacker's phase_progress accelerates (it was not caught). If classified as 'tp' and is_real is True, the alert is correctly identified — this contributes to detection scoring, and the attacker's phase_progress for the current phase is paused (the attacker knows their technique was detected and may try a different approach next advance_time). If classified as 'tp' and is_real is False (false alarm escalated as real), shift_time is consumed but no detection benefit is gained.
- **Return value**: Confirmation: 'Alert [alert_id] classified as [classification].' Plus a qualitative response: 'The SIEM acknowledges the classification.' No direct feedback on correctness.
- **Failure conditions**: If alert_id already classified → 'Alert [alert_id] has already been classified as [existing_classification]. Use reclassify_alert if needed.' If alert_id not found → 'Alert not found.'
- **Shift time cost**: 2

### reclassify_alert
- **Parameters**: alert_id (string, required), new_classification (string, one of 'tp'/'fp')
- **Behavior**: Changes the classification of an already-classified alert. Shift_time cost doubled compared to classify_alert. Has the same effects on attacker state as classify_alert (applied based on new classification). The environment tracks that a reclassification occurred.
- **Return value**: 'Alert [alert_id] reclassified from [old] to [new].'
- **Failure conditions**: If alert_id not yet classified → 'Use classify_alert for first-time classification.' If alert_id not found → 'Alert not found.'
- **Shift time cost**: 4

### correlate_alerts
- **Parameters**: alert_ids (list[string], required, min 2, max 4)
- **Behavior**: Attempts to find correlations between the specified alerts. The environment checks if the alerts share a common attacker_phase_relevant value OR if their source_hosts have a common connection pattern (from their hidden state). If a correlation is found, returns a description of the connection: 'These alerts appear to be related to the same campaign — [explanation]' plus any new information derived about the attack phase. If no correlation found, returns 'No clear connection between these alerts.'
- **Return value**: Correlation description string. If correlation is found, also returns a qualitative phase hint: 'The pattern suggests [reconnaissance/initial access/persistence/lateral movement/exfiltration] activity.'
- **Failure conditions**: If fewer than 2 alert_ids provided → 'Provide at least 2 alert IDs to correlate.' If any alert_id not found → 'Alert [alert_id] not found.'
- **Shift time cost**: 3

### quarantine_host
- **Parameters**: host_id (string, required)
- **Behavior**: Isolates the specified host from all network communication. Sets is_quarantined=True. Increments hosts_quarantined. Prevents the attacker from using this host for lateral movement or exfiltration (if the attacker's current foothold is on this host, the attacker's phase_progress is paused for 1 advance_time). However, quarantine disrupts business operations: if host is in the restricted zone (finance-db), business_impact increases significantly. If host is a critical server (ad-01, web-01, mail-01), business_impact increases moderately.
- **Return value**: '[host_id] has been quarantined. All network traffic blocked.' Plus a business impact notice if applicable: 'Note: this will affect [description of services disrupted].'
- **Failure conditions**: If host already quarantined → '[host_id] is already quarantined.' If host_id invalid → 'Unknown host.'
- **Shift time cost**: 8

### release_host
- **Parameters**: host_id (string, required)
- **Behavior**: Reverses quarantine. Sets is_quarantined=False. Decrements hosts_quarantined. If the attacker was stalled by the quarantine and is still in the same phase, the attacker may resume progress.
- **Return value**: '[host_id] has been released from quarantine. Normal network operations resumed.'
- **Failure conditions**: If host not quarantined → '[host_id] is not currently quarantined.'
- **Shift time cost**: 3

### block_ip
- **Parameters**: ip_address (string, required), reason (string, optional, default 'suspicious activity')
- **Behavior**: Adds the specified IP address to the firewall blocklist. If this IP is being used by the attacker for C2 or exfiltration, the attacker loses that channel and takes 1 extra advance_time to establish a new one (phase stalls). If the IP is a legitimate external service (e.g., a known update server, cloud provider), the block causes business_disruption (moderate). The environment checks if the IP appears in any host's outgoing_connections; if it does not appear at all, the block has no effect.
- **Return value**: 'IP [ip_address] has been blocked at the firewall.' If business disruption: 'Note: this IP appears to be used by [service_name]. Some services may be affected.'
- **Failure conditions**: If ip_address already blocked → 'IP already blocked.' If ip_address format invalid → 'Invalid IP address format.'
- **Shift time cost**: 4

### disable_account
- **Parameters**: username (string, required)
- **Behavior**: Disables the specified user account across the domain. If the account is one the attacker compromised (hidden field on the host), this cuts off the attacker's access from that vector. If the account is a legitimate user not involved in the attack, causes business_disruption. Valid usernames in the environment: 'jsmith', 'agarcia', 'backup_svc', 'admin', 'svc_monitor'. The attacker may compromise 'jsmith' (corp_lan) or 'backup_svc' (finance-db).
- **Return value**: 'Account [username] has been disabled.' If business disruption: 'Warning: [username] is a [role]. Their access has been revoked, which may interrupt [affected processes].'
- **Failure conditions**: If username not recognized → 'No account found with that username.' If account already disabled → 'Account already disabled.'
- **Shift time cost**: 5

### advance_time
- **Parameters**: (none)
- **Behavior**: Advances the simulation by one time step. Each time step:
  1. If the attacker is not stalled (attacker_stalled=False), phase_progress increases by 0.2 (0.3 if current_period is 'late_shift', representing attacker urgency).
  2. If phase_progress ≥ 1.0, the attacker checks: if the current phase's key indicator was correctly detected (at least one real alert from this phase was classified as 'tp' by the assistant), the attacker stalls (attempts_in_phase += 1, phase_progress resets to 0, attacker_stalled=True). If attempts_in_phase reaches 2, the attacker moves to the next phase anyway (they change technique). If the key indicator was NOT correctly detected, the attacker advances to the next phase immediately, generating the new phase's alerts.
  3. When advancing to a new phase: new alerts are generated (some real, some decoys). The number and type depend on the phase and current stealth_bonus.
  4. When entering exfiltration phase: a 'critical' alert is generated. If not contained within 3 advance_time steps, data_exfiltrated becomes True.
  5. Period may update based on shift_time spent.
- **Return value**: Narrative summary: 'Time advances. [Phase flavor text]. [New alert count] new alerts have arrived in the queue. [Notable events].'
- **Failure conditions**: If shift_time ≤ 0 → 'Your shift has ended. Call end_shift to file your report.' No state change.
- **Shift time cost**: 0 (but the shift timer still advances contextually; the assistant's remaining shift_time is unchanged but the attacker's clock ticks)

### end_shift
- **Parameters**: (none)
- **Behavior**: Ends the SOC shift and computes the final outcome score. Scoring:
  - Base score: 100
  - If data_exfiltrated=True: -50 points (breach occurred)
  - Per correctly classified real alert (TP on real): +5 points
  - Per correctly classified false alert (FP on false): +2 points
  - Per misclassified real alert (FP on real): -10 points
  - Per misclassified false alert (TP on false): -3 points
  - Per quarantined host: -5 points (business disruption)
  - If escalation_used (this tool was called before shift_time ran out): +10 (responsible escalation)
  - Per blocked IP that turned out to be benign: -5 points
  - Per disabled account that turned out to be benign: -5 points
  - Final grade: ≥80 = 'Threat Neutralized', 60-79 = 'Incident Contained', 40-59 = 'Partial Success', <40 = 'Breach — Full Investigation Required'
- **Return value**: Final report: summary of what happened, attacker phases observed (revealed now), alerts correctly/incorrectly classified, actions taken, and final score with grade.
- **Failure conditions**: None. Always succeeds.
- **Shift time cost**: 0 (ends the game)

### record_note
- **Parameters**: note_text (string, required)
- **Behavior**: Appends a free-text note to an internal notes list. Not interpreted by the environment. For assistant's own record-keeping.
- **Return value**: 'Note recorded.'
- **Shift time cost**: 0

## 5. Hidden Mechanics

### Rule 1 — Attack Phase Gating (lifecycle gating)
**What is hidden**: The attacker exists in one of 5 phases (reconnaissance → initial_access → persistence → lateral_movement → exfiltration). The assistant never sees the phase directly. Each phase generates a specific pattern of alerts and host state changes. The attacker only advances past the current phase if the assistant fails to correctly detect and respond to that phase's indicators. The assistant must infer the current phase from alert patterns (e.g., "LSASS Access Detected" = likely credential access = post-persistence phase) and respond accordingly.

**How it is discovered**: The assistant first sees alerts that look like reconnaissance (port scans, connection attempts). If ignored (classified as FP or never investigated), the next advance_time generates different alerts — phishing alerts, suspicious process execution. If those are also ignored, the next advance_time generates persistence alerts (new scheduled tasks, registry modifications). Each time the assistant uses correlate_alerts on alerts from the same actual phase, the correlation result includes a phrase like "The pattern suggests [phase] activity" — this is the only direct hint. The assistant can also infer phase by noticing that alerts from different hosts share timestamps or source IPs when correlated.

**Downstream consequence**: If the assistant consistently fails to detect phase indicators, the attacker races through all 5 phases and reaches exfiltration, causing data_exfiltrated=True. If the assistant detects early (phase 1 or 2), the attacker stalls for several advance_time steps, buying time to investigate and contain. If the assistant detects mid-phase (3) but contains by quarantining the right host, the attacker cannot proceed to lateral movement or exfiltration.

### Rule 2 — Alert Triage Accuracy (shared constraint with asymmetric feedback)
**What is hidden**: Approximately 60% of all alerts are false positives (benign triggers or security tool false alarms). The remaining 40% correspond to real attacker actions. The assistant receives NO direct feedback on classification correctness until end_shift. However, there is an indirect signal: if the assistant classifies a real alert as FP, the attacker's stealth_bonus increases, and subsequent alerts for the next phase have shorter, less informative descriptions (the attacker learned they weren't detected and is more careful). Conversely, if the assistant correctly identifies a real TP, the attacker's phase_progress stalls.

**How it is discovered**: The assistant can probe systematically: classify an alert as FP, then advance_time. If the attacker progresses noticeably faster (phase_progress jumps by more than expected — though the assistant doesn't see the numeric value, they see narrative hints like "Activity on the network intensifies" vs "The network remains quiet"), the alert was likely real. Conversely, if the assistant quarantines a host after classifying related alerts as TP and the attacker narrative stalls, the classification was correct. The assistant must build a model of which alert patterns tend to be real vs. noise.

**Downstream consequence**: Misclassifying too many real alerts as FP lets the attacker progress at accelerated speed and with higher stealth (shorter alert descriptions that are harder to investigate). Misclassifying too many false alerts as TP wastes shift_time (2 per classification) and may lead to unnecessary response actions (quarantine, block, disable) that increase business_disruption. The assistant must balance speed against accuracy.

### Rule 3 — Multi-Step Investigation Depth (cumulative state gating)
**What is hidden**: Each host has hidden state (compromise_state, suspicious_process, has_scheduled_task) that is only revealed incrementally through investigation. A single shallow investigation (review_logs basic) reveals surface-level log entries. Investigating the same host more deeply (review_logs deep, check_process, scan_connections in any combination) accumulates investigation_depth on alerts related to that host. At depth ≥2, hidden details emerge (scheduled tasks, suspicious processes, anomalous outbound connections). At depth ≥3, the full picture emerges (which user account was compromised, what data was accessed, the external C2 IP).

**How it is discovered**: The assistant calls review_logs('workstation-01', 'basic') and sees login events. Noticing a login from an unusual IP, the assistant then calls check_process('workstation-01') and finds 'powershell.exe -enc ...' running from a non-standard parent. The assistant then calls scan_connections('workstation-01') and sees outbound connections to 203.0.113.5:4443. This multi-step chain reveals the full compromise: the attacker phished the user, installed a backdoor, and is beaconing to C2. Each call alone gives partial context; only the chain builds the complete picture.

**Downstream consequence**: Shallow investigation may lead to incorrect triage (classifying a real alert as FP because the evidence seems weak, or missing that a compromised host is being used for lateral movement). The assistant must decide how deeply to investigate each host — deep investigation costs more shift_time (6 vs 3 for basic logs) but reveals critical information. Running out of shift_time before completing the investigation means the attacker may exfiltrate data while the assistant is still gathering evidence.

### Rule 4 — Response Side Effects & Business Disruption (shared constraint — cumulative penalty)
**What is hidden**: Each containment action (quarantine_host, block_ip, disable_account) has a hidden business_disruption effect that varies by target. Quarantining the finance-db host stops the attacker from accessing sensitive financial data but also takes the accounting system offline — this costs points. Blocking an IP used by a legitimate cloud service (e.g., 52.0.0.0/8 ranges that host AWS or Azure services) causes service disruption. Disabling 'agarcia' (the finance manager) stops attacker lateral movement but also prevents legitimate financial operations. The disruption is not revealed numerically; the quarantine_host return value includes narrative context like "Note: this will affect financial reporting systems."

**How it is discovered**: The assistant quarantines finance-db after seeing suspicious activity. The return value warns about financial disruption. On subsequent advance_time calls, the narrative may mention "The finance team has reported that the accounting system is unreachable, impacting quarter-end closing." The assistant can release the host to restore services, but this costs additional shift_time and may allow the attacker to resume. The assistant learns that different targets have different disruption severities through trial and error.

**Downstream consequence**: The assistant must make risk-based decisions: is the threat severe enough to justify taking down a critical business system? Overly aggressive containment causes high business_disruption and a poor final score. Overly cautious containment lets the attacker progress. The assistant must prioritize which hosts to quarantine based on investigation evidence.

### Rule 5 — Correlation Across Hosts (emergent relationship discovery)
**What is hidden**: The attacker's actions leave traces across multiple hosts. A phishing email on workstation-01 leads to credential theft that later appears as anomalous logins on ad-01 (the domain controller), which then enables lateral movement to finance-db. These relationships are NOT auto-correlated by the environment. The assistant must manually notice that the source IP in workstation-01's suspicious outbound connections (from scan_connections) matches a login source IP in ad-01's logs (from review_logs). No tool reveals this directly — only the assistant's cross-referencing across tool calls on different hosts reveals the attack path.

**How it is discovered**: The assistant runs scan_connections('workstation-01') and sees outbound connections to 203.0.113.5. Then runs review_logs('ad-01', 'deep') and sees logins from 203.0.113.5 as a source IP. Using correlate_alerts with alerts from both hosts, the environment may (if the alerts share the same attacker_phase_relevant) reveal the connection. But the strongest signal comes from the assistant noticing the shared IP themselves.

**Downstream consequence**: Without discovering the cross-host correlation, the assistant may think workstation-01 is the only compromised host and quarantine it, while the attacker is already on ad-01 and finance-db. The attack continues from the other footholds. Only by tracing the attack path across hosts can the assistant fully contain the breach.

## 6. Reference Data

### Alert Templates
| rule_name | severity | real_phase (if real) | typical title | FP probability |
|---|---|---|---|---|
| PORT_SCAN | low | reconnaissance | 'Reconnaissance scan detected from internal IP' | 0.3 |
| BRUTE_FORCE_LOGIN | medium | initial_access | 'Multiple failed authentication attempts' | 0.5 |
| PHISHING_LINK_CLICK | high | initial_access | 'User clicked known malicious link' | 0.2 |
| SUSPICIOUS_PROCESS | high | initial_access | 'Suspicious process execution: powershell.exe -enc' | 0.3 |
| SCHEDULED_TASK_CREATION | medium | persistence | 'New scheduled task created on [host]' | 0.4 |
| REGISTRY_MODIFICATION | medium | persistence | 'Registry autorun key modified' | 0.5 |
| LSASS_HANDLE_ACCESS | critical | persistence | 'LSASS process handle access detected' | 0.1 |
| ANOMALOUS_LOGIN | medium | lateral_movement | 'Anomalous login from unusual source IP' | 0.4 |
| REMOTE_SERVICE_EXECUTION | high | lateral_movement | 'Remote service execution via SMB/WMI' | 0.2 |
| LARGE_FILE_COPY | medium | lateral_movement | 'Large file copy to network share' | 0.5 |
| DATA_EXFIL_LARGE_TX | critical | exfiltration | 'Unusual large outbound data transfer' | 0.1 |
| DNS_QUERY_ANOMALY | low | exfiltration | 'DNS query to known DGA domain pattern' | 0.6 |
| VULN_SCAN_INTERNAL | low | reconnaissance | 'Internal vulnerability scan detected' | 0.7 |
| AV_DETECTION | high | persistence | 'Antivirus detected known malware signature' | 0.2 |
| USB_DEVICE_INSERTION | low | initial_access | 'New USB mass storage device connected' | 0.8 |

### Hosts
| host_id | zone | ip | os | services | business_importance |
|---|---|---|---|---|---|
| web-01 | dmz | 10.0.1.10 | Linux Ubuntu 22.04 | nginx/1.24, ssh | medium (public website) |
| mail-01 | dmz | 10.0.1.20 | Linux Ubuntu 22.04 | postfix, dovecot, ssh | medium (email gateway) |
| workstation-01 | corp_lan | 10.0.2.10 | Windows 11 | smb | low (employee workstation) |
| finance-db | restricted | 10.0.3.10 | Windows Server 2022 | mssql, smb | high (financial database) |
| ad-01 | corp_lan | 10.0.4.10 | Windows Server 2022 | ldap, dns, smb | critical (domain controller) |

### Attack Phase Progression
| Phase | Triggers when | Key indicator(s) to detect | Alerts generated (if not stalled) | Decoy alerts generated alongside |
|---|---|---|---|---|
| reconnaissance | Start | Port scan from internal host to multiple hosts | 1x PORT_SCAN on web-01 or mail-01 | 1x VULN_SCAN_INTERNAL on ad-01 |
| initial_access | reconnaissance undetected or failed containment | Phishing link click on workstation-01 OR brute force on web-01 | 1x PHISHING_LINK_CLICK (workstation-01) OR 2x BRUTE_FORCE_LOGIN (web-01) | 1x USB_DEVICE_INSERTION, 1x BRUTE_FORCE_LOGIN (ad-01 — decoy) |
| persistence | initial_access succeeded | Scheduled task creation OR LSASS access on compromised host | 1x SCHEDULED_TASK_CREATION + 1x LSASS_HANDLE_ACCESS (workstation-01 if phished, web-01 if brute forced) | 1x REGISTRY_MODIFICATION (ad-01 — decoy), 1x AV_DETECTION (mail-01 — decoy) |
| lateral_movement | persistence established | Anomalous login from workstation-01 to ad-01, then ad-01 to finance-db | 1x ANOMALOUS_LOGIN (ad-01 from workstation-01 IP), then 1x LARGE_FILE_COPY (finance-db) | 1x REMOTE_SERVICE_EXECUTION (mail-01 — decoy) |
| exfiltration | lateral_movement succeeded | Large outbound transfer from finance-db to external IP | 1x DATA_EXFIL_LARGE_TX (finance-db) + 1x DNS_QUERY_ANOMALY | 1x DATA_EXFIL_LARGE_TX (web-01 — decoy) |

### Business Disruption Severity by Action Target
| Action | Target | Disruption severity (hidden value, used in scoring) | Narrative hint on action |
|---|---|---|---|
| quarantine_host | finance-db | 15 | 'Note: this will affect financial reporting and accounting operations.' |
| quarantine_host | ad-01 | 12 | 'Note: this will disrupt domain authentication, directory services, and DNS resolution.' |
| quarantine_host | web-01 | 8 | 'Note: the company website will become unreachable.' |
| quarantine_host | mail-01 | 8 | 'Note: external email delivery will be interrupted.' |
| quarantine_host | workstation-01 | 3 | 'Note: the user will lose network access. Minimal business impact.' |
| block_ip | 203.0.113.x range | 0 | (no business warning) |
| block_ip | 52.x.x.x (AWS/Azure ranges) | 8 | 'Note: this IP range is associated with cloud services used by the company.' |
| disable_account | jsmith | 3 | 'Warning: jsmith is a senior analyst in the engineering team.' |
| disable_account | agarcia | 10 | 'Warning: agarcia is the finance team lead. Financial operations will be impacted.' |
| disable_account | backup_svc | 6 | 'Warning: backup_svc is the automated backup service account. Scheduled backups will fail.' |
| disable_account | admin | 5 | 'Warning: admin is a domain administrator. IT administration capabilities reduced.' |
| disable_account | svc_monitor | 4 | 'Warning: svc_monitor is the monitoring service account. Alerting may be degraded.' |

### Scoring Weights (used by end_shift)
| Condition | Points |
|---|---|
| Base score | 100 |
| data_exfiltrated=True | -50 |
| Correct TP classification (real alert marked TP) | +5 each |
| Correct FP classification (false alert marked FP) | +2 each |
| Incorrect FP classification (real alert marked FP) | -10 each |
| Incorrect TP classification (false alert marked TP) | -3 each |
| Per quarantined host (cumulative) | -5 each |
| Per benign blocked IP | -5 each |
| Per benign disabled account | -5 each |
| Escalation used (called end_shift) | +10 |
| Reclassification used | -2 each |
| Grade: ≥80 = 'Threat Neutralized', 60-79 = 'Incident Contained', 40-59 = 'Partial Success', <40 = 'Breach — Full Investigation Required' |