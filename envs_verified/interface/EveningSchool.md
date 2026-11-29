# EveningSchool

## Workflow

Northbridge Evening School is an adult evening school in New Haven, Connecticut. At 18:00 local (22:00Z) on Monday 20 July 2026, tutor Daniel Ortiz is opening the grading queue for DATA-110-EN Practical Data Analysis, section 01. The learner is Maya Chen, learner reference NS-2026-00417. Assignment A3 Cleaning a Public Dataset was published as A3-v1 with a due date of 2026-07-24 23:59 local. The course administrator approved extension EXT-2026-0311 for Maya to 2026-07-27 23:59 local. Maya has already handed in submission S-2026-0719-v2 at 17:42 local, with attachment maya_chen_a3_v2.xlsx; an earlier v1 exists. No official result is recorded yet. Shared codes across the members are assignment status DRAFT, PUBLISHED, CLOSED; extension status REQUESTED, APPROVED, DECLINED, WITHDRAWN; submission status RECEIVED, LATE, WITHDRAWN; result code PASS, FAIL, INCOMPLETE; and notice type RESULT, CORRECTION.

1. RosterDesk: The registrar confirms that Maya Chen is active in DATA-110-EN section 01 and that Daniel Ortiz is the assigned tutor. RosterDesk owns the learner identity and enrollment fact. The signed-in learner can hand work in only against her own roster reference; GradingDesk reads the same roster version to confirm the tutor and learner before assessment.

2. AssignmentBoard: Daniel publishes A3-v1 with the assignment file, rubric and submission window. AssignmentBoard owns the assignment version and due date. HandInBox binds Maya's submission to A3-v1; GradingDesk reads the same published version and rubric, so an older or draft assignment version cannot be used as the marking basis.

3. ExtensionDesk: The course administrator records EXT-2026-0311 as APPROVED, with the new due instant 2026-07-27 23:59 local. ExtensionDesk owns the extension decision. HandInBox reads the current decision to label the submission as within window or LATE; GradingDesk reads the same decision to judge lateness and replacement eligibility. Neither HandInBox nor GradingDesk may approve or extend an extension.

4. HandInBox: Maya signs in and submits S-2026-0719-v2 with its attachment. HandInBox records the exact submission version, receipt instant, attachment name and checksum, and keeps v1 and v2 separately inspectable. GradingDesk now reads the current submission version and attachment for the same learner, assignment and extension standing.

5. GradingDesk: Daniel checks the roster, A3-v1, EXT-2026-0311 and S-2026-0719-v2, then records the assessment decision PASS with rubric marks and feedback. GradingDesk owns the assessment decision. It does not edit the roster, assignment, extension or submission; it cites the exact versions it read.

6. ResultBook: The course office records the official progress entry from the recorded GradingDesk decision and publishes the learner-visible result. ResultBook owns the gradebook entry and its supersession chain. It does not create marks. The course office can now see a current PASS entry for Maya in DATA-110-EN.

7. NoticeDesk: The course office sends a RESULT notice to Maya's consented contact channel, citing the exact ResultBook entry version. NoticeDesk owns the notice and delivery evidence; it does not change the result. Maya reads her own result and notice, and the course office sees the delivery receipt. The tutor can also see that the recorded result now stands.

## Member cooperation

- **RosterDesk → HandInBox and GradingDesk**. RosterDesk owns learner identity, active enrollment, section and tutor assignment. HandInBox accepts a submission only for the signed-in learner's roster reference; GradingDesk uses the same roster version to confirm that Daniel Ortiz may assess Maya Chen in DATA-110-EN.
- **AssignmentBoard → HandInBox and GradingDesk**. AssignmentBoard owns the published A3-v1 file, rubric and due date. HandInBox binds each submission to that exact assignment version; GradingDesk grades against the same version and never treats a draft or older version as current.
- **ExtensionDesk → HandInBox and GradingDesk**. ExtensionDesk owns the approved extension and its new due instant. HandInBox uses the current extension status to set RECEIVED or LATE; GradingDesk uses the same status to decide whether the work is within the approved window and whether replacement work is still eligible. Only the course administrator may approve, decline or withdraw an extension.
- **HandInBox → GradingDesk**. HandInBox owns the submission version, receipt instant and attachment checksum. GradingDesk reads the exact current version and attachment; it cannot grade v1 as if it were v2, and it must wait for a replacement version to be recorded before assessing replacement work.
- **GradingDesk → ResultBook**. GradingDesk owns the tutor's assessment decision, rubric marks and feedback. ResultBook records an official gradebook entry only from a recorded decision and cites the decision and submission versions it rests on.
- **ResultBook → NoticeDesk**. ResultBook owns the official result and any supersession. NoticeDesk sends a RESULT or CORRECTION notice that cites the exact ResultBook entry version. A delivery receipt proves the notice was sent, not that the result changed.
- **ResultBook and NoticeDesk → learner-facing reads**. The signed-in learner sees only her own current result and notices. Staff can inspect the full supersession chain, attachment history and notice delivery evidence. All deadline comparisons use America/New_York local calendar time; stored instants remain timezone-aware.

## Observable outcomes

- **Completed workflow.** After GradingDesk records PASS for S-2026-0719-v2, ResultBook has a current PASS entry for Maya Chen and NoticeDesk has a RESULT notice with a delivery receipt. At the start, GradingDesk had no recorded decision and ResultBook had no current entry; now the course office and learner can observe the recorded result and the notice.
- **Replacement work reopens the decision.** If Maya submits replacement work S-2026-0719-v3 by the approved extension, HandInBox records it as a new current submission while keeping v2 inspectable. GradingDesk reopens the assessment, checks the v3 attachment, and records a revised decision; ResultBook supersedes the earlier PASS entry rather than erasing it; NoticeDesk issues a CORRECTION notice. The earlier submission, gradebook entry and notice remain independently inspectable.
