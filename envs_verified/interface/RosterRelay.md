# RosterRelay

## Workflow

Kestrel Ridge Outdoor School's program director needs the Autumn Discovery Session duty roster for Main Campus, 12–23 October 2026, published before the session opens at 07:00 local on Monday 12 October. RosterGrid holds draft AD-2026-v3. StaffAtlas shows two staff members whose display name is 'Jordan Reyes': JR-104 is a field instructor and JR-207 is a health aide. A late StaffAtlas correction effective 14 October 2026 places JR-207 on LEAVE, so the health-aide shifts from 14 October onward cannot use that record. CrewMail has no assignment notices for this case, and ApprovalGate has no decision. The four systems stay separate; operators mirror exact published references rather than sharing rows.

1. In StaffAtlas, the people operations coordinator reads the effective-dated staff records behind the draft roster. The operator resolves the namesake by exact staff reference, confirms JR-104 is not eligible for HEALTH shifts, and confirms the late correction that JR-207 is on LEAVE from 14 October. The program scheduler uses that read in RosterGrid to remove the wrong namesake from the health-aide lines and to mark the 16 October NIGHT health-aide assignment VACANT. StaffAtlas also supplies the current contact channel and consent for each cited staff reference to CrewMail.

2. In RosterGrid, the program scheduler publishes numbered roster version AD-2026-v4. Each line carries the exact staff reference, role code, shift code, site and effective date, and the version flags the 16 October NIGHT HEALTH assignment as VACANT with a proposed replacement, Sam Okafor, and an OVERTIME exception. The communications coordinator in CrewMail reads AD-2026-v4, sends the assignment notice to Sam Okafor and the late-change notice to JR-207, and records delivery receipts plus Sam Okafor's acceptance with an overtime acknowledgement.

3. In RosterGrid, the scheduler mirrors the CrewMail response and submits the candidate roster version AD-2026-v5, with the OVERTIME exception and the StaffAtlas references, to ApprovalGate. The program director in ApprovalGate independently checks the cited staff references and effective-dated status in StaffAtlas, then records an approval naming AD-2026-v5 and the OVERTIME reason. RosterGrid publishes AD-2026-v5 as the final roster, and CrewMail sends the final assignment notice to Sam Okafor and closes the late-change notice to JR-207.

4. The operator sees completion in RosterGrid: the final roster read shows AD-2026-v5, the 16 October NIGHT HEALTH line filled by Sam Okafor's staff reference, no unresolved namesake, and the ApprovalGate approval standing for that exact version. CrewMail's notice log shows the final notice and delivery receipts, while StaffAtlas remains the owner of the staff reference, leave status and effective date.

## Member cooperation

- **StaffAtlas → RosterGrid**. When the draft roster carries a display name, RosterGrid obtains the exact staff reference, role eligibility and effective-dated status from StaffAtlas. This resolves the two 'Jordan Reyes' records and shows the late LEAVE correction effective 14 October 2026; RosterGrid must key every line to the staff reference, not the name.
- **StaffAtlas → CrewMail**. Before sending an assignment notice, CrewMail obtains the current contact channel and consent for the cited staff reference from StaffAtlas. A notice is not sent to a namesake or to a stale channel.
- **RosterGrid → CrewMail**. CrewMail reads one exact published roster version and its assignment lines. Every notice must cite that roster version and the staff reference so a late change or withdrawal can be matched to the same case.
- **CrewMail → RosterGrid**. CrewMail returns dated delivery receipts and the staff member's acceptance or decline to RosterGrid. RosterGrid uses that response as the basis for the replacement offer and does not treat an undelivered notice as acceptance.
- **RosterGrid → ApprovalGate**. RosterGrid submits the roster version that carries the OVERTIME exception and the exact staff references. ApprovalGate does not edit the roster; it records a decision on the submitted version.
- **StaffAtlas → ApprovalGate**. ApprovalGate independently reads the effective-dated staff status for the cited staff references before approving an exception. The late correction and the namesake resolution remain StaffAtlas facts, not ApprovalGate edits.
- **ApprovalGate → RosterGrid**. RosterGrid mirrors the approval or refusal standing naming the exact roster version. Only an approval for the current version lets RosterGrid publish that version as final.

Shared meanings: role codes LEAD/FIELD/HEALTH/KITCHEN/MAINT; shift codes AM/PM/NIGHT with AM 07:00–15:00, PM 15:00–23:00 and NIGHT 23:00–07:00 local; staff status ACTIVE/LEAVE/INACTIVE; approval reasons OVERTIME/CERT_EXPIRY/NAMESAKE_CORRECTION. Dates are local America/Los_Angeles dates; USD is the money unit for any overtime cost. Each member can choose its own tool names, argument names and response layout.

## Observable outcomes

- **Completed workflow.** RosterGrid's published roster read shows AD-2026-v5 with the 16 October NIGHT HEALTH line filled by Sam Okafor's staff reference and the ApprovalGate approval standing for that exact version. CrewMail's notice log shows the final assignment notice and delivery receipts that were absent at opening, and StaffAtlas still shows the namesake resolution and late LEAVE correction.
- **Alternate path.** If Sam Okafor declines the replacement or ApprovalGate refuses the OVERTIME exception, RosterGrid publishes a vacancy version with the 16 October NIGHT HEALTH line still VACANT, and CrewMail sends the escalation notice instead of a final assignment confirmation. The operator then sees an open shift and no approved final roster for that line.
