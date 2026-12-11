"""Build notification data from the operations in one finished sync run."""
from datetime import datetime


def _file_path(directory, name):
    if not directory:
        return name
    return str(directory).rstrip("/\\") + "/" + name


def build_task_context(task_id, job, status, status_name, task_num, items,
                       create_time=None, end_time=None, error=None, size_text=""):
    """Only successful file copies/moves belong in ``files``.

    A record represents one destination. Directories, deletions, and skipped
    files must not be described as downloaded/copied files.
    """
    finished = end_time if end_time is not None else datetime.now().timestamp()
    successful, failed = [], []
    for item in items:
        if item.get("isPath", 0) or item.get("type") not in (0, 2):
            continue
        item_status = item.get("status")
        if item_status not in (2, 7):
            continue
        name = str(item.get("fileName") or "")
        record = {
            "name": name,
            "srcPath": _file_path(item.get("srcPath"), name),
            "dstPath": _file_path(item.get("dstPath"), name),
            "size": item.get("fileSize") or 0,
            "operation": "move" if item.get("type") == 2 else "copy",
            "status": item_status,
            "error": str(item.get("errMsg") or ""),
        }
        (successful if item_status == 2 else failed).append(record)
    successful.sort(key=lambda item: (item["dstPath"], item["srcPath"]))
    failed.sort(key=lambda item: (item["dstPath"], item["srcPath"]))
    return {
        "event": "task.finished",
        "taskId": task_id,
        "jobId": job.get("id", 0),
        "jobName": str(job.get("remark") or ""),
        "status": status,
        "statusName": status_name,
        "srcPath": str(job.get("srcPath") or ""),
        "dstPath": str(job.get("dstPath") or ""),
        "allNum": task_num.get("allNum", 0),
        "successNum": task_num.get("successNum", 0),
        "failNum": task_num.get("failNum", 0),
        "otherNum": task_num.get("otherNum", 0),
        "duration": int(max(0, finished - create_time)) if create_time is not None else int(task_num.get("duration") or 0),
        "size": task_num.get("sumSize", 0),
        "sizeText": size_text,
        "startTime": datetime.fromtimestamp(create_time).astimezone().isoformat(timespec="seconds") if create_time is not None else "",
        "endTime": datetime.fromtimestamp(finished).astimezone().isoformat(timespec="seconds"),
        "error": str(error or ""),
        "files": successful,
        "fileNames": [item["name"] for item in successful],
        "filesText": "\n".join("- " + item["dstPath"] for item in successful),
        "fileCount": len(successful),
        "failedFiles": failed,
        "failedFilesText": "\n".join("- " + item["dstPath"] + (": " + item["error"] if item["error"] else "") for item in failed),
        "failedFileCount": len(failed),
    }
