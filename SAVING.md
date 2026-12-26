# Signing in, and saving on the live app

Nobody sees anything on the live app before signing in. Each person has a name and a password of their own. With no passwords in the secrets the app stays shut.

Streamlit, the app's menu, Settings, Secrets:

    DESK_PASSWORD = "..."                 # a long password only you know

    [editors]
    "Asha" = "..."                        # their own, at least 8 characters

    [viewers]
    "Ravi" = "..."                        # their own, at least 8 characters

- The owner signs in with the name `Desk` and `DESK_PASSWORD`: everything, also the list of saved changes and undo.
- `[editors]` may fetch, upload, download and correct, and their name is on every change.
- `[viewers]` may look. They get no button that changes or downloads anything.

A password shorter than 8 characters opens nothing. Take a line out and that person is out at their next click. After 10 wrong passwords a name waits five minutes. Refreshing the browser page asks for the password again. Keep `GITHUB_TOKEN` as it is, and put it and `DESK_PASSWORD` above any `[section]`.

On the computer the app runs on, nothing is asked. A browser on another computer in the office has to sign in there too.

What happens on a save:

- "Saved for good" is shown only after GitHub has confirmed. Until then a red message stays on every page, the app tries again every minute, and an editor can download what is waiting.
- Two people at once: both changes are kept. If both changed the same fund and month in the holdings, the second save is refused, nothing is overwritten, and the refused version is kept in the vault.
- Every save gets a receipt in the private vault (`events/`): who, when, which file, before and after. The Data page shows them to the owner, who can take one back. An undo is a new save, so nothing is erased.
- Holdings of PMS and AIF houses, PL's estimates, ratings and calls, and the update log go to the private vault only.

Tests: `py -m unittest tests.test_together`
