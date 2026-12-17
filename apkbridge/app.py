from contextlib import contextmanager
import errno
import fnmatch
import json
import os
import queue
import re
import signal
import shlex
import shutil
import subprocess
import tempfile
import uuid
import threading
import time
import zipfile
from pathlib import Path

from flask import Flask, Response, jsonify, request, stream_with_context

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows unit-test fallback
    fcntl = None

app = Flask(__name__)

ADB_TARGET = os.environ.get("ADB_TARGET", "emulator:5555")
WORKSPACE_ROOT = Path(os.environ.get("WORKSPACE_ROOT", "/workspace")).resolve()
EMULATOR_DEVICE_PROFILE = os.environ.get("EMULATOR_DEVICE_PROFILE", "phone").strip().lower()
EMULATOR_DEVICE_PROFILE_STATE_PATH = Path(
    os.environ.get("EMULATOR_DEVICE_PROFILE_STATE_PATH", str(Path(tempfile.gettempdir()) / "apkbridge-device-profile.json"))
)
SCREENRECORD_BIT_RATE = max(1_000_000, int(os.environ.get("SCREENRECORD_BIT_RATE", "12000000")))
SCREENRECORD_TIME_LIMIT = max(10, min(180, int(os.environ.get("SCREENRECORD_TIME_LIMIT", "180"))))
SCREENRECORD_MAX_CONSECUTIVE_FAILURES = 3
SCREENRECORD_RETRY_DELAY_SECONDS = 0.5

VIDEO_BIT_RATE = max(
    1_000_000,
    int(os.environ.get("VIDEO_BIT_RATE", os.environ.get("SCRCPY_VIDEO_BIT_RATE", "6000000"))),
)
VIDEO_MAX_SIZE = max(320, int(os.environ.get("VIDEO_MAX_SIZE", os.environ.get("SCRCPY_MAX_SIZE", "720"))))
VIDEO_MAX_FPS = max(1, int(os.environ.get("VIDEO_MAX_FPS", os.environ.get("SCRCPY_MAX_FPS", "30"))))
VIDEO_FFMPEG_FRAGMENT_US = max(
    50000,
    int(os.environ.get("VIDEO_FFMPEG_FRAGMENT_US", os.environ.get("SCRCPY_FFMPEG_FRAGMENT_US", "125000"))),
)
VIDEO_STARTUP_TIMEOUT_SECONDS = max(
    1.0,
    float(os.environ.get("VIDEO_STARTUP_TIMEOUT_SECONDS", os.environ.get("SCRCPY_STARTUP_TIMEOUT_SECONDS", "20"))),
)
VIDEO_LOG_CAPTURE_LIMIT = max(
    4096,
    int(os.environ.get("VIDEO_LOG_CAPTURE_LIMIT", os.environ.get("SCRCPY_LOG_CAPTURE_LIMIT", "65536"))),
)
VIDEO_STREAM_LOCK_WAIT_SECONDS = max(
    0.0,
    float(os.environ.get("VIDEO_STREAM_LOCK_WAIT_SECONDS", os.environ.get("SCRCPY_STREAM_LOCK_WAIT_SECONDS", "8"))),
)
VIDEO_STREAM_LOCK_RETRY_INTERVAL_SECONDS = max(
    0.05,
    float(
        os.environ.get(
            "VIDEO_STREAM_LOCK_RETRY_INTERVAL_SECONDS",
            os.environ.get("SCRCPY_STREAM_LOCK_RETRY_INTERVAL_SECONDS", "0.1"),
        )
    ),
)
X11_DISPLAY = os.environ.get("X11_DISPLAY", "emulator:99.0+100,100").strip() or "emulator:99.0+100,100"
X11_VIDEO_SIZE = os.environ.get("X11_VIDEO_SIZE", "1080x2340").strip() or "1080x2340"
VIDEO_STARTUP_NUDGE_DELAY_SECONDS = max(0.0, float(os.environ.get("VIDEO_STARTUP_NUDGE_DELAY_SECONDS", "0.75")))
VIDEO_STARTUP_NUDGE_INTERVAL_SECONDS = max(0.05, float(os.environ.get("VIDEO_STARTUP_NUDGE_INTERVAL_SECONDS", "0.75")))
VIDEO_STARTUP_NUDGE_REPEATS = max(0, int(os.environ.get("VIDEO_STARTUP_NUDGE_REPEATS", "3")))
ADB_INSTALL_ABI = os.environ.get("ADB_INSTALL_ABI", "auto-ai").strip()
AI_NATIVE_LIB_PATTERNS = tuple(
    pattern.strip()
    for pattern in os.environ.get(
        "AI_NATIVE_LIB_PATTERNS",
        "libLlama-*.so,libmlc*.so,libtvm4j_runtime_packed.so",
    ).split(",")
    if pattern.strip()
)
VIDEO_STREAM_LOCK_PATH = Path(
    os.environ.get(
        "VIDEO_STREAM_LOCK_PATH",
        os.environ.get("SCRCPY_STREAM_LOCK_PATH", str(Path(tempfile.gettempdir()) / "apkbridge-display-video.lock")),
    )
)
VIDEO_STREAM_STATE_PATH = Path(
    os.environ.get(
        "VIDEO_STREAM_STATE_PATH",
        os.environ.get("SCRCPY_STREAM_STATE_PATH", str(Path(tempfile.gettempdir()) / "apkbridge-display-video.json")),
    )
)
VIDEO_SHUTDOWN_TIMEOUT_SECONDS = max(
    0.1,
    float(os.environ.get("VIDEO_SHUTDOWN_TIMEOUT_SECONDS", os.environ.get("SCRCPY_SHUTDOWN_TIMEOUT_SECONDS", "2"))),
)
KEY_MAP = {"HOME": "3", "BACK": "4", "RECENTS": "187", "POWER": "26", "MENU": "82"}
KEY_NAME_MAP = {
    "GoHome": KEY_MAP["HOME"],
    "GoBack": KEY_MAP["BACK"],
    "AppSwitch": KEY_MAP["RECENTS"],
    "Power": KEY_MAP["POWER"],
    "Menu": KEY_MAP["MENU"],
    "ArrowUp": "19",
    "ArrowDown": "20",
    "ArrowLeft": "21",
    "ArrowRight": "22",
    "Enter": "66",
    "Tab": "61",
    "Space": "62",
    "Backspace": "67",
    "Delete": "112",
}
VIDEO_STREAM_THREAD_LOCK = threading.Lock()
DEVICE_PROFILE_APPLY_LOCK = threading.Lock()
AUTO_INSTALL_ABI_MODES = {"", "auto", "none", "default"}
AUTO_AI_INSTALL_ABI_MODES = {"ai", "auto-ai", "prefer-ai", "mlc-ai"}
DEVICE_PROFILES = {
    "phone": {
        "id": "phone",
        "label": "Phone",
        "description": "Tall phone viewport for standard Android launcher apps.",
        "screen": {"width": 1080, "height": 2340},
        "density": 420,
        "launch_categories": ["android.intent.category.LAUNCHER", "android.intent.category.LEANBACK_LAUNCHER"],
    },
    "tv": {
        "id": "tv",
        "label": "TV",
        "description": "Landscape TV viewport with Leanback launch preference for Android TV apps.",
        "screen": {"width": 1920, "height": 1080},
        "density": 320,
        "launch_categories": ["android.intent.category.LEANBACK_LAUNCHER", "android.intent.category.LAUNCHER"],
    },
}


class VideoStreamBusy(RuntimeError):
    """Raised when the display stream manager cannot be acquired."""


class VideoStreamSuperseded(RuntimeError):
    """Raised when a newer client has replaced this display stream."""


def parse_log_filter(expression):
    """Parse uppercase AND/OR operators into OR groups of AND terms."""
    expression = str(expression or "").strip()
    if not expression:
        return []

    return [
        [term.strip().lower() for term in re.split(r"\s+AND\s+", group) if term.strip()]
        for group in re.split(r"\s+OR\s+", expression)
        if group.strip()
    ]


def log_line_matches_filter(line, expression):
    filter_groups = parse_log_filter(expression)
    if not filter_groups:
        return True

    normalized_line = str(line).lower()
    return any(all(term in normalized_line for term in group) for group in filter_groups)


def normalize_device_profile(value):
    profile_id = str(value or "").strip().lower()
    return profile_id if profile_id in DEVICE_PROFILES else "phone"


def device_profile_payload(profile_id=None):
    profile = DEVICE_PROFILES[normalize_device_profile(profile_id or active_device_profile())]
    return {
        "id": profile["id"],
        "label": profile["label"],
        "description": profile["description"],
        "screen": profile["screen"],
        "density": profile["density"],
    }


def active_device_profile():
    try:
        state = json.loads(EMULATOR_DEVICE_PROFILE_STATE_PATH.read_text(encoding="utf-8"))
        return normalize_device_profile(state.get("profile"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return normalize_device_profile(EMULATOR_DEVICE_PROFILE)


def device_profile_state_exists():
    try:
        return EMULATOR_DEVICE_PROFILE_STATE_PATH.is_file()
    except OSError:
        return False


def write_active_device_profile(profile_id):
    EMULATOR_DEVICE_PROFILE_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    payload = {"profile": normalize_device_profile(profile_id), "updated_at": time.time()}
    temp_path = EMULATOR_DEVICE_PROFILE_STATE_PATH.with_name(
        f"{EMULATOR_DEVICE_PROFILE_STATE_PATH.name}.{uuid.uuid4().hex}.tmp"
    )
    temp_path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    os.replace(temp_path, EMULATOR_DEVICE_PROFILE_STATE_PATH)


def apply_device_profile(profile_id):
    resolved_profile = DEVICE_PROFILES[normalize_device_profile(profile_id)]
    screen = resolved_profile["screen"]
    adb("shell", "wm", "size", f"{screen['width']}x{screen['height']}")
    adb("shell", "wm", "density", str(resolved_profile["density"]))
    adb("shell", "settings", "put", "system", "accelerometer_rotation", "0")
    adb("shell", "settings", "put", "system", "user_rotation", "0")
    wake_and_unlock()
    write_active_device_profile(resolved_profile["id"])
    shutdown_existing_video_stream()
    return device_profile_payload(resolved_profile["id"])


def ensure_initial_device_profile_applied():
    if device_profile_state_exists() or normalize_device_profile(EMULATOR_DEVICE_PROFILE) == "phone":
        return
    with DEVICE_PROFILE_APPLY_LOCK:
        if device_profile_state_exists():
            return
        apply_device_profile(EMULATOR_DEVICE_PROFILE)


def run(cmd, timeout=90):
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except FileNotFoundError as e:
        return 127, "", str(e)
    except subprocess.TimeoutExpired:
        return 1, "", "ADB Timeout"


def adb(*args, timeout=90):
    rc, out, err = run(["adb", "-s", ADB_TARGET, *args], timeout=timeout)
    if rc != 0:
        raise RuntimeError(err or out or "adb command failed")
    return out or err or "ok"


def run_binary(cmd, timeout=30):
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError as e:
        return 127, b"", str(e).encode("utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        return 1, b"", b"ADB Timeout"


def adb_binary(*args, timeout=30):
    rc, out, err = run_binary(["adb", "-s", ADB_TARGET, *args], timeout=timeout)
    if rc != 0:
        raise RuntimeError((err or out or b"adb command failed").decode("utf-8", errors="replace"))
    return out


def adb_popen(*args):
    return subprocess.Popen(
        ["adb", "-s", ADB_TARGET, *args],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        bufsize=0,
    )


def parse_abi_list(value):
    return [part.strip() for part in str(value or "").replace(" ", ",").split(",") if part.strip()]


def adb_getprop(prop_name, timeout=8):
    rc, out, err = run(["adb", "-s", ADB_TARGET, "shell", "getprop", prop_name], timeout=timeout)
    if rc != 0:
        raise RuntimeError(err or out or f"adb getprop {prop_name} failed")
    return out.strip()


def get_device_supported_abis():
    abis = parse_abi_list(adb_getprop("ro.product.cpu.abilist"))
    if abis:
        return abis

    fallback = []
    for prop_name in ("ro.product.cpu.abi", "ro.product.cpu.abi2"):
        value = adb_getprop(prop_name)
        if value and value not in fallback:
            fallback.append(value)
    return fallback


def apk_native_libs_by_abi(apk_path):
    libs_by_abi = {}
    try:
        with zipfile.ZipFile(apk_path) as apk:
            for entry_name in apk.namelist():
                parts = entry_name.split("/")
                if len(parts) != 3 or parts[0] != "lib" or not parts[2].endswith(".so"):
                    continue
                libs_by_abi.setdefault(parts[1], set()).add(parts[2])
    except (FileNotFoundError, zipfile.BadZipFile):
        return {}

    return {abi: sorted(libs) for abi, libs in sorted(libs_by_abi.items())}


def is_ai_native_lib(lib_name):
    lowered_name = lib_name.lower()
    return any(fnmatch.fnmatchcase(lowered_name, pattern.lower()) for pattern in AI_NATIVE_LIB_PATTERNS)


def apk_ai_native_libs_by_abi(apk_path):
    return {
        abi: [lib_name for lib_name in libs if is_ai_native_lib(lib_name)]
        for abi, libs in apk_native_libs_by_abi(apk_path).items()
        if any(is_ai_native_lib(lib_name) for lib_name in libs)
    }


def resolve_adb_install_abi(apk_path):
    mode = (ADB_INSTALL_ABI or "auto-ai").strip()
    mode_key = mode.lower()
    if mode_key in AUTO_INSTALL_ABI_MODES:
        return {
            "mode": mode or "auto",
            "resolved_abi": None,
            "reason": "Android package manager ABI auto-selection requested.",
            "device_abis": [],
            "apk_ai_abis": {},
        }
    if mode_key not in AUTO_AI_INSTALL_ABI_MODES:
        return {
            "mode": mode,
            "resolved_abi": mode,
            "reason": f"Explicit install ABI requested: {mode}.",
            "device_abis": [],
            "apk_ai_abis": {},
        }

    apk_ai_abis = apk_ai_native_libs_by_abi(apk_path)
    if not apk_ai_abis:
        return {
            "mode": mode,
            "resolved_abi": None,
            "reason": (
                "No AI native libraries matched "
                f"{', '.join(AI_NATIVE_LIB_PATTERNS)}; using Android package manager ABI auto-selection."
            ),
            "device_abis": [],
            "apk_ai_abis": {},
        }

    device_abis = get_device_supported_abis()
    if not device_abis:
        raise RuntimeError("Unable to determine device ABI list for AI-aware APK install.")

    compatible = [abi for abi in device_abis if abi in apk_ai_abis]
    if not compatible:
        raise RuntimeError(
            "APK contains AI native libraries for "
            f"{', '.join(sorted(apk_ai_abis))}, but the connected device exposes "
            f"{', '.join(device_abis)}. Use an emulator image with the matching ABI/native bridge "
            "(for ARM64-only AI libraries, use the API 36 Google APIs x86_64 image) or build the APK "
            "with AI native libraries for the emulator ABI."
        )

    selected = sorted(
        compatible,
        key=lambda abi: (-len(apk_ai_abis.get(abi, [])), device_abis.index(abi)),
    )[0]
    return {
        "mode": mode,
        "resolved_abi": selected,
        "reason": (
            f"Selected {selected} because the APK includes AI native libraries "
            f"({', '.join(apk_ai_abis[selected])}) for a device-supported ABI."
        ),
        "device_abis": device_abis,
        "apk_ai_abis": apk_ai_abis,
    }


def adb_install_plan(apk_path):
    abi_plan = resolve_adb_install_abi(apk_path)
    args = ["install", "-r", "-t", "-g"]
    if abi_plan["resolved_abi"]:
        args.extend(["--abi", abi_plan["resolved_abi"]])
    args.append(str(apk_path))
    return {"args": args, **abi_plan}


def adb_install_args(apk_path):
    return adb_install_plan(apk_path)["args"]


def install_abi_response_fields(install_plan):
    return {
        "install_abi": install_plan["resolved_abi"] or "auto",
        "install_abi_mode": install_plan["mode"],
        "install_abi_reason": install_plan["reason"],
        "device_abis": install_plan["device_abis"],
        "apk_ai_abis": install_plan["apk_ai_abis"],
    }


def video_stream_lock_retry_delay(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return 0
    return min(VIDEO_STREAM_LOCK_RETRY_INTERVAL_SECONDS, remaining)


@contextmanager
def video_stream_lock(wait_seconds=0.0):
    """Hold one live display capture across all gunicorn workers."""
    deadline = time.monotonic() + max(0.0, wait_seconds)

    if fcntl is None:
        acquired = False
        while True:
            acquired = VIDEO_STREAM_THREAD_LOCK.acquire(blocking=False)
            if acquired:
                break
            retry_delay = video_stream_lock_retry_delay(deadline)
            if retry_delay <= 0:
                break
            time.sleep(retry_delay)
        try:
            yield acquired
        finally:
            if acquired:
                VIDEO_STREAM_THREAD_LOCK.release()
        return

    VIDEO_STREAM_LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_file = VIDEO_STREAM_LOCK_PATH.open("a+b")
    acquired = False
    try:
        while True:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                acquired = True
                break
            except OSError as exc:
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    raise
                retry_delay = video_stream_lock_retry_delay(deadline)
                if retry_delay <= 0:
                    break
                time.sleep(retry_delay)
        yield acquired
    finally:
        if acquired:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
        lock_file.close()


def read_process_cmdline(pid):
    try:
        raw_cmdline = Path(f"/proc/{int(pid)}/cmdline").read_bytes()
    except (FileNotFoundError, ProcessLookupError, PermissionError, OSError, ValueError):
        return []

    return [part.decode("utf-8", errors="replace") for part in raw_cmdline.split(b"\0") if part]


def process_cmd_basename(args):
    return Path(args[0]).name if args else ""


def is_ffmpeg_cmdline_for_x11(args, display):
    return process_cmd_basename(args) == "ffmpeg" and "-f" in args and "x11grab" in args and bool(display) and display in args


def process_is_zombie(pid):
    try:
        stat_text = Path(f"/proc/{int(pid)}/stat").read_text(encoding="utf-8", errors="replace")
        state = stat_text.rsplit(")", 1)[1].strip().split()[0]
        return state == "Z"
    except (FileNotFoundError, ProcessLookupError, PermissionError, OSError, IndexError, ValueError):
        return False


def process_is_running(pid):
    try:
        pid = int(pid)
        if pid <= 0:
            return False
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except (OSError, ValueError):
        return False

    return not process_is_zombie(pid)


def send_signal_to_process_or_group(pid, sig):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False

    if pid <= 0 or pid == os.getpid():
        return False

    if os.name == "posix" and hasattr(os, "killpg"):
        try:
            os.killpg(pid, sig)
            return True
        except ProcessLookupError:
            return False
        except OSError as exc:
            if exc.errno not in (errno.ESRCH, errno.EPERM):
                app.logger.debug("failed to signal process group %s: %s", pid, exc)

    try:
        os.kill(pid, sig)
        return True
    except ProcessLookupError:
        return False
    except OSError as exc:
        if exc.errno not in (errno.ESRCH, errno.EPERM):
            app.logger.debug("failed to signal process %s: %s", pid, exc)
        return False


def terminate_pid(pid, label, cmdline_matches=None, timeout_seconds=None):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False

    if pid <= 0 or pid == os.getpid():
        return False

    args = read_process_cmdline(pid)
    if cmdline_matches and not cmdline_matches(args):
        app.logger.debug("skipping %s pid %s because cmdline no longer matches: %s", label, pid, shlex.join(args))
        return False

    if not process_is_running(pid):
        return False

    timeout_seconds = VIDEO_SHUTDOWN_TIMEOUT_SECONDS if timeout_seconds is None else max(0.0, timeout_seconds)
    app.logger.info("terminating previous %s pid %s", label, pid)
    send_signal_to_process_or_group(pid, signal.SIGTERM)

    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if not process_is_running(pid):
            return True
        time.sleep(0.05)

    sigkill = getattr(signal, "SIGKILL", signal.SIGTERM)
    app.logger.warning("force killing previous %s pid %s after %.1fs", label, pid, timeout_seconds)
    send_signal_to_process_or_group(pid, sigkill)
    return True


def terminate_process(proc, label):
    if not proc or proc.poll() is not None:
        return

    pid = getattr(proc, "pid", None)
    if pid:
        terminate_pid(pid, label)
    else:
        proc.terminate()

    try:
        proc.wait(timeout=0.5)
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            app.logger.warning("%s process did not exit after kill", label)


def iter_x11_ffmpeg_process_pids():
    proc_root = Path("/proc")
    if not proc_root.exists():
        return

    for proc_dir in proc_root.iterdir():
        if not proc_dir.name.isdigit():
            continue
        pid = int(proc_dir.name)
        if pid == os.getpid():
            continue
        if is_ffmpeg_cmdline_for_x11(read_process_cmdline(pid), X11_DISPLAY):
            yield pid


def read_video_stream_state():
    try:
        state = json.loads(VIDEO_STREAM_STATE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError) as exc:
        app.logger.warning("could not read display stream state %s: %s", VIDEO_STREAM_STATE_PATH, exc)
        return {}

    return state if isinstance(state, dict) else {}


def write_video_stream_state(owner_token, ffmpeg_proc, x11_display):
    VIDEO_STREAM_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    state = {
        "owner": owner_token,
        "worker_pid": os.getpid(),
        "ffmpeg_pid": getattr(ffmpeg_proc, "pid", None),
        "x11_display": x11_display,
        "x11_video_size": X11_VIDEO_SIZE,
        "started_at": time.time(),
    }
    temp_state_path = VIDEO_STREAM_STATE_PATH.with_name(f"{VIDEO_STREAM_STATE_PATH.name}.{owner_token}.tmp")
    temp_state_path.write_text(json.dumps(state, sort_keys=True), encoding="utf-8")
    os.replace(temp_state_path, VIDEO_STREAM_STATE_PATH)


def video_stream_state_matches(owner_token):
    return read_video_stream_state().get("owner") == owner_token


def clear_video_stream_state(owner_token):
    with video_stream_lock(wait_seconds=VIDEO_STREAM_LOCK_WAIT_SECONDS) as lock_acquired:
        if not lock_acquired:
            app.logger.warning("could not acquire display stream manager lock to clear owner %s", owner_token)
            return
        if read_video_stream_state().get("owner") != owner_token:
            return
        try:
            VIDEO_STREAM_STATE_PATH.unlink()
        except FileNotFoundError:
            pass


def shutdown_existing_video_stream():
    state = read_video_stream_state()
    x11_display = state.get("x11_display") or X11_DISPLAY
    recorded_pids = {pid for pid in (state.get("ffmpeg_pid"),) if pid}

    if state:
        terminate_pid(
            state.get("ffmpeg_pid"),
            "x11 ffmpeg",
            lambda args: is_ffmpeg_cmdline_for_x11(args, x11_display),
        )
        try:
            VIDEO_STREAM_STATE_PATH.unlink()
        except FileNotFoundError:
            pass

    for pid in iter_x11_ffmpeg_process_pids() or []:
        if pid in recorded_pids:
            continue
        terminate_pid(pid, "untracked x11 ffmpeg", lambda args: is_ffmpeg_cmdline_for_x11(args, X11_DISPLAY))


def fragmented_mp4_output_args(copy_video=True):
    args = [
        "-an",
        "-flush_packets",
        "1",
        "-muxdelay",
        "0",
        "-muxpreload",
        "0",
        "-movflags",
        "empty_moov+default_base_moof+separate_moof+omit_tfhd_offset",
        "-frag_duration",
        str(VIDEO_FFMPEG_FRAGMENT_US),
        "-min_frag_duration",
        str(VIDEO_FFMPEG_FRAGMENT_US),
        "-f",
        "mp4",
        "pipe:1",
    ]
    if copy_video:
        args[0:0] = ["-c:v", "copy"]
    return args


def x11_scale_filter(max_size_value):
    return (
        f"scale=if(gt(iw\\,ih)\\,-2\\,min(iw\\,{max_size_value})):"
        f"if(gt(iw\\,ih)\\,min(ih\\,{max_size_value})\\,-2),format=yuv420p"
    )


def x11_ffmpeg_command(bit_rate_value, max_size_value, max_fps_value):
    gop_size = max(1, max_fps_value * 2)
    return [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "warning",
        "-fflags",
        "+genpts",
        "-flags",
        "low_delay",
        "-f",
        "x11grab",
        "-draw_mouse",
        "0",
        "-framerate",
        str(max_fps_value),
        "-video_size",
        X11_VIDEO_SIZE,
        "-i",
        X11_DISPLAY,
        "-vf",
        x11_scale_filter(max_size_value),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-tune",
        "zerolatency",
        "-profile:v",
        "baseline",
        "-level",
        "4.2",
        "-pix_fmt",
        "yuv420p",
        "-b:v",
        str(bit_rate_value),
        "-maxrate",
        str(bit_rate_value),
        "-bufsize",
        str(bit_rate_value * 2),
        "-g",
        str(gop_size),
        "-keyint_min",
        str(max_fps_value),
        "-sc_threshold",
        "0",
        "-r",
        str(max_fps_value),
        *fragmented_mp4_output_args(copy_video=False),
    ]


def safe_workspace_path(rel):
    # Reject absolute paths and directory-traversal components before resolving
    parts = Path(rel).parts
    if os.path.isabs(rel) or ".." in parts:
        raise ValueError("Invalid path: must be a relative path with no '..' components")
    c = (WORKSPACE_ROOT / rel).resolve()
    if WORKSPACE_ROOT not in c.parents and c != WORKSPACE_ROOT:
        raise ValueError(f"Path '{rel}' resolves outside workspace '{WORKSPACE_ROOT}'")
    return c


def wake_and_unlock():
    try:
        adb("shell", "svc", "power", "stayon", "true")
        adb("shell", "input", "keyevent", KEY_MAP["MENU"])
        adb("shell", "wm", "dismiss-keyguard")
    except Exception:
        pass


def nudge_display_for_video_startup():
    if VIDEO_STARTUP_NUDGE_REPEATS <= 0:
        return

    try:
        adb("shell", "input", "keyevent", "224", timeout=5)
        adb("shell", "wm", "dismiss-keyguard", timeout=5)
    except Exception as exc:
        app.logger.debug("video startup wake nudge failed: %s", exc)

    for index in range(VIDEO_STARTUP_NUDGE_REPEATS):
        try:
            adb("shell", "input", "tap", "0", "0", timeout=5)
        except Exception as exc:
            app.logger.debug("video startup tap nudge failed: %s", exc)
            return
        if index + 1 < VIDEO_STARTUP_NUDGE_REPEATS:
            time.sleep(VIDEO_STARTUP_NUDGE_INTERVAL_SECONDS)


def schedule_video_startup_nudge():
    if VIDEO_STARTUP_NUDGE_REPEATS <= 0:
        return None

    def worker():
        if VIDEO_STARTUP_NUDGE_DELAY_SECONDS:
            time.sleep(VIDEO_STARTUP_NUDGE_DELAY_SECONDS)
        nudge_display_for_video_startup()

    thread = threading.Thread(target=worker, name="video-startup-nudge", daemon=True)
    thread.start()
    return thread


def launch_package(pkg):
    wake_and_unlock()
    errors = []
    categories = DEVICE_PROFILES[active_device_profile()]["launch_categories"]
    for category in categories:
        rc, out, err = run(["adb", "-s", ADB_TARGET, "shell", "monkey", "-p", pkg, "-c", category, "1"])
        if rc == 0:
            return out or err or f"Launched {pkg} with {category}"
        errors.append(err or out or f"{category} launch failed")
    raise RuntimeError("; ".join(errors) or f"Unable to launch {pkg}")


def shortcut_label_for_package(pkg):
    return str(pkg or "").strip().rsplit(".", 1)[-1] or str(pkg or "").strip()


def launcher_intent_uri(pkg, category, component=""):
    parts = [
        "#Intent",
        "action=android.intent.action.MAIN",
        f"category={category}",
        f"package={pkg}",
    ]
    if component:
        parts.append(f"component={component}")
    parts.append("end")
    return ";".join(parts)


def resolve_launcher_activity(pkg):
    categories = DEVICE_PROFILES[active_device_profile()]["launch_categories"]
    for category in categories:
        rc, out, err = run(
            [
                "adb",
                "-s",
                ADB_TARGET,
                "shell",
                "cmd",
                "package",
                "resolve-activity",
                "--brief",
                "-a",
                "android.intent.action.MAIN",
                "-c",
                category,
                pkg,
            ],
            timeout=10,
        )
        if rc != 0:
            continue
        lines = [line.strip() for line in (out or err).splitlines() if line.strip()]
        component = next((line for line in reversed(lines) if "/" in line and not line.startswith("priority=")), "")
        if component:
            return {"category": category, "component": component}
    return {"category": categories[0], "component": ""}


def add_package_to_home_screen(pkg):
    pkg = str(pkg or "").strip()
    if not pkg:
        return {"ok": False, "message": "No package name available for home-screen shortcut."}

    launcher_activity = resolve_launcher_activity(pkg)
    shortcut_intent = launcher_intent_uri(
        pkg,
        launcher_activity["category"],
        launcher_activity.get("component", ""),
    )
    label = shortcut_label_for_package(pkg)
    try:
        out = adb(
            "shell",
            "am",
            "broadcast",
            "-a",
            "com.android.launcher.action.INSTALL_SHORTCUT",
            "--es",
            "android.intent.extra.shortcut.NAME",
            label,
            "--es",
            "android.intent.extra.shortcut.INTENT",
            shortcut_intent,
            "--ez",
            "duplicate",
            "false",
            timeout=10,
        )
        return {
            "ok": True,
            "message": out,
            "intent": shortcut_intent,
            "label": label,
        }
    except Exception as exc:
        app.logger.warning("could not request launcher shortcut for %s: %s", pkg, exc)
        return {
            "ok": False,
            "message": str(exc),
            "intent": shortcut_intent,
            "label": label,
        }


def get_screen_size():
    output = adb("shell", "wm", "size")
    parsed_size = None
    for line in output.splitlines():
        cleaned = line.strip()
        label = ""
        if ":" in cleaned:
            label, cleaned = cleaned.split(":", 1)
            label = label.strip().lower()
            cleaned = cleaned.strip()
        if "x" not in cleaned:
            continue
        left, right = cleaned.lower().split("x", 1)
        if left.isdigit() and right.isdigit():
            parsed_size = {"width": int(left), "height": int(right)}
            if label == "override size":
                return parsed_size
    if parsed_size:
        return parsed_size
    raise RuntimeError("Unable to determine emulator screen size")


def clamp_coordinate(value, maximum):
    return max(0, min(int(round(float(value))), max(0, maximum - 1)))


def parse_number(value, field_name):
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"Input payload requires numeric {field_name}")
    if parsed != parsed or parsed in (float("inf"), float("-inf")):
        raise ValueError(f"Input payload requires finite {field_name}")
    return parsed


def coordinate_from_payload(payload, absolute_field, ratio_field, maximum):
    if payload.get(absolute_field) is not None:
        return clamp_coordinate(parse_number(payload.get(absolute_field), absolute_field), maximum)
    if payload.get(ratio_field) is not None:
        ratio = max(0.0, min(1.0, parse_number(payload.get(ratio_field), ratio_field)))
        return clamp_coordinate(ratio * max(0, maximum - 1), maximum)
    raise ValueError(f"Input payload requires {absolute_field} or {ratio_field}")


def shell_quote_text(value):
    return shlex.quote(str(value))


def execute_input_event(payload):
    event_type = str(payload.get("type", "")).strip().lower()
    if not event_type:
        raise ValueError("Input payload requires a type")

    if event_type == "key":
        key_name = str(payload.get("key", "")).strip()
        key_code = KEY_NAME_MAP.get(key_name)
        if not key_code:
            raise ValueError(f"Unsupported key '{key_name}'")
        adb("shell", "input", "keyevent", key_code)
        return {"message": f"Sent key {key_name}", "adb": ["shell", "input", "keyevent", key_code]}

    if event_type == "text":
        text = str(payload.get("text", ""))
        if not text:
            raise ValueError("Input text event requires non-empty text")
        adb("shell", f"input text {shell_quote_text(text)}")
        return {"message": "Sent text input", "adb": ["shell", "input", "text", text]}

    if event_type in {"tap", "swipe"}:
        size = get_screen_size()
        if event_type == "tap":
            x = coordinate_from_payload(payload, "x", "xRatio", size["width"])
            y = coordinate_from_payload(payload, "y", "yRatio", size["height"])
            adb("shell", "input", "tap", str(x), str(y))
            return {
                "message": f"Tapped {x},{y}",
                "adb": ["shell", "input", "tap", str(x), str(y)],
                "screen": size,
            }

        start_x = coordinate_from_payload(payload, "startX", "startXRatio", size["width"])
        start_y = coordinate_from_payload(payload, "startY", "startYRatio", size["height"])
        end_x = coordinate_from_payload(payload, "endX", "endXRatio", size["width"])
        end_y = coordinate_from_payload(payload, "endY", "endYRatio", size["height"])
        duration_ms = max(50, min(5000, int(payload.get("durationMs", 250))))
        adb(
            "shell",
            "input",
            "swipe",
            str(start_x),
            str(start_y),
            str(end_x),
            str(end_y),
            str(duration_ms),
        )
        return {
            "message": f"Swiped {start_x},{start_y} -> {end_x},{end_y}",
            "adb": [
                "shell",
                "input",
                "swipe",
                str(start_x),
                str(start_y),
                str(end_x),
                str(end_y),
                str(duration_ms),
            ],
            "screen": size,
        }

    raise ValueError(f"Unsupported input type '{event_type}'")


def detect_package_name(apk_path):
    apk = str(apk_path)
    probes = [
        (["aapt", "dump", "badging", apk], "badging"),
        (["apkanalyzer", "apk", "summary", apk], "plain"),
    ]

    for cmd, mode in probes:
        rc, out, err = run(cmd)
        if rc != 0:
            continue

        text = out.strip() or err.strip()
        if not text:
            continue

        if mode == "badging":
            for line in text.splitlines():
                line = line.strip()
                if not line.startswith("package:"):
                    continue
                marker = "name='"
                idx = line.find(marker)
                if idx == -1:
                    continue
                start = idx + len(marker)
                end = line.find("'", start)
                if end > start:
                    return line[start:end]
        else:
            # apkanalyzer apk summary returns: "package_id\tversion_code\tversion_name"
            lines = text.splitlines()
            if lines:
                pkg = lines[0].strip().split('\t')[0]
                if pkg:
                    return pkg

    return ""


def list_installed_packages():
    lines = adb("shell", "pm", "list", "packages").splitlines()
    packages = set()
    for line in lines:
        cleaned = line.strip()
        if cleaned.startswith("package:"):
            pkg = cleaned.split("package:", 1)[1].strip()
            if pkg:
                packages.add(pkg)
    return packages


def infer_installed_package(previous_packages):
    current_packages = list_installed_packages()
    new_packages = sorted(current_packages - previous_packages)
    if new_packages:
        return new_packages[-1]
    return ""


def install_response_payload(apk_path, package_hint="", before_packages=None):
    previous_packages = before_packages if before_packages is not None else list_installed_packages()
    detected_pkg = detect_package_name(apk_path)
    final_pkg = package_hint or detected_pkg
    install_plan = adb_install_plan(apk_path)
    out = adb(*install_plan["args"])
    if not final_pkg:
        final_pkg = infer_installed_package(previous_packages)

    home_screen = add_package_to_home_screen(final_pkg) if final_pkg else {
        "ok": False,
        "message": "No package name available for home-screen shortcut.",
    }
    return {
        "ok": True,
        "message": out,
        "package": final_pkg,
        **install_abi_response_fields(install_plan),
        "home_screen": home_screen,
        "launch": launch_package(final_pkg) if final_pkg else None,
    }


def video_prerequisite_error():
    missing = [tool for tool in ("adb", "ffmpeg") if not shutil.which(tool)]
    if missing:
        return f"Missing required video tool(s): {', '.join(missing)}", 500

    rc, out, err = run(["adb", "-s", ADB_TARGET, "get-state"], timeout=8)
    state = (out or err).strip()
    if rc != 0 or state != "device":
        detail = state or "adb get-state did not report device"
        return f"Emulator ADB target {ADB_TARGET} is not ready: {detail}", 503

    return None


@app.get("/health")
def health():
    try:
        ensure_initial_device_profile_applied()
        return jsonify({"ok": "device" in adb("devices"), "target": ADB_TARGET, "device_profile": device_profile_payload()})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/device-profile")
def get_device_profile():
    return jsonify(
        {
            "ok": True,
            "active": device_profile_payload(),
            "profiles": [device_profile_payload(profile_id) for profile_id in DEVICE_PROFILES],
        }
    )


@app.post("/device-profile")
def set_device_profile():
    data = request.get_json(force=True, silent=True) or {}
    requested_profile = data.get("profile", "")
    if normalize_device_profile(requested_profile) != str(requested_profile or "").strip().lower():
        return jsonify({"ok": False, "error": "Unsupported device profile"}), 400
    try:
        profile = apply_device_profile(requested_profile)
        return jsonify(
            {
                "ok": True,
                "active": profile,
                "profiles": [device_profile_payload(profile_id) for profile_id in DEVICE_PROFILES],
                "message": f"Switched emulator test profile to {profile['label']} ({profile['screen']['width']}x{profile['screen']['height']}).",
            }
        )
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/browse-apks")
def browse_apks():
    p = request.args.get("path", "").strip()
    try:
        base = safe_workspace_path(p) if p else WORKSPACE_ROOT
        cwd = "" if base == WORKSPACE_ROOT else str(base.relative_to(WORKSPACE_ROOT))
        parent = (
            None
            if base == WORKSPACE_ROOT
            else ("" if base.parent == WORKSPACE_ROOT else str(base.parent.relative_to(WORKSPACE_ROOT)))
        )
        entries = sorted(base.iterdir())
        dirs = [{"name": x.name, "path": str(x.relative_to(WORKSPACE_ROOT))} for x in entries if x.is_dir()]
        apks = [{"name": x.name, "path": str(x.relative_to(WORKSPACE_ROOT))} for x in entries if x.suffix.lower() == ".apk"]
        return jsonify({"ok": True, "cwd": cwd, "parent": parent, "directories": dirs, "apks": apks})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.get("/apk-package")
def apk_package():
    rel = request.args.get("path", "").strip()
    if not rel:
        return jsonify({"error": "Missing apk path"}), 400
    try:
        apk = safe_workspace_path(rel)
        if apk.suffix.lower() != ".apk" or not apk.is_file():
            return jsonify({"error": "Invalid APK path"}), 400
        package = detect_package_name(apk)
        return jsonify({"ok": True, "package": package})
    except Exception as e:
        return jsonify({"error": str(e)}), 400


@app.post("/install")
def install():
    if "apk" not in request.files:
        return jsonify({"error": "No APK file provided"}), 400
    f = request.files["apk"]
    pkg = request.form.get("package", "").strip()
    tmp_path = None
    try:
        before_packages = list_installed_packages()
        with tempfile.NamedTemporaryFile(suffix=".apk", delete=False) as tmp:
            f.save(tmp.name)
            tmp_path = tmp.name
        return jsonify(install_response_payload(tmp_path, pkg, before_packages))
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    finally:
        if tmp_path:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


@app.post("/install-built")
def install_built():
    data = request.get_json(force=True, silent=True) or {}
    try:
        before_packages = list_installed_packages()
        apk = safe_workspace_path(data.get("relative_path", ""))
        pkg = data.get("package", "").strip()
        return jsonify(install_response_payload(apk, pkg, before_packages))
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/launch")
def launch():
    data = request.get_json(force=True, silent=True) or {}
    pkg = data.get("package", "").strip()
    if not pkg:
        return jsonify({"error": "No package specified"}), 400
    try:
        return jsonify({"ok": True, "message": launch_package(pkg)})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.post("/wake")
def wake():
    try:
        wake_and_unlock()
        return jsonify({"ok": True, "message": "Device woken"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.post("/input-key")
def input_key():
    data = request.get_json(force=True, silent=True) or {}
    try:
        result = execute_input_event({"type": "key", **data})
        return jsonify({"ok": True, **result})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.get("/display-video")
@app.get("/scrcpy-video")
def display_video():
    """Stream the emulator's virtual X display as fragmented MP4 over plain HTTP.

    The emulator window runs inside Xvfb in the emulator container. The bridge
    records that display with FFmpeg x11grab, encodes browser-compatible H.264,
    and keeps the browser on the same ordinary HTTP/MSE contract as before.
    """
    bit_rate = request.args.get("bit_rate", str(VIDEO_BIT_RATE)).strip()
    max_size = request.args.get("max_size", str(VIDEO_MAX_SIZE)).strip()
    max_fps = request.args.get("max_fps", str(VIDEO_MAX_FPS)).strip()

    try:
        bit_rate_value = max(1_000_000, int(bit_rate))
        max_size_value = max(320, int(max_size))
        max_fps_value = max(1, min(60, int(max_fps)))
    except ValueError:
        return jsonify({"ok": False, "error": "bit_rate, max_size, and max_fps must be integers"}), 400

    prerequisite_error = video_prerequisite_error()
    if prerequisite_error:
        message, status_code = prerequisite_error
        return jsonify({"ok": False, "error": message}), status_code

    def generate_x11_mp4():
        ffmpeg_proc = None
        stream_queue = queue.Queue()
        stderr_chunks = []
        owner_token = uuid.uuid4().hex
        state_registered = False

        def append_stderr(chunk):
            if not chunk:
                return
            captured = sum(len(item) for item in stderr_chunks)
            remaining = VIDEO_LOG_CAPTURE_LIMIT - captured
            if remaining > 0:
                stderr_chunks.append(chunk[:remaining])

        def collected_stderr():
            return b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()

        def fail_stream(reason):
            stderr_text = collected_stderr()
            message = f"{reason}: {stderr_text}" if stderr_text else reason
            app.logger.error("display video stream failed: %s", message)
            raise RuntimeError(message)

        def drain_pending_stderr():
            while True:
                try:
                    stream_name, chunk = stream_queue.get_nowait()
                except queue.Empty:
                    break
                if stream_name != "ffmpeg-stdout":
                    append_stderr(chunk)

        def pump_pipe(fileobj, stream_name, chunk_size=32 * 1024):
            try:
                while fileobj:
                    chunk = fileobj.read(chunk_size)
                    stream_queue.put((stream_name, chunk or b""))
                    if not chunk:
                        break
            except Exception as exc:
                stream_queue.put((f"{stream_name}:error", str(exc).encode("utf-8", errors="replace")))

        def fail_if_superseded():
            if not video_stream_state_matches(owner_token):
                raise VideoStreamSuperseded("display video stream was replaced by a newer client")

        try:
            ffmpeg_cmd = x11_ffmpeg_command(bit_rate_value, max_size_value, max_fps_value)

            with video_stream_lock(wait_seconds=VIDEO_STREAM_LOCK_WAIT_SECONDS) as lock_acquired:
                if not lock_acquired:
                    raise VideoStreamBusy("timed out waiting for the display stream manager lock")

                shutdown_existing_video_stream()
                ffmpeg_proc = subprocess.Popen(
                    ffmpeg_cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=0,
                    start_new_session=True,
                )
                write_video_stream_state(owner_token, ffmpeg_proc, X11_DISPLAY)
                state_registered = True

            schedule_video_startup_nudge()

            threading.Thread(target=pump_pipe, args=(ffmpeg_proc.stdout, "ffmpeg-stdout"), daemon=True).start()
            threading.Thread(target=pump_pipe, args=(ffmpeg_proc.stderr, "ffmpeg-stderr"), daemon=True).start()

            delivered = False
            startup_deadline = time.monotonic() + VIDEO_STARTUP_TIMEOUT_SECONDS
            while True:
                try:
                    stream_name, chunk = stream_queue.get(timeout=0.25)
                except queue.Empty:
                    fail_if_superseded()
                    if ffmpeg_proc.poll() is not None:
                        break
                    if not delivered and time.monotonic() >= startup_deadline:
                        drain_pending_stderr()
                        fail_if_superseded()
                        fail_stream(f"timed out waiting {VIDEO_STARTUP_TIMEOUT_SECONDS:g}s for X display video")
                    continue

                if stream_name == "ffmpeg-stdout":
                    if not chunk:
                        fail_if_superseded()
                        if ffmpeg_proc.poll() is not None:
                            break
                        continue

                    fail_if_superseded()
                    delivered = True
                    yield chunk
                    continue

                append_stderr(chunk)

            if not delivered:
                fail_if_superseded()
                fail_stream("display video stream ended before producing video")

            stderr_text = collected_stderr()
            if stderr_text:
                app.logger.warning(
                    "display video stream ended: %s",
                    stderr_text,
                )
        finally:
            terminate_process(ffmpeg_proc, "x11 ffmpeg")
            if state_registered:
                clear_video_stream_state(owner_token)

    def generate_screenrecord_mp4(fallback_reason):
        app.logger.warning("Using adb screenrecord MP4 fallback for /display-video: %s", fallback_reason)
        consecutive_failures = 0

        while consecutive_failures < SCREENRECORD_MAX_CONSECUTIVE_FAILURES:
            screenrecord_proc = None
            ffmpeg_proc = None
            stream_queue = queue.Queue()
            stderr_chunks = []

            def append_stderr(chunk):
                if not chunk:
                    return
                captured = sum(len(item) for item in stderr_chunks)
                remaining = VIDEO_LOG_CAPTURE_LIMIT - captured
                if remaining > 0:
                    stderr_chunks.append(chunk[:remaining])

            def collected_stderr():
                return b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()

            def pump_pipe(fileobj, stream_name, chunk_size=32 * 1024):
                try:
                    while fileobj:
                        chunk = fileobj.read(chunk_size)
                        stream_queue.put((stream_name, chunk or b""))
                        if not chunk:
                            break
                except Exception as exc:
                    stream_queue.put((f"{stream_name}:error", str(exc).encode("utf-8", errors="replace")))

            try:
                screenrecord_proc = adb_popen(
                    "exec-out",
                    "screenrecord",
                    "--bugreport",
                    "--output-format=h264",
                    "--bit-rate",
                    str(bit_rate_value),
                    "--time-limit",
                    str(SCREENRECORD_TIME_LIMIT),
                    "-",
                )
                ffmpeg_cmd = [
                    "ffmpeg",
                    "-hide_banner",
                    "-loglevel",
                    "warning",
                    "-fflags",
                    "+genpts",
                    "-flags",
                    "low_delay",
                    "-probesize",
                    "65536",
                    "-analyzeduration",
                    "1000000",
                    "-f",
                    "h264",
                    "-i",
                    "pipe:0",
                    *fragmented_mp4_output_args(),
                ]
                ffmpeg_proc = subprocess.Popen(
                    ffmpeg_cmd,
                    stdin=screenrecord_proc.stdout,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    bufsize=0,
                )
                if screenrecord_proc.stdout:
                    screenrecord_proc.stdout.close()

                schedule_video_startup_nudge()

                open_streams = 0
                for fileobj, stream_name in (
                    (ffmpeg_proc.stdout, "ffmpeg-stdout"),
                    (ffmpeg_proc.stderr, "ffmpeg-stderr"),
                    (screenrecord_proc.stderr, "screenrecord-stderr"),
                ):
                    if fileobj:
                        open_streams += 1
                        threading.Thread(target=pump_pipe, args=(fileobj, stream_name), daemon=True).start()

                delivered = False
                startup_deadline = time.monotonic() + VIDEO_STARTUP_TIMEOUT_SECONDS
                while open_streams > 0:
                    try:
                        stream_name, chunk = stream_queue.get(timeout=0.25)
                    except queue.Empty:
                        if ffmpeg_proc.poll() is not None:
                            break
                        if not delivered and time.monotonic() >= startup_deadline:
                            break
                        continue

                    if not chunk:
                        open_streams -= 1
                        continue

                    if stream_name == "ffmpeg-stdout":
                        delivered = True
                        consecutive_failures = 0
                        yield chunk
                    else:
                        append_stderr(chunk)

                if delivered:
                    continue

                consecutive_failures += 1
                stderr_text = collected_stderr()
                app.logger.warning(
                    "adb screenrecord MP4 fallback produced no video (%s/%s): %s",
                    consecutive_failures,
                    SCREENRECORD_MAX_CONSECUTIVE_FAILURES,
                    stderr_text or "no stderr",
                )
                if consecutive_failures < SCREENRECORD_MAX_CONSECUTIVE_FAILURES:
                    time.sleep(SCREENRECORD_RETRY_DELAY_SECONDS)
            finally:
                for proc in (screenrecord_proc, ffmpeg_proc):
                    if proc and proc.poll() is None:
                        proc.terminate()
                        try:
                            proc.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                if screenrecord_proc and screenrecord_proc.stderr:
                    screenrecord_proc.stderr.close()
                if ffmpeg_proc and ffmpeg_proc.stdout:
                    ffmpeg_proc.stdout.close()
                if ffmpeg_proc and ffmpeg_proc.stderr:
                    ffmpeg_proc.stderr.close()

        raise RuntimeError(f"X display capture failed and adb screenrecord fallback produced no video: {fallback_reason}")

    def generate_with_fallback():
        try:
            yield from generate_x11_mp4()
        except VideoStreamSuperseded:
            app.logger.info("display video stream ended because a newer request replaced it")
            return
        except VideoStreamBusy:
            raise
        except RuntimeError as exc:
            yield from generate_screenrecord_mp4(str(exc))

    stream = generate_with_fallback()
    try:
        first_chunk = next(stream)
    except StopIteration:
        return jsonify({"ok": False, "error": "display video stream ended before producing video"}), 503
    except VideoStreamBusy as e:
        return jsonify({"ok": False, "error": str(e)}), 503
    except VideoStreamSuperseded as e:
        return jsonify({"ok": False, "error": str(e)}), 409
    except RuntimeError as e:
        return jsonify({"ok": False, "error": str(e)}), 503
    except Exception as e:
        app.logger.exception("display video stream failed before headers")
        return jsonify({"ok": False, "error": str(e)}), 500

    def generate_with_first_chunk():
        try:
            yield first_chunk
            yield from stream
        finally:
            stream.close()

    return Response(
        stream_with_context(generate_with_first_chunk()),
        mimetype='video/mp4; codecs="avc1.42E01E"',
        headers={
            "Cache-Control": "no-store, no-transform",
            "X-Accel-Buffering": "no",
        },
        direct_passthrough=True,
    )


@app.post("/input-event")
def input_event():
    data = request.get_json(force=True, silent=True) or {}
    try:
        result = execute_input_event(data)
        return jsonify({"ok": True, **result})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.get("/frame")
def frame():
    try:
        png = adb_binary("exec-out", "screencap", "-p", timeout=20)
        return Response(png, mimetype="image/png")
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.get("/screenrecord")
def screenrecord():
    bit_rate = request.args.get("bit_rate", str(SCREENRECORD_BIT_RATE)).strip()
    time_limit = request.args.get("time_limit", str(SCREENRECORD_TIME_LIMIT)).strip()

    try:
        bit_rate_value = max(1_000_000, int(bit_rate))
        time_limit_value = max(10, min(180, int(time_limit)))
    except ValueError:
        return jsonify({"ok": False, "error": "bit_rate and time_limit must be integers"}), 400

    def generate():
        # Loop screenrecord segments so the HTTP response stays open indefinitely.
        # Each segment runs for up to time_limit_value seconds (max 180 s, the
        # Android hard limit).  When one segment ends we immediately start the next
        # one, keeping the byte stream continuous from the bridge's perspective.
        # The brief pause (~3-7 s for MediaCodec re-init) during the restart
        # appears as a momentary video freeze rather than a session reconnection.
        consecutive_failures = 0
        while consecutive_failures < SCREENRECORD_MAX_CONSECUTIVE_FAILURES:
            proc = adb_popen(
                "exec-out",
                "screenrecord",
                "--output-format=h264",
                "--bit-rate",
                str(bit_rate_value),
                "--time-limit",
                str(time_limit_value),
                "-",
            )
            delivered = False
            stderr_chunks = []
            stream_queue = queue.Queue()

            def pump_stream(fileobj, stream_name):
                try:
                    while True:
                        chunk = os.read(fileobj.fileno(), 64 * 1024)
                        stream_queue.put((stream_name, chunk))
                        if not chunk:
                            break
                finally:
                    fileobj.close()

            if proc.stdout:
                threading.Thread(
                    target=pump_stream,
                    args=(proc.stdout, "stdout"),
                    daemon=True,
                ).start()
            if proc.stderr:
                threading.Thread(
                    target=pump_stream,
                    args=(proc.stderr, "stderr"),
                    daemon=True,
                ).start()

            open_streams = sum(1 for stream in (proc.stdout, proc.stderr) if stream)
            try:
                while open_streams > 0:
                    try:
                        stream_name, chunk = stream_queue.get(timeout=1)
                    except queue.Empty:
                        if proc.poll() is not None:
                            break
                        continue

                    if not chunk:
                        open_streams -= 1
                        continue

                    if stream_name == "stdout":
                        delivered = True
                        consecutive_failures = 0
                        yield chunk
                    else:
                        stderr_chunks.append(chunk)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                if proc.stdout:
                    proc.stdout.close()
                if proc.stderr:
                    proc.stderr.close()

            if not delivered:
                # screenrecord exited immediately without producing any data;
                # treat as a transient error and back off briefly before retrying.
                consecutive_failures += 1
                stderr_text = b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()
                if stderr_text:
                    app.logger.warning("screenrecord exited without data: %s", stderr_text)
                time.sleep(SCREENRECORD_RETRY_DELAY_SECONDS)
            # Normal exit (time limit reached): loop immediately.

    return Response(
        stream_with_context(generate()),
        mimetype="video/h264",
        headers={"Cache-Control": "no-store"},
        direct_passthrough=True,
    )


@app.get("/device-info")
def device_info():
    try:
        ensure_initial_device_profile_applied()
        size = get_screen_size()
        abi_error = None
        try:
            abis = get_device_supported_abis()
        except Exception as exc:
            abis = []
            abi_error = str(exc)
        payload = {
            "ok": True,
            "screen": size,
            "target": ADB_TARGET,
            "abis": abis,
            "device_profile": device_profile_payload(),
            "device_profiles": [device_profile_payload(profile_id) for profile_id in DEVICE_PROFILES],
        }
        if abi_error:
            payload["abi_error"] = abi_error
        return jsonify(payload)
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500


@app.post("/reboot")
def reboot():
    try:
        out = adb("reboot")
        return jsonify({"ok": True, "message": out or "Rebooting..."})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.get("/logcat")
def logcat():
    try:
        limit = max(1, min(500, int(request.args.get("limit", "100"))))
    except ValueError:
        limit = 100

    text_filter = request.args.get("filter", "").strip()
    filter_mode = request.args.get("filter_mode", "include").strip().lower()
    errors_only = request.args.get("errors_only", "0") in {"1", "true", "yes", "on"}
    include_crash = request.args.get("include_crash", "1") in {"1", "true", "yes", "on"}
    fatal_only = request.args.get("fatal_only", "0") in {"1", "true", "yes", "on"}

    try:
        capture_count = min(2000, max(limit * 5, 200))
        logcat_args = ["logcat", "-d", "-t", str(capture_count), "-v", "time"]
        if errors_only:
            logcat_args.extend(["*:E"])

        combined_lines = [line for line in adb(*logcat_args, timeout=20).splitlines() if line.strip()]

        # The crash buffer keeps Java/Kotlin fatal exception stacks even when
        # the main buffer is noisy and the interesting lines scroll out.
        if include_crash:
            crash_lines = [
                line
                for line in adb(
                    "logcat",
                    "-d",
                    "-t",
                    str(capture_count),
                    "-b",
                    "crash",
                    "-v",
                    "time",
                    timeout=20,
                ).splitlines()
                if line.strip()
            ]
            if crash_lines:
                combined_lines.append("--------- crash buffer ---------")
                combined_lines.extend(crash_lines)

        if fatal_only:
            fatal_timestamps = set()
            for line in combined_lines:
                if "FATAL EXCEPTION" in line:
                    fatal_timestamps.add(line[:18])

            if fatal_timestamps:
                combined_lines = [line for line in combined_lines if line[:18] in fatal_timestamps]
            else:
                combined_lines = []

        if text_filter:
            include_matches = filter_mode != "exclude"
            combined_lines = [
                line
                for line in combined_lines
                if log_line_matches_filter(line, text_filter) == include_matches
            ]

        return jsonify({"ok": True, "entries": combined_lines[-limit:]})
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500
