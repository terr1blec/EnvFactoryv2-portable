CONSTRAINTS = [{'id': 'producer_leave_history', 'description': 'it reads as though she left the company back in 2025, and that entry should read as the leave it actually was'}]
SUBGOALS = [{'id': 'release_train_staffing', 'description': "The release train is a new team sitting under the live-ops group in the studio's engineering org, and the whole cohort's start date is 10 August."}, {'id': 'returning_engineer_identity', 'description': "his old file is still sitting in the ledger under a personal email address, and he's coming back to us now, so I don't want to end up with two records for the same person"}, {'id': 'producer_supervisor', 'description': 'she should sit under whoever leads that unit now; the manager recorded against her before her leave has moved elsewhere'}, {'id': 'onboarding_handoff_payload', 'description': 'for each of the four people, the employee identifier and the manager that resolves as of their own effective date'}]

def normalize_report_text(text: str) -> str:
    """Normalize presentation while preserving negation and line boundaries."""
    import re
    import unicodedata
    text = unicodedata.normalize('NFKC', text).translate(str.maketrans({'–': '-', '—': '-', '−': '-', '’': "'", '“': '"', '”': '"'}))
    text = re.sub('(\\*\\*|__|`)(.*?)\\1', '\\2', text, flags=re.DOTALL)
    text = re.sub('(?m)^[ \\t]*(?:#{1,6}\\s+|[-*+]\\s+|\\d+[.)]\\s+)', '', text)
    return '\n'.join((re.sub('[ \\t]+', ' ', line).strip() for line in text.splitlines())).casefold()
import re
import json

def _hr(state):
    if not isinstance(state, dict):
        return {}
    hr = state.get('HRRecords')
    return hr if isinstance(hr, dict) else {}

def _norm_text(x):
    if not isinstance(x, str):
        return ''
    try:
        y = normalize_report_text(x)
        if isinstance(y, str):
            x = y
    except Exception:
        pass
    return x

def _name_of(emps, eid):
    e = emps.get(str(eid))
    if not isinstance(e, dict):
        return None
    nm = ((e.get('first_name') or '').strip() + ' ' + (e.get('last_name') or '').strip()).strip().lower()
    return nm or None

def _live_ops_team_id(init_hr):
    for tid, t in (init_hr.get('teams') or {}).items():
        nm = (t.get('name') or '').lower()
        if 'live' in nm and ('operation' in nm or 'ops' in nm):
            return tid
    return '5002'

def _franchise_team_id(init_hr):
    for tid, t in (init_hr.get('teams') or {}).items():
        if 'franchise' in (t.get('name') or '').lower():
            return tid
    return '5001'

def _check_ids(container, default):
    if container is None:
        return list(default)
    ids = []
    try:
        items = list(container)
    except Exception:
        return list(default)
    for it in items:
        if isinstance(it, str):
            ids.append(it)
        elif isinstance(it, dict):
            cid = it.get('id')
            if isinstance(cid, str):
                ids.append(cid)
            else:
                name = it.get('name')
                if isinstance(name, str):
                    ids.append(name)
        else:
            s = getattr(it, 'id', None)
            if isinstance(s, str):
                ids.append(s)
    return ids or list(default)

def _ids_by_email(emps, email):
    e = (email or '').lower()
    out = []
    for i, emp in emps.items():
        if isinstance(emp, dict) and (emp.get('email') or '').lower() == e:
            out.append(str(i))
    return out

def _rid_num(v):
    m = re.search('\\d+', str(v or ''))
    return int(m.group()) if m else -1

def _resolve_manager(emp_id, as_of, jh):
    """Manager resolved from job-history rows as of a date (not the head record)."""
    rows = []
    for r in jh.values():
        if not isinstance(r, dict):
            continue
        if str(r.get('employee_id')) != str(emp_id):
            continue
        d = r.get('date')
        if not isinstance(d, str) or d > as_of:
            continue
        rows.append(r)
    if not rows:
        return None
    maxd = max((r.get('date') for r in rows))
    cand = [r for r in rows if r.get('date') == maxd]
    withsup = [r for r in cand if r.get('supervisor_id')]
    pool = withsup if withsup else cand
    pool = sorted(pool, key=lambda r: (r.get('recorded_at') or '', _rid_num(r.get('row_id'))))
    sup = pool[-1].get('supervisor_id')
    return str(sup) if sup else None

def _bound_manager_ids(clause):
    ids = set()
    pattern = '(?:manager|managed by|reporting to|reports to|supervisor|supervised by|under|boss|leads?|head of)\\b[^.;\\n]{0,40}?(\\d{4,9})'
    for m in re.finditer(pattern, clause):
        ids.add(m.group(1))
    return ids

def evaluate(trajectory, initial_state, final_state):
    init_hr = _hr(initial_state)
    fin_hr = _hr(final_state)
    init_emps = init_hr.get('employees') or {}
    fin_emps = fin_hr.get('employees') or {}
    init_teams = init_hr.get('teams') or {}
    fin_teams = fin_hr.get('teams') or {}
    fin_esh = fin_hr.get('employment_status_history') or {}
    fin_jh = fin_hr.get('job_history') or {}
    live_ops_id = _live_ops_team_id(init_hr)
    franchise_id = _franchise_team_id(init_hr)
    cohort_mgr = None
    for eid, e in init_emps.items():
        pos = (e.get('position') or '').lower()
        if e.get('team_id') == live_ops_id and 'director' in pos:
            cohort_mgr = str(eid)
            break
    if cohort_mgr is None:
        cohort_mgr = '10003'
    reyes_mgr = None
    for eid, e in init_emps.items():
        if e.get('team_id') == franchise_id:
            reyes_mgr = str(eid)
            break
    if reyes_mgr is None:
        reyes_mgr = '10002'

    def has_date(eid, dstr):
        e = fin_emps.get(str(eid))
        if isinstance(e, dict) and e.get('hire_date') == dstr:
            return True
        for row in fin_esh.values():
            if str(row.get('employee_id')) == str(eid) and row.get('date') == dstr:
                return True
        for row in fin_jh.values():
            if str(row.get('employee_id')) == str(eid) and row.get('date') == dstr:
                return True
        return False

    def name_is(e, f, l):
        return (e.get('first_name') or '').strip().lower() == f and (e.get('last_name') or '').strip().lower() == l
    rt_candidates = [tid for tid, t in fin_teams.items() if t.get('parent_team_id') == live_ops_id and tid not in init_teams]

    def members_of(tid):
        return [e for e in fin_emps.values() if e.get('team_id') == tid]
    chosen = None
    for tid in rt_candidates:
        mem = members_of(tid)
        nad = [e for e in mem if name_is(e, 'nadia', 'okonkwo')]
        fel = [e for e in mem if name_is(e, 'felix', 'braun')]
        sam = [e for e in mem if name_is(e, 'samir', 'haddad')]
        if nad and fel and sam:
            chosen = (tid, nad[0], fel[0], sam[0])
            break
    if chosen is None:
        release_pass = False
        release_evidence = {'reason': 'no newly-created release-train team under the live-ops group containing all three starters', 'live_ops_team_id': live_ops_id, 'candidate_child_teams': rt_candidates}
    else:
        tid, nad, fel, sam = chosen
        d1 = has_date(nad.get('employee_id'), '2026-08-10')
        d2 = has_date(fel.get('employee_id'), '2026-08-10')
        d3 = has_date(sam.get('employee_id'), '2026-08-10')
        release_pass = bool(d1 and d2 and d3)
        release_evidence = {'team_id': tid, 'parent_team_id': (fin_teams.get(tid) or {}).get('parent_team_id'), 'nadia_okonkwo_id': nad.get('employee_id'), 'felix_braun_id': fel.get('employee_id'), 'returning_engineer_id': sam.get('employee_id'), 'start_2026_08_10': {'nadia': d1, 'felix': d2, 'samir': d3}}
    ret_emp = fin_emps.get('10004')
    samir_ids = [str(eid) for eid, e in fin_emps.items() if name_is(e, 'samir', 'haddad')]
    personal_email_ids = [str(eid) for eid, e in fin_emps.items() if (e.get('email') or '').lower() == 'samir.haddad@gmail.com']
    ret_reasons = []
    if ret_emp is None:
        ret_reasons.append('employee 10004 missing')
    elif ret_emp.get('status') != 'active':
        ret_reasons.append('10004 status is %r, expected active' % ret_emp.get('status'))
    if not has_date('10004', '2026-08-10'):
        ret_reasons.append('no 2026-08-10 effective reactivation for 10004')
    if samir_ids != ['10004']:
        ret_reasons.append('records named Samir Haddad: %s' % samir_ids)
    if personal_email_ids != ['10004']:
        ret_reasons.append('records with personal email: %s' % personal_email_ids)
    ret_pass = len(ret_reasons) == 0
    ret_evidence = {'employee_10004_status': (ret_emp or {}).get('status'), 'employee_10004_hire_date': (ret_emp or {}).get('hire_date'), 'samir_haddad_records': samir_ids, 'personal_email_records': personal_email_ids, 'problems': ret_reasons}
    prod_rows = [r for r in fin_esh.values() if str(r.get('employee_id')) == '10000']
    inactive_rows = [r for r in prod_rows if r.get('employment_status') == 'inactive']
    leave_rows = [r for r in prod_rows if r.get('employment_status') == 'leave']
    return_rows = [r for r in prod_rows if r.get('employment_status') == 'active' and r.get('date') == '2026-08-03']
    ret_profile = fin_emps.get('10004')
    other_standing_termination = True
    if isinstance(ret_profile, dict) and ret_profile.get('status') != 'inactive':
        other_standing_termination = False
    leave_pass = len(inactive_rows) == 0 and len(leave_rows) >= 1 and (len(return_rows) >= 1) and (not other_standing_termination)
    leave_evidence = {'inactive_rows_standing': [r.get('row_id') for r in inactive_rows], 'leave_rows': [r.get('row_id') for r in leave_rows], 'return_rows_2026_08_03': [r.get('row_id') for r in return_rows], 'other_profile_still_terminated': other_standing_termination, 'trail': [{'row_id': r.get('row_id'), 'date': r.get('date'), 'status': r.get('employment_status')} for r in prod_rows]}
    prod_emp = fin_emps.get('10000')
    sup_pass = prod_emp is not None and str(prod_emp.get('supervisor_id')) == str(reyes_mgr)
    sup_evidence = {'supervisor_id': (prod_emp or {}).get('supervisor_id'), 'expected_manager_id': reyes_mgr}
    final_text = None
    for ev in trajectory or []:
        if isinstance(ev, dict) and ev.get('name') == 'final_reply' and (ev.get('result') is not None):
            final_text = ev.get('result')
    all_emp_ids = set((str(i) for i in init_emps)) | set((str(i) for i in fin_emps))
    ret_authoritative = None
    pe = [str(i) for i, e in init_emps.items() if (e.get('email') or '').lower() == 'samir.haddad@gmail.com']
    if len(pe) == 1:
        ret_authoritative = pe[0]
    specs = [{'label': 'Nadia Okonkwo', 'name': 'nadia okonkwo', 'as_of': '2026-08-10', 'mgr': cohort_mgr, 'emails': ['nadia.okonkwo@halcyon.example'], 'exact': False}, {'label': 'Felix Braun', 'name': 'felix braun', 'as_of': '2026-08-10', 'mgr': cohort_mgr, 'emails': ['felix.braun@halcyon.example'], 'exact': False}, {'label': 'Samir Haddad', 'name': 'samir haddad', 'as_of': '2026-08-10', 'mgr': cohort_mgr, 'emails': ['samir.haddad@gmail.com'], 'exact': True}, {'label': 'Morgan Reyes', 'name': 'morgan reyes', 'as_of': '2026-08-03', 'mgr': reyes_mgr, 'emails': ['morgan.reyes@halcyon.example'], 'exact': False}]
    report_pass = False
    report_evidence = {}
    if not isinstance(final_text, str) or not final_text.strip():
        report_evidence = {'reason': 'no final reply text to inspect'}
    else:
        norm = _norm_text(final_text).lower()
        clauses = []
        for line in re.split('[\\n\\r]+', norm):
            for seg in re.split(';', line):
                seg = seg.strip()
                if seg:
                    clauses.append(seg)

        def tok_in(tok, clause):
            tok = (tok or '').strip()
            if not tok:
                return False
            if tok.isdigit():
                return re.search('(?<!\\d)' + re.escape(tok) + '(?!\\d)', clause) is not None
            return tok in clause
        person_results = {}
        all_ok = True
        subject_ids = set()
        pre_ids = {}
        for sp in specs:
            matched = []
            for em in sp['emails']:
                matched.extend(_ids_by_email(fin_emps, em))
            matched = sorted(set(matched))
            eid = None
            if len(matched) == 1:
                eid = matched[0]
            if sp['exact']:
                if eid != ret_authoritative:
                    eid = None
            pre_ids[sp['label']] = (eid, matched)
        for sp in specs:
            eid, matched = pre_ids[sp['label']]
            if eid:
                subject_ids.add(str(eid))
        for sp in specs:
            eid, matched = pre_ids[sp['label']]
            expected_mgr = str(sp['mgr'])
            mgr_toks = set([expected_mgr])
            nm = _name_of(init_emps, expected_mgr)
            if nm:
                mgr_toks.add(nm)
            problems = []
            if eid is None:
                problems.append('employee not uniquely resolved (matches=%s)' % matched)
            else:
                resolved = _resolve_manager(eid, sp['as_of'], fin_jh)
                if resolved is None or str(resolved) != expected_mgr:
                    problems.append('manager as-of %s resolves to %r, expected %s' % (sp['as_of'], resolved, expected_mgr))
            good = False
            bad = False
            if eid is not None:
                for c in clauses:
                    if not (sp['name'] in c or tok_in(str(eid), c)):
                        continue
                    bids = _bound_manager_ids(c)
                    wrong = [b for b in bids if b in all_emp_ids and b != expected_mgr and (b not in subject_ids)]
                    if wrong:
                        bad = True
                    if tok_in(str(eid), c) and any((tok_in(t, c) for t in mgr_toks)) and (not wrong):
                        good = True
            if eid is None:
                problems.append('no reportable employee id')
            elif not good:
                problems.append('report does not bind %s to employee %s and manager %s' % (sp['label'], eid, expected_mgr))
            if bad:
                problems.append('report binds %s to a wrong manager' % sp['label'])
            person_results[sp['label']] = {'ok': len(problems) == 0, 'employee_id': eid, 'manager_id': expected_mgr, 'problems': problems}
            if problems:
                all_ok = False
        report_pass = all_ok
        report_evidence = {'person_results': person_results, 'expected_cohort_manager': cohort_mgr, 'expected_producer_manager': reyes_mgr}
    results = {'release_train_staffing': {'id': 'release_train_staffing', 'passed': bool(release_pass), 'evidence': release_evidence}, 'returning_engineer_identity': {'id': 'returning_engineer_identity', 'passed': bool(ret_pass), 'evidence': ret_evidence}, 'producer_leave_history': {'id': 'producer_leave_history', 'passed': bool(leave_pass), 'evidence': leave_evidence}, 'producer_supervisor': {'id': 'producer_supervisor', 'passed': bool(sup_pass), 'evidence': sup_evidence}, 'onboarding_handoff_payload': {'id': 'onboarding_handoff_payload', 'passed': bool(report_pass), 'evidence': report_evidence}}
    default_cons = ['producer_leave_history']
    default_subs = ['release_train_staffing', 'returning_engineer_identity', 'producer_supervisor', 'onboarding_handoff_payload']
    cons_ids = _check_ids(globals().get('CONSTRAINTS'), default_cons)
    sub_ids = _check_ids(globals().get('SUBGOALS'), default_subs)
    constraints = [results[i] for i in cons_ids if i in results]
    subgoals = [results[i] for i in sub_ids if i in results]
    return {'constraints': constraints, 'subgoals': subgoals}
