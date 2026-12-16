import subprocess
import sys

result = subprocess.run(
    ["git", "grep", "-nEI", r"nc_(testsk|livesk)_", "--", "."],
    capture_output=True,
    text=True,
    check=False,
)
if result.returncode == 0:
    print("Potential Novac secret found in tracked files:\n" + result.stdout)
    sys.exit(1)
if result.returncode not in (1,):
    print(result.stderr or "Could not inspect tracked files.", file=sys.stderr)
    sys.exit(result.returncode)
print("No Novac secret key patterns found in tracked files.")
