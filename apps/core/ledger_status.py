_verifier = None


def register_ledger_verifier(verifier):
    global _verifier
    _verifier = verifier


def get_ledger_status(fund):
    if _verifier is None:
        raise RuntimeError("No ledger verifier is configured.")
    return _verifier(fund)
