# AdviceLine

## Workflow

A repeat caller reaches the Millbrook advice line during the afternoon shift. The handling adviser has the caller on the line but no reliable view of the caller's history, current preferences or open referrals. The adviser must decide what advice to give and whether to arrange an appointment or a callback before the shift ends.

1. In **CallDesk**, the handling adviser opens a call record, records the caller's consent to store case information, and captures the caller's stated name and contact number. CallDesk does not decide whether the caller is already known; it passes the stated identifiers to **CaseLink** for resolution.
2. In **CaseLink**, the case coordinator resolves the caller to an existing person and household, or creates a new person record when no safe match exists. The coordinator checks household links and the status of any open referral, including whether it is active, withdrawn or unresolved. The handling adviser receives the stable person, household and referral references; those references, not the caller's name alone, identify the same case later. The references are the shared business keys, while each member may still keep its own internal identifiers.
3. In **CaseNotes**, the handling adviser searches dated notes for that person and household using a plain-language query such as housing repair escalation. Results keep their note dates, so the adviser can separate recent developments from older history.
4. In **PreferenceBook**, the handling adviser reads current preferences under explicit keys such as contact method, language, accessibility and callback window. If the caller changes a preference, the adviser records a new version under the same key; the earlier version becomes superseded and must not be used for a later booking or contact decision.
5. If the advice requires a formal appointment, the handling adviser asks the case coordinator to update or create the referral in **CaseLink** and set it to active. The adviser does not book against an unresolved or withdrawn referral.
6. In **AppointmentDesk**, the appointment desk scheduler looks up the referral reference in CaseLink, reads only current PreferenceBook versions, and books an available slot. The scheduler owns the booking, reschedule and cancellation decision and records the appointment against the referral. Appointment times are local Europe/London times and durations are recorded in minutes.
7. In **ContactHub**, contact desk staff verify the caller's contact channel using the caller's confirmation recorded by the handling adviser, send the booking confirmation, and, when requested, create a callback task. The handling adviser can see the message thread and the delivery or callback receipt for the assigned case. A requested callback uses the confirmed contact details on the case, not an unverified number from the call record.
8. At the end of the shift, in **ShiftLog**, the shift lead reads the existing summary, appends the referral, booking and callback status by reference, and corrects or clears stale entries. The next shift reads the summary and follows the same references into CaseLink, AppointmentDesk and ContactHub.

The work is complete when AppointmentDesk shows a confirmed booking against the active referral, ContactHub shows the confirmation or callback receipt using verified contact details, and ShiftLog shows the handover entry for the next shift.

## Member cooperation

- **CallDesk → CaseLink.** When a call begins, the handling adviser records consent and passes the caller's stated name and number to CaseLink. The case coordinator resolves them to a person and household, or creates a person only when no safe match exists. CallDesk uses the returned references; a name alone is not identity.
- **CaseLink → CaseNotes.** CaseLink supplies the person and household references. The adviser queries CaseNotes with those references and a semantic phrase; the dated notes carry the same references, so notes from another household are not merged into the case.
- **CaseLink → PreferenceBook.** CaseLink supplies the person reference that keys preferences. PreferenceBook returns the current version under each explicit key and keeps superseded versions out of current reads.
- **CaseLink → AppointmentDesk.** The case coordinator sets referral status. AppointmentDesk accepts only an active current referral; when CaseLink shows an unresolved or withdrawn referral, the scheduler cannot book and records no appointment. The scheduler owns any appointment cancellation.
- **PreferenceBook → AppointmentDesk.** At booking, the scheduler reads current versions for contact method, accessibility and callback window. Superseded values are ignored, so a changed callback window affects the new booking and never revives an old one.
- **AppointmentDesk → ContactHub.** After a booking, the scheduler requests a confirmation message for the referral and supplies the booking reference. ContactHub sends it only through a contact channel verified for that person.
- **CallDesk → ContactHub.** A callback request carries the caller's consent and stated number. ContactHub verifies the number against the caller's confirmed contact details before creating the callback task, and the handling adviser can see the resulting thread and receipt for the assigned case.
- **AppointmentDesk → ShiftLog.** At shift end, the shift lead reads the booking status and records the booking reference in the handover summary.
- **ContactHub → ShiftLog.** The shift lead also reads the delivery or callback receipt and records its reference or status; ShiftLog copies neither the booking nor the message record.

## Observable outcomes

- **Completed workflow.** After the shift lead's entry, AppointmentDesk shows a confirmed booking tied to the active referral and current preferences, ContactHub shows a confirmation or callback receipt on a verified channel, and ShiftLog shows a handover entry that the next shift can read. None of those states existed when the call began.
- **If the referral is withdrawn.** If the case coordinator withdraws the referral in CaseLink before booking, AppointmentDesk shows no active referral and records no appointment, ContactHub cancels or does not create the pending callback, and ShiftLog records the withdrawal for the next shift. A superseded callback-window preference cannot be used to recreate the old booking.
