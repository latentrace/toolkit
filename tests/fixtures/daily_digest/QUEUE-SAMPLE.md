# QUEUE-SAMPLE (decisions queue shard, synthetic fixture)

Every entry here is invented for the tests. None records a real decision.

## Add python-dateutil for the FARA date fix?
- Status: open
- Date: 2026-11-20
- Kind: dependency
- Blocked: the date-parsing change in the sample parser
- Meanwhile: the other two parts are done and on the branch
- Resolve: `py -3.13 -m pip install python-dateutil==2.9.0`, then say "installed" in any session

## Push the root-of-trust patch for the Stop hook?
- Status: yes 2026-11-21
- Date: 2026-11-19
- Kind: settings
- Blocked: the hook's new count
- Meanwhile: the patch is staged under work/
- Resolve: `git apply work/QUEUE-SAMPLE/hook.patch`

Free text under an entry is ignored by the digest.

## Approve the 9 tier upgrades for the court-confirmed edges?
- Status: open
- Date: 2026-11-18
- Kind: canon
- Blocked: the apply and its commit
- Meanwhile: the staged diff and its expected-delta are under work/
- Resolve: reply "apply" in the job's session
