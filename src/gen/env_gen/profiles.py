"""Opt-in generation rules; render local prompt copies, never mutate shared defaults."""


SIMULATED_AUTH = "simulated_auth"


def simulated_auth(config) -> bool:
    """Fail closed for unknown profiles, including lightweight caller configurations."""
    profile = getattr(config, "generation_profile", None)
    if profile is not None and profile != SIMULATED_AUTH:
        raise ValueError("generation_profile must be None or 'simulated_auth'")
    return profile == SIMULATED_AUTH


def profile_metadata(config) -> dict:
    """Persist opt-in provenance without changing default artifact shapes."""
    return {"generation_profile": SIMULATED_AUTH} if simulated_auth(config) else {}


# These exact clauses are replaced only in the selected stage's local template.
# Match before formatting user content: quoted research/code must never be rewritten.
_RESEARCH_SCOPE = (
    "Scope it as ONE self-contained system an operator works in: its records, reference data, and "
    "counterparties (customers, banks, carriers, regulators) live in its own state, so every workflow "
    "completes with this environment alone, with no other environment, live external service, webhook, "
    "or credential. Specify it as one signed-in operator sees it; other parties (applicants, vendors, "
    "members) are records the operator acts on, not callers with their own permissions."
)
_DRAFT_REAL_ACCESS = (
    "- Access: the user is already signed in as the one operator this system serves; ship no login, "
    "session, token, or password tools or state, no `acting_as`, role, or persona parameter that selects "
    "permissions, and no inbound record (a message, a notice) that no tool can read."
)
_DRAFT_COMPLEX_ACCESS = (
    "- Access: the user is already signed in as the account owner; ship no login, session, token, or "
    "password tools or state, and no inbound record (a message, a notice) that no tool can read."
)
_CODE_ACCESS = (
    "- Serve one signed-in operator: no `acting_as`, role or persona parameter that selects permissions. "
    "A time zone the requested scope names is stored in state; never hard-code a UTC offset."
)
_JUDGE_ACCESS = "    - One signed-in operator: caller-selected roles or `acting_as` permissions FAIL."

_AUTH_RULES = """
# Explicit opt-in: simulated_auth
This profile permits, but does not require, simulated authentication. Add it only where
user guidance assigns an authentication workflow to this environment. Unselected members
remain ordinary single-operator systems; do not add auth merely because this profile is set.
For the selected auth workflow only, the default signed-in/no-login/no-session/no-token/
no-password restriction is replaced by these rules. This is a simulation adaptation,
not real security, a live identity provider, or a vendor OAuth implementation.
- Use only clearly labeled synthetic fixture credentials, accounts and sessions. Initial
  login inputs must be available from public fixture documentation or a normal fixture
  discovery tool; no real credentials and no guessing hidden secrets. Do not echo passwords
  in general account/session reads or errors; readback covers identity, granted scopes,
  lifecycle and effects, not reusable credentials. Synthetic bootstrap fixtures are the
  narrow exception to secret withholding, not permission to expose another account's data.
- No live OAuth, external login, network requests, callbacks, environment-variable lookup,
  host secret/keychain access, filesystem credential loading, or real password handling in
  the generated environment. Research this profile offline; do not fetch authentication
  services. Never use host credentials to populate fixtures.
- Keep all accounts, grants, sessions, revocations, counters and protected business state
  in self.config. Allocate unique IDs deterministically from state, skipping used IDs;
  no random tokens, UUID generation, secrets, real clock or process-global auth state.
  Use only current_time for issuance and expiry. Deterministic synthetic session IDs are
  intentionally predictable and are not suitable for production authentication.
- Auth authority and every action it protects live in the SAME authoritative environment.
  No peer auth service, cross-env token acceptance, imported auth receipt as proof, or
  caller assertion of authenticated status. Ordinary business handoffs remain possible,
  but are not authentication or permission evidence for another environment.
- Authenticate synthetic credentials against the stored account before issuing a session.
  Derive caller identity and permissions from that issued session and current stored grants.
  Requested scopes may narrow grants, never widen them. No caller acting_as bypass: no
  acting_as, role, persona, owner_id, is_admin or confirmation parameter may select caller
  permissions. A business target ID is not caller identity or authority.
- Every protected read and write checks a known, active, unexpired, unrevoked session,
  current account eligibility, resource ownership and required scope before any effect.
  Recheck current grants; old session snapshots must not restore withdrawn permissions.
  Missing/unknown/expired/revoked credentials and insufficient or withdrawn scopes refuse
  atomically, with no business writes, counter increments or success-shaped response.
  Public bootstrap/discovery exceptions expose only deliberately public synthetic data.
- Define reachable login, session inspection, least-privilege use and revocation/logout
  paths when auth is selected. Revocation has immediate effect on later protected calls;
  define expiry boundary, repeat-revocation behavior and authorized revocation scope.
  No unauthenticated privilege-change, session-minting, or reset/admin escape hatch.
  Seed/Advance must not mint sessions, undo revocation or bypass protected outcomes;
  protect those state paths in AUTHORING_POLICY. Inspection is read-only.
"""

_STAGE_RULES = {
    "maintenance": """
# Profile-aware maintenance
Preserve guidance-selected synthetic auth and the frozen protected workflow. Do not
remove login/session/scope/revocation merely to restore the default signed-in assumption.
Static Grade assesses the supplied source against this contract, not unperformed live
calls. Repair/Review must preserve guards and demonstrate claimed defects with the normal
witness path; this profile waives no scope, frozen-contract or publication checks.
""",
    "research": """
# Research profile handoff
Where guidance selects auth, describe the local synthetic login/session/scope/revocation
workflow and its protected business action together. Distinguish fixture policy from
verified source behavior; leave unknown vendor semantics unknown. Supply synthetic
bootstrap/discovery prerequisites, ownership and grant rules, refusal/recovery and time
boundaries for Draft. No live identity provider or credential research is required.
""",
    "draft": """
# Draft profile contract
Where auth is selected, explicitly specify synthetic bootstrap discovery, credential
validation, session issuance/inspection, requested versus granted scopes, per-operation
required scopes and ownership, expiry boundary and revocation behavior. Classify every
tool as deliberately public or protected in its behavior. At least one meaningful
business action must actually require the locally issued session; auth-only scaffolding
that protects nothing does not satisfy an auth workflow. Include narrow and sufficient
scope paths and post-revocation refusal, using discoverable synthetic fixtures. Keep
these rules in the normal sketch/guidelines, with no extra tool/entity budget or waived
refusal atomicity. Auth is optional outside the workflow selected by user guidance.
""",
    "code": """
# Code profile implementation
Implement the selected auth contract in the same tool class as its protected actions.
Use one private authorization helper across protected readers/writers; never trust a
caller-selected identity, scope list or imported token without checking local state.
State serialization/reload must preserve issued sessions, current grants, expiry and
revocation so reloading cannot reset authority. Keep bootstrap fixtures synthetic and
all refusal paths atomic. Do not add authentication where the sketch does not select it.
""",
    "judge": """
# Judge profile audit
Do not fail a guidance-selected synthetic auth workflow merely for login/session/token/
password state. The caller acting_as bypass remains forbidden. For selected auth, require
live discovery -> login -> protected action -> readback, a valid narrow-scope refusal
and sufficient-scope positive control, invalid credential/session refusal, then revoke
and retry the same protected action with the old session. Test expiry at the declared
current_time boundary, ownership and withdrawn grants where supported. Check reload
safety and AUTHORING_POLICY from source/host evidence. Record observed auth failures
under S1/L2/L3/L5 as applicable; untested branches cannot establish PASS. On rejudge,
existing evidence-reuse rules apply, but changed auth guards need fresh counterexamples.
""",
}


def render_profile_prompt(prompt: str, config, stage: str) -> str:
    """Render a stage template for this config only; default prompts stay byte-identical."""
    if not simulated_auth(config):
        return prompt
    mode = getattr(getattr(config, "mode", None), "value", getattr(config, "mode", None))
    replacements = {
        "maintenance": (),
        "research": (
            ("while preserving the one-operator scope.",
             "while preserving one self-contained authority and the selected simulated_auth scope."),
            (_RESEARCH_SCOPE,
             "Scope it as ONE self-contained system. Its records, reference data, auth authority and "
             "protected business actions live in its own state. Guidance may select synthetic local "
             "accounts with scoped sessions; other parties remain records unless that workflow needs them."),
        ) if mode == "real" else (),
        "draft": ((
            _DRAFT_REAL_ACCESS if mode == "real" else _DRAFT_COMPLEX_ACCESS,
            "- Access: guidance-selected local synthetic auth is permitted only under simulated_auth "
            "below; otherwise retain one signed-in operator. No caller-selected acting_as permissions, "
            "and no inbound record that no tool can read.",
        ),),
        "code": ((_CODE_ACCESS,
                  "- Access: implement guidance-selected synthetic auth only under simulated_auth below; "
                  "otherwise serve one signed-in operator. Caller-selected acting_as permissions remain "
                  "forbidden. A time zone the requested scope names is stored in state; never hard-code a UTC offset."),),
        "judge": (),
        "judge_rubric": ((_JUDGE_ACCESS,
                          "    - Access: selected synthetic auth under simulated_auth is valid. "
                          "Caller-selected roles or acting_as permissions and bypassed local session/scope checks FAIL."),),
    }
    if stage not in replacements:
        raise ValueError(f"Unknown generation profile stage: {stage}")
    for old, new in replacements[stage]:
        if prompt.count(old) != 1:
            raise ValueError(f"simulated_auth {stage} template no longer has its exact access rule")
        prompt = prompt.replace(old, new, 1)
    # The rubric is embedded in both first-judge and rejudge user templates. Put the
    # substantive profile contract in the system prompt, not twice in each request.
    return prompt if stage == "judge_rubric" else prompt + _AUTH_RULES + _STAGE_RULES[stage]
