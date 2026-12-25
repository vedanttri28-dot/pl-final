# Saving on the live app

Looking is open to everyone with the link. Adding, editing and deleting need a code. Without a code in the secrets the live app is read only.

Streamlit, the app's menu, Settings, Secrets:

    DESK_PASSWORD = "a long password only you know"

    [editors]
    "Asha" = "a code for Asha, at least 8 characters"

`DESK_PASSWORD` is the owner: every change, My calls, the list of saved changes and undo. Each name under `[editors]` may add and correct, and their name is on every change. Take a line out and that person is out at once. Keep `GITHUB_TOKEN` as it is; put `DESK_PASSWORD` above any `[section]`.

What happens on a save:

- "Saved for good" is shown only after GitHub has confirmed. Until then a red message stays on every page, the app tries again every minute, and an editor can download what is waiting.
- Two people at once: both changes are kept. If both changed the same fund and month in the holdings, the second save is refused, nothing is overwritten, and the refused version is kept in the vault.
- Every save gets a receipt in the private vault (`events/`): who, when, which file, before and after. The Data page shows them to the owner, who can take one back. An undo is a new save, so nothing is erased.
- Holdings of PMS and AIF houses, PL's estimates, ratings and calls, and the update log go to the private vault only.

Tests: `py -m unittest tests.test_together`
