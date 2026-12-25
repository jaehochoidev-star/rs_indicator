"""Workflow publication checks: never recollect an already archived session."""
from datetime import date
import json
from pathlib import Path
from urllib.request import Request, urlopen

PUBLIC_LATEST = "https://jaehochoidev-star.github.io/rs_indicator/latest.json"


def already_archived(metadata, requested):
    if not isinstance(metadata, dict) or metadata.get("status") != "success":
        return False
    try:
        return date.fromisoformat(metadata["as_of"]) >= date.fromisoformat(requested)
    except (KeyError, TypeError, ValueError):
        return False


def archived_files_complete(docs, metadata):
    try:
        stamp = date.fromisoformat(metadata["as_of"]).isoformat()
        paths = ["index.html", "latest.json",
                 f"ranked-{stamp}.csv", f"top{int(metadata['settings']['top'])}-{stamp}.csv"]
        if "turnover_displayed" in metadata:
            paths.append(f"turnover40-{stamp}.csv")
        if "activity" in metadata:
            paths.extend([f"limit-up-{stamp}.csv", f"volume10m-{stamp}.csv"])
        return all((docs / p).is_file() and (docs / p).stat().st_size > 0 for p in paths)
    except (KeyError, ValueError, TypeError, OSError):
        return False


def public_matches(metadata, opener=urlopen):
    """If Pages is unreachable or an earlier deployment failed, republish
    the archived docs without KRX collection or Git writes."""
    try:
        request = Request(PUBLIC_LATEST, headers={"Cache-Control": "no-cache", "Accept": "application/json"})
        with opener(request, timeout=10) as response:
            data = json.loads(response.read(1_000_001))
        return data == metadata
    except (OSError, ValueError, TypeError):
        return False


def archive_needs_deploy(docs=Path("docs"), opener=urlopen):
    metadata = json.loads((docs / "latest.json").read_text(encoding="utf-8"))
    if not already_archived(metadata, metadata.get("as_of")) or not archived_files_complete(docs, metadata):
        raise ValueError("Archived dashboard incomplete; do not deploy it.")
    return not public_matches(metadata, opener)


if __name__ == "__main__":
    # A tiny output consumed by the workflow, not a publication action.
    print("true" if archive_needs_deploy() else "false")
