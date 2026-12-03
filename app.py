from flask import Flask, render_template, request, redirect, url_for, send_file, abort, Response
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from config import Config

import hashlib
import logging
import mimetypes
import os
import re
import socket
import subprocess
import sys
import warnings

import imageio_ffmpeg


# -------------------- Настройка приложения --------------------

logging.getLogger("werkzeug").disabled = True
warnings.filterwarnings("ignore")

app = Flask(__name__)
app.config.from_object(Config)
app.logger.disabled = True

IMAGE_EXTS = {
    ".jpg", ".jpeg", ".png", ".gif", ".webp",
    ".bmp", ".tiff", ".tif", ".ico", ".svg"
}

VIDEO_EXTS = {
    ".mp4", ".mov", ".avi", ".mkv", ".webm",
    ".m4v", ".3gp", ".flv"
}

MIME_BY_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tiff": "image/tiff",
    ".tif": "image/tiff",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",

    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".m4v": "video/x-m4v",
    ".3gp": "video/3gpp",
    ".flv": "video/x-flv",
}

# Кэш создаётся рядом с app.py, а не внутри папки с пользовательскими медиа.
CACHE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".media_cache", "thumbnails")
os.makedirs(CACHE_DIR, exist_ok=True)


# -------------------- Авторизация --------------------

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"


class User(UserMixin):
    def __init__(self, user_id):
        self.id = user_id


@login_manager.user_loader
def load_user(user_id):
    return User(user_id)


# -------------------- Безопасная работа с путями --------------------

def safe_path(path):
    """Разрешает доступ только внутри BASE_PATH."""
    base = os.path.abspath(Config.BASE_PATH)
    requested = os.path.abspath(
        os.path.join(base, path.lstrip("/\\"))
    )

    try:
        if os.path.commonpath([base, requested]) != base:
            return None
    except ValueError:
        return None

    return requested


def natural_sort_key(value):
    """Сортировка: 1, 2, 3 ... 10, 11 вместо 1, 10, 11, 2."""
    return [
        int(part) if part.isdigit() else part.casefold()
        for part in re.split(r"(\d+)", value)
    ]


def media_type(file_path):
    ext = os.path.splitext(file_path)[1].lower()

    if ext in IMAGE_EXTS:
        return True, False, MIME_BY_EXT[ext]

    if ext in VIDEO_EXTS:
        return False, True, MIME_BY_EXT[ext]

    mime_type, _ = mimetypes.guess_type(file_path)

    return (
        bool(mime_type and mime_type.startswith("image/")),
        bool(mime_type and mime_type.startswith("video/")),
        mime_type or "application/octet-stream"
    )


def format_size(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.1f} {unit}"
        size /= 1024

    return f"{size:.1f} TB"


def get_file_info(file_path, relative_path):
    try:
        is_dir = os.path.isdir(file_path)
        stats = os.stat(file_path)

        if is_dir:
            is_image = False
            is_video = False
            mime_type = "inode/directory"
        else:
            is_image, is_video, mime_type = media_type(file_path)

        return {
            "name": os.path.basename(file_path),
            "path": relative_path.replace("\\", "/"),
            "is_dir": is_dir,
            "size": 0 if is_dir else stats.st_size,
            "modified": stats.st_mtime,
            "size_str": "" if is_dir else format_size(stats.st_size),
            "is_image": is_image,
            "is_video": is_video,
            "is_media": is_image or is_video,
            "mime_type": mime_type,
        }

    except OSError:
        return None


# -------------------- Сортировка --------------------

def sorted_items(items, sort_by, order):
    folders = [item for item in items if item["is_dir"]]
    files = [item for item in items if not item["is_dir"]]

    if sort_by == "size":
        key = lambda item: (
            item["size"],
            natural_sort_key(item["name"])
        )

    elif sort_by == "type":
        key = lambda item: (
            item["mime_type"],
            natural_sort_key(item["name"])
        )

    else:
        key = lambda item: natural_sort_key(item["name"])

    reverse = order == "desc"

    # Папки остаются первыми независимо от направления сортировки.
    folders.sort(
        key=lambda item: natural_sort_key(item["name"]),
        reverse=reverse
    )

    files.sort(key=key, reverse=reverse)

    return folders + files


# -------------------- Видео-стриминг --------------------

def generate_stream(file_path, start, length):
    with open(file_path, "rb") as file:
        file.seek(start)
        remaining = length

        while remaining > 0:
            data = file.read(min(1024 * 1024, remaining))

            if not data:
                break

            remaining -= len(data)
            yield data


def send_media(file_path, mime_type):
    """Отдаёт видео с поддержкой HTTP Range."""
    file_size = os.path.getsize(file_path)
    range_header = request.headers.get("Range")

    if not range_header:
        response = send_file(
            file_path,
            mimetype=mime_type,
            conditional=True
        )
        response.headers["Accept-Ranges"] = "bytes"
        return response

    match = re.match(r"bytes=(\d*)-(\d*)", range_header)

    if not match:
        return send_file(
            file_path,
            mimetype=mime_type,
            conditional=True
        )

    start_string, end_string = match.groups()

    if not start_string:
        length = int(end_string)
        start = max(file_size - length, 0)
        end = file_size - 1
    else:
        start = int(start_string)
        end = int(end_string) if end_string else file_size - 1

    if start >= file_size or start > end:
        return Response(
            status=416,
            headers={"Content-Range": f"bytes */{file_size}"}
        )

    end = min(end, file_size - 1)
    length = end - start + 1

    response = Response(
        generate_stream(file_path, start, length),
        status=206,
        mimetype=mime_type,
        direct_passthrough=True
    )

    response.headers["Content-Range"] = (
        f"bytes {start}-{end}/{file_size}"
    )
    response.headers["Accept-Ranges"] = "bytes"
    response.headers["Content-Length"] = str(length)

    return response


# -------------------- Настоящие превью видео --------------------

def video_thumbnail_path(file_path):
    """
    Имя кэша зависит от абсолютного пути, размера и даты изменения.
    Если видео заменили — будет автоматически создано новое превью.
    """
    stat = os.stat(file_path)

    identity = (
        f"{os.path.abspath(file_path)}|"
        f"{stat.st_size}|"
        f"{stat.st_mtime_ns}"
    )

    file_hash = hashlib.sha1(
        identity.encode("utf-8", errors="ignore")
    ).hexdigest()

    return os.path.join(CACHE_DIR, f"{file_hash}.jpg")


def create_video_thumbnail(file_path):
    """
    Извлекает кадр из видео через bundled FFmpeg из imageio-ffmpeg.
    Размер ограничен шириной 480px, чтобы кэш был компактным.
    """
    thumbnail = video_thumbnail_path(file_path)

    if os.path.exists(thumbnail):
        return thumbnail

    temporary = thumbnail + ".tmp.jpg"

    try:
        ffmpeg = imageio_ffmpeg.get_ffmpeg_exe()

        # 1 секунда — обычно уже не чёрный первый кадр.
        # Для очень коротких роликов FFmpeg сам попробует доступный кадр.
        command = [
            ffmpeg,
            "-y",
            "-ss", "1",
            "-i", file_path,
            "-frames:v", "1",
            "-vf", "scale='min(480,iw)':-2",
            "-q:v", "4",
            temporary
        ]

        result = subprocess.run(
            command,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )

        if result.returncode == 0 and os.path.exists(temporary):
            os.replace(temporary, thumbnail)
            return thumbnail

    except Exception:
        pass

    finally:
        if os.path.exists(temporary):
            try:
                os.remove(temporary)
            except OSError:
                pass

    return None


# -------------------- Сеть --------------------

def get_local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            return sock.getsockname()[0]
    except OSError:
        return "127.0.0.1"


def find_free_port(start_port, end_port):
    for port in range(start_port, end_port + 1):
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                if sock.connect_ex(("127.0.0.1", port)) != 0:
                    return port
        except OSError:
            continue

    return None


# -------------------- Маршруты --------------------

@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("browse", path=""))

    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        password = request.form.get("password", "")

        if password == Config.PASSWORD:
            login_user(User("user"))
            return redirect(url_for("browse", path=""))

        return render_template(
            "login.html",
            error="Неверный пароль"
        )

    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for("login"))


@app.route("/browse/")
@app.route("/browse/<path:path>")
@login_required
def browse(path=""):
    full_path = safe_path(path)

    if full_path is None or not os.path.exists(full_path):
        abort(404)

    # Открытие конкретного медиафайла.
    if os.path.isfile(full_path):
        is_image, is_video, mime_type = media_type(full_path)

        if is_video:
            return send_media(full_path, mime_type)

        return send_file(
            full_path,
            mimetype=mime_type,
            conditional=True
        )

    items = []

    try:
        for name in os.listdir(full_path):
            item_path = os.path.join(full_path, name)

            relative_path = os.path.relpath(
                item_path,
                Config.BASE_PATH
            )

            info = get_file_info(item_path, relative_path)

            if info:
                items.append(info)

    except PermissionError:
        abort(403)

    sort_by = request.args.get("sort", "name")
    order = request.args.get("order", "asc")

    if sort_by not in ("name", "size", "type"):
        sort_by = "name"

    if order not in ("asc", "desc"):
        order = "asc"

    items = sorted_items(items, sort_by, order)

    current_path = path.replace("\\", "/")

    parent_path = (
        "/".join(current_path.split("/")[:-1])
        if current_path else ""
    )

    return render_template(
        "index.html",
        items=items,
        current_path=current_path,
        parent_path=parent_path,
        base_name=os.path.basename(Config.BASE_PATH)
    )


@app.route("/thumbnail/<path:path>")
@login_required
def thumbnail(path):
    """
    Фото отдаётся напрямую.
    Для видео создаётся и кэшируется настоящий JPG thumbnail.
    """
    full_path = safe_path(path)

    if full_path is None or not os.path.isfile(full_path):
        abort(404)

    is_image, is_video, mime_type = media_type(full_path)

    if is_image:
        return send_file(
            full_path,
            mimetype=mime_type,
            conditional=True
        )

    if is_video:
        preview = create_video_thumbnail(full_path)

        if preview and os.path.exists(preview):
            return send_file(
                preview,
                mimetype="image/jpeg",
                conditional=True,
                max_age=3600
            )

        abort(404)

    abort(404)


# -------------------- Запуск --------------------

if __name__ == "__main__":
    managed = os.environ.get("PORT_MANAGER_MODE") == "1"
    if not managed:
        os.system("cls" if os.name == "nt" else "clear")

    if not os.path.exists(Config.BASE_PATH):
        print(f"[ERROR] Media directory not found: {Config.BASE_PATH}", file=sys.stderr)
        sys.exit(1)

    if managed:
        try:
            port = int(os.environ.get("GHOST_PORT", Config.PORT))
            if not 1 <= port <= 65535:
                raise ValueError("Port out of range")
        except ValueError:
            print("[ERROR] Invalid GHOST_PORT", file=sys.stderr)
            sys.exit(1)
        # Bind the configured port only; Flask reports an occupied port.
    else:
        port = find_free_port(Config.PORT, Config.PORT_RANGE[1])
        if port is None:
            print("[ERROR] No available port in configured range", file=sys.stderr)
            sys.exit(1)

    local_ip = get_local_ip()

    if not managed:
        # Keep the QR code for direct interactive launches.
        try:
            import qrcode

            qr = qrcode.QRCode(
                box_size=3,
                border=2
            )

            qr.add_data(f"http://{local_ip}:{port}")
            qr.make(fit=True)
            qr.print_ascii(invert=True)
        except Exception:
            pass

    # После QR — только две ссылки.
    print(f"http://localhost:{port}")
    print(f"http://{local_ip}:{port}")

    app.run(
        host=Config.HOST,
        port=port,
        debug=False,
        use_reloader=False,
        threaded=True
    )
