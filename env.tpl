# env.tpl -- every variable name the toolkit's connectors read, grouped by where its VALUE lives.
# Names only, never a value. Not named .env.tpl on purpose: the guard, the deny rules and
# .gitignore treat every .env.* as a secret file.
#
# [vault: <project>] names live in a secrets vault, in the project named. `tools/lt.py run` injects
# them into ONE command, and `tools/lt.py doctor` names every one still in plaintext in .env. Each
# secret's name in the vault is exactly the name here, upper case. The two project names below are
# the ones the tools look for: lt-keyboard for keys a session may use, lt-grants for keys held under
# a provider's grant or licence. A solo investigator may keep them all in .env.
# [config: .env] names are not secret and stay in the gitignored repo-root .env, set once per machine.
# [reserved] names have a consumer but no value is required.
#
# Every key is optional. A connector whose key is absent reports that and skips its keyed calls.

# [vault: lt-keyboard]
FEC_API_KEY=
SAM_GOV_API_KEY=
LDA_API_KEY=
GOVINFO_API_KEY=
MEDIACLOUD_API_KEY=
FLIGHTRADAR24_API_KEY=
OPENSKY_API_CLIENT_ID=
OPENSKY_API_CLIENT_SECRET=
TYPESAFE_API_KEY=

# [vault: lt-grants]
ALEPH_API_KEY=
OPENCORPORATES_API_KEY=
OPENSANCTIONS_API_KEY=

# [config: .env]
OPENCORPORATES_BASE_URL=
OPENSANCTIONS_BASE_URL=
ALEPH_HOST=
TYPESAFE_API_URL=
LT_SEC_UA=

# [reserved]
COURTLISTENER_TOKEN=
CT_OPEN_DATA_APP_TOKEN=
ARKHAM_API_KEY=
