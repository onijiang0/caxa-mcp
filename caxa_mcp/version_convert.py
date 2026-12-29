"""Batch conversion of saved EXB files through the official CAXA CRX saveAs API."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from . import batch, exb_workflow as exb, native

# These are the versions exposed by the CAXA 2025 / 2027 CRX CRxDbExbVersion enum.
SUPPORTED_EXB_VERSIONS = ("2011", "2013", "2015", "2018", "2022", "2024")


def _selection(root: Path, recursive: bool, files: list[str] | None) -> dict[str, Path]:
    if files is not None and (not files or len(files) != len(set(files))):
        raise ValueError("Select at least one EXB file, without repeats.")
    return {name: path for name, (path, _) in batch._selection(
        root, recursive, None if files is None else dict.fromkeys(files, {})).items()}


def _fingerprint(plan: dict[str, Any]) -> str:
    return exb._revision(json.dumps(plan, ensure_ascii=False, sort_keys=True).encode("utf-8"))


def caxa_batch_convert_exb_version(
    folder_path: str,
    output_folder: str,
    target_version: str,
    files: list[str] | None = None,
    recursive: bool = False,
    source: Literal["auto", "native_file"] = "auto",
    preview_id: str | None = None,
) -> dict[str, Any]:
    """Preview or publish a batch EXB version conversion through official CAXA CRX.

    The first call scans the saved input set and returns ``preview_id``. Repeat the
    exact request with that id to convert into a new output folder. Originals are
    never overwritten. Conversion is performed by CAXA 2025/2027's official
    ``CRxDbDatabase::saveAs(..., CRxDbExbVersion)`` and each output is reopened by
    CRX before publication. The supported target versions are 2011, 2013, 2015,
    2018, 2022 and 2024. ``outcome_unknown`` is never retried automatically.
    """
    target_version = str(target_version).strip()
    if target_version not in SUPPORTED_EXB_VERSIONS:
        raise ValueError(
            f"Unsupported target_version {target_version!r}; official CAXA 2025/2027 CRX supports "
            + ", ".join(SUPPORTED_EXB_VERSIONS) + "."
        )
    if source not in ("auto", "native_file"):
        raise ValueError("EXB version conversion requires source='native_file' or source='auto'.")
    root, output = batch._folders(folder_path, output_folder)
    selected = _selection(root, recursive, files)
    if not selected:
        raise ValueError("No EXB files found in the selected input scope.")
    rows: list[dict[str, Any]] = []
    for relative, path in selected.items():
        row: dict[str, Any] = {
            "file": relative,
            "output_file": relative,
            "target_version": target_version,
            "state": "ready",
            "issues": [],
        }
        try:
            data = exb._read_bytes(path)
            row.update(source_revision=exb._revision(data), source_size=len(data))
        except (OSError, ValueError) as exc:
            row["state"] = "blocked"
            row["issues"].append(str(exc)[:400])
        rows.append(row)
    plan: dict[str, Any] = {
        "folder_path": str(root),
        "output_folder": str(output),
        "recursive": recursive,
        "source": "native_file",
        "target_version": target_version,
        "file_count": len(rows),
        "drawings": rows,
        "scan_complete": True,
        "published": False,
        "input_scope": "saved_file_only_not_unsaved_edits",
        "conversion_api": "CRxDbDatabase.saveAs(CRxDbExbVersion)",
    }
    blocked = sum(row["state"] == "blocked" for row in rows)
    if blocked:
        return {**plan, "state": "batch_blocked", "blocked_count": blocked}
    def unchanged():
        if (root.resolve(strict=True) != root or output.parent.resolve(strict=True) != output.parent or
                _selection(root, recursive, files) != selected):
            raise ValueError("Drawing scope or output directory changed. Preview again.")
        for row in rows:
            batch._read_unchanged(selected[row["file"]], row["source_revision"])

    key = _fingerprint(plan)
    if preview_id is None:
        unchanged()
        return {**plan, "state": "preview", "preview_id": key}
    if preview_id != key:
        raise ValueError("Drawing set, output folder or target version changed. Preview again. No output published.")

    api = plan["conversion_api"]

    def convert(data, row, _changes, target):
        row["state"] = "converting"
        receipt, converted = native.convert_exb_version(data, target)
        state = receipt["state"]
        row.update(request_id=receipt.get("request_id"), crx_state=state)
        if state in ("queued", "running", "outcome_unknown", "cleanup_pending"):
            row.update(state=state, next_action="query_original_receipt_only")
            return {**receipt, "next_action": row["next_action"]}, None
        if state != "sheet_read" or not converted:
            row["state"] = "failed"
            row["issues"].append(receipt.get("reason") or "crx_conversion_failed")
            return {**receipt, "state": "failed", "reason": row["issues"][-1]}, None
        if (receipt.get("conversion_target") != target or receipt.get("conversion_api") != api or
                receipt.get("conversion_page_inventory_verified") is not True):
            row["state"] = "failed"
            row["issues"].append("CRX conversion API, target or reopened page inventory evidence missing or mismatched.")
            return {**receipt, "state": "failed", "reason": row["issues"][-1]}, None
        row.update(state="converted_and_reopened", output_size=len(converted))
        return receipt, converted

    staging_rows = [dict(file=row["file"], source_revision=row["source_revision"],
                         output_name=row["file"], changes=True) for row in rows]
    jobs = {row["file"]: (selected[row["file"]], row, target_version) for row in rows}
    failure = batch._publish_set(output, staging_rows, jobs, unchanged, writer=convert)
    if failure:
        return {**plan, "state": "batch_failed", "failed_file": failure.get("file"), "failure": failure}
    for row, staged in zip(rows, staging_rows):
        row.update(output_revision=staged["output_revision"], reopened_by_crx=True, verified=True)
    return {**plan, "state": "batch_verified", "published": True, "converted_count": len(rows),
            "verification_scope": "official_saveAs_target_requested; reopened_page_metadata_fields_and_bom_in_caxa_crx; source_bytes_unchanged",
            "target_version_independently_verified": False, "target_application_verified": False}
