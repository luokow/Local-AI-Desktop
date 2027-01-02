"""Private WinUI + loopback probe; not run by the isolated implementation worker."""
import argparse
from pathlib import Path
import workspace_api_flow as flow


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    original_dialog = flow.dialog
    original_check = flow.check_no_plaintext
    seen = []

    def dialog(client, action="primary"):
        controls = client.req("interactive-rects")["bounds"]
        if "HanhuaApiRequestLimit" in controls:
            seen.append(action)
            client.set_value("HanhuaApiRequestLimit", "1")
        return original_dialog(client, action)

    def check(data):
        original_check(data)
        files = list((data / "hanhua-api-batches").glob("*.json"))
        assert len(files) == 1, files
        row = flow.run.get(files[0])
        assert (row["limit"], row["sent"], row["received"], row["saved"], row["unknown"]) == (1, 1, 1, 1, 0)
        assert set(row) <= {"version", "job_id", "session_id", "scope_id", "limit", "sent", "received", "saved", "unknown", "updated_utc"}

    flow.dialog = dialog
    flow.check_no_plaintext = check
    flow.verify(args.exe, args.out, "hanhua")
    assert seen == ["cancel", "primary"], seen


if __name__ == "__main__":
    main()
