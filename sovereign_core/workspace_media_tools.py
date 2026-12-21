"""Workspace-confined media playback and bounded transcoding adapters."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path, PurePosixPath

MAX_INPUT_BYTES = 100 * 1024 * 1024
MAX_OUTPUT_BYTES = 512 * 1024 * 1024
MAX_PROCESS_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_TAIL = 12_000
MAX_TRANSCODE_SECONDS = 600
VIDEO_SUFFIXES = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".ogv", ".mpeg", ".mpg"}


def _media_file(root: Path, relative_path: str) -> Path:
    if not isinstance(relative_path, str) or not relative_path or "\\" in relative_path or "\x00" in relative_path:
        raise ValueError("Media path must be a workspace-relative path.")
    relative = PurePosixPath(relative_path)
    if relative.is_absolute() or any(part in {"", ".", ".."} for part in relative.parts):
        raise ValueError("Media path cannot be absolute or traverse folders.")
    if any(":" in part or part != part.rstrip(" .") for part in relative.parts):
        raise ValueError("Media path contains an invalid operating-system path component.")
    if len(relative.parts) < 2 or relative.parts[0].casefold() != "media":
        raise ValueError("Media tools can access only files inside this workspace's media folder.")
    if relative.suffix.casefold() not in VIDEO_SUFFIXES:
        raise ValueError("The selected file is not a supported video format.")
    media_root = root / "media"
    if media_root.is_symlink():
        raise ValueError("The workspace media folder cannot be a symbolic link.")
    target = media_root.joinpath(*relative.parts[1:])
    current = media_root
    for part in relative.parts[1:]:
        current = current / part
        if current.is_symlink():
            raise ValueError("Media tools cannot follow symbolic links.")
    resolved_root = root.resolve()
    resolved_media = media_root.resolve()
    resolved_target = target.resolve()
    try:
        resolved_media.relative_to(resolved_root)
        resolved_target.relative_to(resolved_media)
    except ValueError as exc:
        raise ValueError("Media path escaped the active workspace.") from exc
    if not resolved_target.is_file():
        raise FileNotFoundError("The selected workspace media file does not exist.")
    size = resolved_target.stat().st_size
    if size < 1 or size > MAX_INPUT_BYTES:
        raise ValueError("Workspace video files must be between 1 byte and 100 MB for this operation.")
    return resolved_target


def _run_bounded(argv: list[str], cwd: Path, check_cancelled, timeout: int = 180) -> dict:
    started = time.monotonic()
    with tempfile.TemporaryFile(mode="w+b") as output:
        process = subprocess.Popen(
            argv, cwd=str(cwd), stdin=subprocess.DEVNULL,
            stdout=output, stderr=subprocess.STDOUT, shell=False,
            close_fds=os.name != "nt",
        )
        try:
            while process.poll() is None:
                check_cancelled()
                if time.monotonic() - started > timeout:
                    process.kill()
                    process.wait(timeout=5)
                    raise TimeoutError("Media conversion exceeded its 180-second time limit.")
                output.seek(0, os.SEEK_END)
                if output.tell() > MAX_PROCESS_OUTPUT_BYTES:
                    process.kill()
                    process.wait(timeout=5)
                    raise RuntimeError("Media conversion exceeded its 2 MB diagnostic-output limit.")
                time.sleep(0.1)
            output.seek(0, os.SEEK_END)
            size = output.tell()
            if size > MAX_PROCESS_OUTPUT_BYTES:
                raise RuntimeError("Media conversion exceeded its 2 MB diagnostic-output limit.")
            output.seek(max(0, size - MAX_OUTPUT_TAIL))
            tail = output.read(MAX_OUTPUT_TAIL).decode("utf-8", errors="replace")
            return {
                "exit_code": int(process.returncode),
                "output_tail": tail,
                "duration_seconds": round(time.monotonic() - started, 3),
            }
        except Exception:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            raise


def execute_workspace_media_tool(tool_name: str, arguments: dict, root: Path, check_cancelled) -> dict:
    source = _media_file(root, arguments.get("path"))
    if tool_name == "media.vlc.open_workspace_video":
        executable = shutil.which("vlc") or shutil.which("vlc.exe")
        if not executable:
            raise FileNotFoundError("VLC is not installed or is not available on PATH.")
        process = subprocess.Popen(
            [executable, "--no-one-instance", "--no-metadata-network-access", str(source)],
            cwd=str(source.parent), stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            shell=False, close_fds=os.name != "nt",
        )
        from .builtin_plugins import _wait_for_editor_document_window
        title = _wait_for_editor_document_window(process.pid, source.stem, timeout_seconds=12)
        return {
            "tool": tool_name,
            "status": "opened" if title else "launch_pending",
            "path": arguments["path"],
            "process_id": int(process.pid),
            "window_verified": bool(title),
            "window_title": title or "",
            "network_access": False,
        }

    if tool_name == "media.ffmpeg.convert_video":
        executable = shutil.which("ffmpeg") or shutil.which("ffmpeg.exe")
        if not executable:
            raise FileNotFoundError("FFmpeg is not installed or is not available on PATH.")
        output = source.with_name(source.stem + "-720p.mp4")
        if output.exists() or output.is_symlink():
            raise FileExistsError("The 720p output already exists; the original and existing output were left untouched.")
        temporary_output = source.with_name("." + source.stem + "-720p-" + uuid.uuid4().hex[:10] + ".tmp.mp4")
        argv = [
            executable, "-nostdin", "-hide_banner", "-loglevel", "error",
            "-protocol_whitelist", "file", "-i", str(source),
            "-map", "0:v:0", "-map", "0:a?",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-vf", "scale=-2:720", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", "-t", str(MAX_TRANSCODE_SECONDS),
            "-fs", str(MAX_OUTPUT_BYTES), "-threads", "1", "-n", str(temporary_output),
        ]
        try:
            result = _run_bounded(argv, source.parent, check_cancelled, timeout=180)
            if result["exit_code"] != 0:
                temporary_output.unlink(missing_ok=True)
                return {
                    "tool": tool_name, "status": "failed", "path": arguments["path"],
                    "output_path": "", "output_verified": False, "network_access": False,
                    **result,
                }
            if not temporary_output.is_file() or temporary_output.is_symlink():
                raise RuntimeError("FFmpeg exited successfully but did not create the expected temporary workspace output.")
            size = temporary_output.stat().st_size
            if size < 16 or size > MAX_OUTPUT_BYTES:
                raise RuntimeError("The FFmpeg output did not meet the bounded MP4 size contract.")
            with temporary_output.open("rb") as stream:
                header = stream.read(32)
            if b"ftyp" not in header:
                raise RuntimeError("The FFmpeg output did not contain a valid MP4 file signature.")
            digest = hashlib.sha256()
            with temporary_output.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
            # Atomic, no-overwrite publication; the final name cannot replace another file.
            os.link(temporary_output, output)
            temporary_output.unlink(missing_ok=True)
            return {
                "tool": tool_name, "status": "converted",
                "path": arguments["path"],
                "output_path": "media/" + output.name,
                "output_verified": True, "output_bytes": size,
                "output_sha256": digest.hexdigest(),
                "duration_cap_seconds": MAX_TRANSCODE_SECONDS,
                "network_access": False,
                **result,
            }
        except Exception:
            temporary_output.unlink(missing_ok=True)
            raise

    raise ValueError("Unsupported workspace media operation.")
