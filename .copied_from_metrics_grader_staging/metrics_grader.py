import json, subprocess, sys

REPO = "C:/Users/admin/Desktop/Face Recognition/repo"
ATTEND = f"{REPO}/.copied_from_metrics_grader_staging"
REAL_ATTEND = f"{REPO}/memory/attendance"

def main():
    print("=== repro: stale/blank-sessions bug ===")
    print("ATTEND (wrong):", ATTEND)
    print("REAL_ATTEND (correct):", REAL_ATTEND)
    print()
    print("--- git grep for sessions.json under .copied_from_metrics_grader_staging/ ---")
    print("  sessions.json under staging dir exists:", __import__("os").path.exists(f"{ATTEND}/sessions.json"))
    print("  sessions.json under real dir exists:", __import__("os").path.exists(f"{REAL_ATTEND}/sessions.json"))
    print()
    print("--- if the grader opens the WRONG dir it will see either:")
    print("  (a) FileNotFoundError, or")
    print("  (b) an empty/blank sessions.json that the app never wrote")
    print()
    print("--- offline gitignore checks ---")
    rc = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_gitignore.py", "-v", "--no-header"],
        cwd=REPO,
        capture_output=True,
        text=True,
    ).returncode
    print("  pytest exit_code:", rc)
    print()
    print("--- real memory/attendance state ---")
    with open(f"{REAL_ATTEND}/sessions.json", "r", encoding="utf-8") as fh:
        data = json.load(fh)
    task_keys = [k for k in data["sessions"] if k.startswith("task")]
    print("  task sessions leaked:", task_keys)
    print("  sessions wrapper key present:", "sessions" in data)
    print("  total sessions:", len(data["sessions"]))
    print("  run6 records:", data["sessions"].get("run6", {}).get("records"))
    print("  last session records:", list(data["sessions"].values())[-1].get("records"))
    print("  gallery.enc starts with dpapi1:", open(f"{REAL_ATTEND}/gallery.enc", "rb").read()[:12] == b"dpapi1:AQAAA")
    print("  decisions.jsonl exists:", __import__("os").path.exists(f"{REAL_ATTEND}/decisions.jsonl"))
    print("  .gitignore has memory/attendance/ on its own line:", "memory/attendance/" in open(f"{REPO}/.gitignore", "r", encoding="utf-8").read().splitlines())
    print("  run6.csv first line:", open(f"{REAL_ATTEND}/attendance-run6.csv", "r", encoding="utf-8").readline().rstrip("\n"))
    print("  run6.csv second line:", open(f"{REAL_ATTEND}/attendance-run6.csv", "r", encoding="utf-8").readlines()[1].rstrip("\n"))
    print()
    print("VERDICT: the only real sessions.json is under memory/attendance/. " +
          "Any grader pointing ATTEND at .copied_from_metrics_grader_staging/ is reading a stale/blank file.")

if __name__ == "__main__":
    main()
