"""Set a new password for a local account when it has been forgotten.

    python -m src.langgraphagenticai.reset_password <username or email>   (or:  .\run.ps1 -ResetPassword)

Run it on the computer that holds data/app.db. It asks for the new password twice without showing it,
and signs that account out everywhere. Safe while the server is running.
"""

import getpass
import sys

from src.langgraphagenticai.api.auth import AuthStore


def main(argv=None) -> int:
    from src.langgraphagenticai.api.settings import DATA_DIR

    argv = sys.argv[1:] if argv is None else argv
    database = DATA_DIR / "app.db"
    if not database.exists():
        print(f"No database at {database}. Start the app once and create an account first.")
        return 1
    auth = AuthStore(database)
    identifier = argv[0] if argv else input("Username or email: ").strip()
    password = getpass.getpass("New password: ")
    if password != getpass.getpass("New password again: "):
        print("The two passwords are different. Nothing was changed.")
        return 1
    try:
        user = auth.set_password(identifier, password)
    except KeyError:
        print(f"No account called {identifier!r}.")
        return 1
    except ValueError as error:
        print(error)
        return 1
    print(f"Password changed for {user['username']}. Sign in with the new password.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
