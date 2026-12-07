# -*- coding: utf-8 -*-
"""温故 ReviewGen — upload a PPT/PDF, get an exam-oriented review outline."""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

from flask import (
    Flask, abort, flash, redirect, render_template, request, send_file, send_from_directory,
    session, url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix

from exporter import to_docx, to_markdown
from generator import generate_from_file, normalize_options
from prompt_builder import (
    AI_MODELS, build_prompt, normalize_options as normalize_prompt_options, option_groups,
)

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("DATA_DIR", str(ROOT / "data"))).expanduser().resolve()
UPLOADS = DATA / "uploads"
EXPORTS = DATA / "exports"
MEDIA = DATA / "media"
COMMUNITY_FILES = DATA / "community" / "files"
DB_PATH = DATA / "app.db"
DEMO_JSON = DATA / "demo.json"
SAMPLE_PPTX = ROOT / "sample" / "电工电子测量实验_样例课件.pptx"

for folder in (DATA, UPLOADS, EXPORTS, MEDIA, COMMUNITY_FILES):
    folder.mkdir(parents=True, exist_ok=True)

OPTION_LABELS = {
    "coverage": {"full": "完整版", "brief": "精简版"},
    "depth": {"normal": "普通", "deep": "深度"},
    "layout": {"compact": "紧凑", "loose": "松散"},
    "color": {"color": "彩色", "bw": "黑白"},
    "media": {"text": "纯文本", "rich": "图文并茂"},
}


def _load_secret() -> str:
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    path = DATA / "secret_key"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    value = secrets.token_hex(32)
    path.write_text(value, encoding="utf-8")
    return value


app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
app.config.update(
    SECRET_KEY=_load_secret(),
    MAX_CONTENT_LENGTH=80 * 1024 * 1024,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",
    UPLOAD_FOLDER=str(UPLOADS),
)
ALLOWED = {".pptx", ".pdf"}


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                original_name TEXT NOT NULL,
                stored_name TEXT NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'done',
                error TEXT,
                result_json TEXT,
                options_json TEXT,
                prompt_text TEXT,
                prompt_options_json TEXT,
                prompt_created_at TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS posts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL,
                doc_id INTEGER,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                tags TEXT NOT NULL DEFAULT '',
                result_json TEXT NOT NULL,
                file_name TEXT,
                original_name TEXT,
                allow_download INTEGER NOT NULL DEFAULT 0,
                is_public INTEGER NOT NULL DEFAULT 1,
                views INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(doc_id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS comments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                post_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                body TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(post_id) REFERENCES posts(id),
                FOREIGN KEY(user_id) REFERENCES users(id)
            );
            CREATE INDEX IF NOT EXISTS idx_posts_public ON posts(is_public, created_at);
            CREATE INDEX IF NOT EXISTS idx_comments_post ON comments(post_id, created_at);
            """
        )
        cols = [row[1] for row in conn.execute("PRAGMA table_info(documents)")]
        if "options_json" not in cols:
            conn.execute("ALTER TABLE documents ADD COLUMN options_json TEXT")
        for column in ("prompt_text", "prompt_options_json", "prompt_created_at"):
            if column not in cols:
                conn.execute(f"ALTER TABLE documents ADD COLUMN {column} TEXT")


def ensure_demo() -> None:
    if DEMO_JSON.exists():
        return
    demo = None
    if SAMPLE_PPTX.exists():
        try:
            demo = generate_from_file(str(SAMPLE_PPTX))
            demo["title"] = "电工电子测量实验 · 样例复习知识点"
            demo["meta"]["source"] = "电工电子测量实验_样例课件.pptx"
        except Exception:
            demo = None
    if demo is None:
        demo = {
            "title": "示例课件复习知识点",
            "meta": {"source": "示例", "kind": "pptx", "pages": 0, "sections": 1,
                     "points": 3, "terms": 1, "formulas": 1},
            "overview": "上传 PPT 后，系统会自动提取章节、要点、术语和公式。",
            "sections": [{"title": "示例章节", "slides": [{"title": "示例", "points": ["这是一个示例要点。"]}], "points": ["这是一个示例要点。"]}],
            "terms": [["示例术语", "示例解释"]],
            "formulas": [["U=IR", ""]],
            "tips": ["示例提醒"],
            "engine": "local",
        }
    DEMO_JSON.write_text(json.dumps(demo, ensure_ascii=False, indent=1), encoding="utf-8")


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    with db() as conn:
        return conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()


def login_required(view):
    def wrapped(*args, **kwargs):
        if not current_user():
            flash("请先登录后再继续。", "info")
            return redirect(url_for("login", next=request.path))
        return view(*args, **kwargs)
    wrapped.__name__ = view.__name__
    return wrapped


def csrf_token() -> str:
    token = session.get("_csrf")
    if not token:
        token = secrets.token_hex(16)
        session["_csrf"] = token
    return token


def check_csrf() -> None:
    token = request.form.get("_csrf") or request.headers.get("X-CSRF-Token")
    if not token or token != session.get("_csrf"):
        abort(400, "表单已过期，请刷新页面后重试。")


def get_doc(doc_id: int):
    user = current_user()
    if not user:
        return None
    with db() as conn:
        return conn.execute(
            "SELECT * FROM documents WHERE id=? AND user_id=?", (doc_id, user["id"])
        ).fetchone()


def doc_result(doc) -> dict | None:
    if not doc or not doc["result_json"]:
        return None
    try:
        return json.loads(doc["result_json"])
    except json.JSONDecodeError:
        return None


def get_post(post_id: int, include_hidden: bool = False):
    sql = (
        "SELECT p.*, u.username, "
        "(SELECT COUNT(*) FROM comments c WHERE c.post_id=p.id) AS comment_count "
        "FROM posts p JOIN users u ON u.id=p.user_id WHERE p.id=?"
    )
    params = [post_id]
    if not include_hidden:
        sql += " AND p.is_public=1"
    with db() as conn:
        return conn.execute(sql, params).fetchone()


def get_post_by_doc(doc_id: int, user_id: int):
    with db() as conn:
        return conn.execute(
            "SELECT * FROM posts WHERE doc_id=? AND user_id=?", (doc_id, user_id)
        ).fetchone()


def parse_tags(raw: str, result: dict | None = None) -> list[str]:
    tags = []
    for part in re.split(r"[,，;；\s]+", raw or ""):
        tag = part.strip()[:12]
        if tag and tag not in tags:
            tags.append(tag)
        if len(tags) >= 5:
            break
    if not tags and result:
        for section in result.get("sections", [])[:3]:
            tag = (section.get("title") or "").strip()[:12]
            if tag and tag not in tags:
                tags.append(tag)
    return tags[:5]


def enrich_post(row) -> dict:
    post = dict(row)
    try:
        post["result"] = json.loads(post.get("result_json") or "{}")
    except json.JSONDecodeError:
        post["result"] = {}
    post["tags_list"] = [t for t in (post.get("tags") or "").split(",") if t]
    overview = post["result"].get("overview", "")
    post["excerpt"] = overview[:120] + ("…" if len(overview) > 120 else "")
    return post


init_db()
ensure_demo()

app.jinja_env.globals["csrf_token"] = csrf_token
app.jinja_env.globals["current_user"] = current_user
app.jinja_env.globals["option_labels"] = OPTION_LABELS


@app.template_filter("dt")
def dt_filter(value: str) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return value or ""


@app.context_processor
def inject_globals():
    return {"site_name": "温故 ReviewGen", "now_year": datetime.now().year}


@app.get("/healthz")
def healthz():
    return {"status": "ok", "service": "reviewgen"}


@app.route("/")
def index():
    with db() as conn:
        rows = conn.execute(
            "SELECT p.*, u.username, (SELECT COUNT(*) FROM comments c WHERE c.post_id=p.id) AS comment_count "
            "FROM posts p JOIN users u ON u.id=p.user_id WHERE p.is_public=1 "
            "ORDER BY p.created_at DESC LIMIT 3"
        ).fetchall()
    latest_posts = [enrich_post(r) for r in rows]
    return render_template("index.html", latest_posts=latest_posts)


@app.route("/community")
def community():
    q = (request.args.get("q") or "").strip()[:60]
    tag = (request.args.get("tag") or "").strip()[:12]
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        page = 1
    per_page = 8
    where = ["p.is_public=1"]
    params = []
    if q:
        where.append("(p.title LIKE ? OR p.description LIKE ? OR p.tags LIKE ?)")
        params += [f"%{q}%"] * 3
    if tag:
        where.append("p.tags LIKE ?")
        params.append(f"%{tag}%")
    clause = " AND ".join(where)
    with db() as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM posts p WHERE {clause}", params).fetchone()[0]
        rows = conn.execute(
            "SELECT p.*, u.username, (SELECT COUNT(*) FROM comments c WHERE c.post_id=p.id) AS comment_count "
            f"FROM posts p JOIN users u ON u.id=p.user_id WHERE {clause} "
            "ORDER BY p.created_at DESC LIMIT ? OFFSET ?",
            params + [per_page, (page - 1) * per_page],
        ).fetchall()
        tag_rows = conn.execute(
            "SELECT tags FROM posts WHERE is_public=1 AND tags!=''"
        ).fetchall()
    posts = [enrich_post(r) for r in rows]
    tag_counts = {}
    for row in tag_rows:
        for item in (row["tags"] or "").split(","):
            if item:
                tag_counts[item] = tag_counts.get(item, 0) + 1
    hot_tags = sorted(tag_counts.items(), key=lambda x: (-x[1], x[0]))[:12]
    total_pages = max(1, (total + per_page - 1) // per_page)
    return render_template(
        "community.html", posts=posts, q=q, tag=tag, page=page,
        total=total, total_pages=total_pages, hot_tags=hot_tags,
    )


@app.route("/community/<int:post_id>")
def community_post(post_id: int):
    post = get_post(post_id)
    if not post:
        abort(404)
    with db() as conn:
        conn.execute("UPDATE posts SET views=views+1 WHERE id=?", (post_id,))
        comments = conn.execute(
            "SELECT c.*, u.username FROM comments c JOIN users u ON u.id=c.user_id "
            "WHERE c.post_id=? ORDER BY c.created_at ASC, c.id ASC",
            (post_id,),
        ).fetchall()
    post = get_post(post_id)
    return render_template("community_post.html", post=enrich_post(post), comments=comments)


@app.route("/community/<int:post_id>/download")
def community_download(post_id: int):
    post = get_post(post_id)
    if not post or not post["allow_download"] or not post["file_name"]:
        abort(404)
    path = COMMUNITY_FILES / post["file_name"]
    if not path.exists():
        abort(404)
    name = post["original_name"] or "课件.pptx"
    return send_file(path, as_attachment=True, download_name=name)


@app.route("/community/media/<int:post_id>/<path:filename>")
def community_media(post_id: int, filename: str):
    post = get_post(post_id)
    if not post:
        abort(404)
    try:
        result = json.loads(post["result_json"])
    except json.JSONDecodeError:
        abort(404)
    key = (result.get("meta") or {}).get("media_key", "")
    if not re.fullmatch(r"[a-f0-9]{32}", key or ""):
        abort(404)
    allowed = {
        img.get("file")
        for section in result.get("sections", [])
        for slide in section.get("slides", [])
        for img in slide.get("images", [])
    }
    if filename not in allowed:
        abort(404)
    return send_from_directory(MEDIA / key, Path(filename).name)


@app.route("/doc/<int:doc_id>/publish", methods=["POST"])
@login_required
def publish_doc(doc_id: int):
    check_csrf()
    doc = get_doc(doc_id)
    result = doc_result(doc)
    if not doc or not result:
        abort(404)
    title = (request.form.get("title") or result.get("title") or "未命名复习资料").strip()[:80]
    description = (request.form.get("description") or "").strip()[:500]
    tags = parse_tags(request.form.get("tags") or "", result)
    allow_download = 1 if request.form.get("allow_download") else 0
    now = datetime.now().isoformat(timespec="seconds")

    existing = get_post_by_doc(doc_id, current_user()["id"])
    file_name = existing["file_name"] if existing else None
    if not file_name or not (COMMUNITY_FILES / file_name).exists():
        suffix = Path(doc["stored_name"]).suffix
        file_name = f"{uuid.uuid4().hex}{suffix}"
        src = UPLOADS / doc["stored_name"]
        if src.exists():
            shutil.copy2(src, COMMUNITY_FILES / file_name)
        else:
            file_name = None

    with db() as conn:
        if existing:
            conn.execute(
                "UPDATE posts SET title=?, description=?, tags=?, result_json=?, file_name=?, "
                "original_name=?, allow_download=?, is_public=1, updated_at=? WHERE id=?",
                (title, description, ",".join(tags), json.dumps(result, ensure_ascii=False),
                 file_name, doc["original_name"], allow_download, now, existing["id"]),
            )
            post_id = existing["id"]
        else:
            cur = conn.execute(
                "INSERT INTO posts(user_id, doc_id, title, description, tags, result_json, file_name, "
                "original_name, allow_download, is_public, views, created_at, updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,1,0,?,?)",
                (current_user()["id"], doc_id, title, description, ",".join(tags),
                 json.dumps(result, ensure_ascii=False), file_name, doc["original_name"],
                 allow_download, now, now),
            )
            post_id = cur.lastrowid
    flash("已发布到公共社区。", "success")
    return redirect(url_for("community_post", post_id=post_id))


@app.route("/doc/<int:doc_id>/unpublish", methods=["POST"])
@login_required
def unpublish_doc(doc_id: int):
    check_csrf()
    doc = get_doc(doc_id)
    if not doc:
        abort(404)
    post = get_post_by_doc(doc_id, current_user()["id"])
    if not post:
        abort(404)
    with db() as conn:
        conn.execute("UPDATE posts SET is_public=0, updated_at=? WHERE id=?",
                     (datetime.now().isoformat(timespec="seconds"), post["id"]))
    flash("已从社区撤回。", "info")
    return redirect(url_for("document", doc_id=doc_id))


@app.route("/community/<int:post_id>/delete", methods=["POST"])
@login_required
def delete_post(post_id: int):
    check_csrf()
    post = get_post(post_id, include_hidden=True)
    if not post or post["user_id"] != current_user()["id"]:
        abort(404)
    if post["file_name"]:
        try:
            (COMMUNITY_FILES / post["file_name"]).unlink(missing_ok=True)
        except OSError:
            pass
    with db() as conn:
        conn.execute("DELETE FROM comments WHERE post_id=?", (post_id,))
        conn.execute("DELETE FROM posts WHERE id=?", (post_id,))
    flash("社区帖子已删除。", "info")
    return redirect(url_for("community"))


@app.route("/community/<int:post_id>/comment", methods=["POST"])
@login_required
def add_comment(post_id: int):
    check_csrf()
    post = get_post(post_id)
    if not post:
        abort(404)
    body = (request.form.get("body") or "").strip()[:500]
    if not body:
        flash("评论不能为空。", "error")
    else:
        with db() as conn:
            conn.execute(
                "INSERT INTO comments(post_id, user_id, body, created_at) VALUES(?,?,?,?)",
                (post_id, current_user()["id"], body, datetime.now().isoformat(timespec="seconds")),
            )
    return redirect(url_for("community_post", post_id=post_id) + "#comments")


@app.route("/community/comment/<int:comment_id>/delete", methods=["POST"])
@login_required
def delete_comment(comment_id: int):
    check_csrf()
    with db() as conn:
        comment = conn.execute(
            "SELECT c.*, p.user_id AS post_owner FROM comments c JOIN posts p ON p.id=c.post_id WHERE c.id=?",
            (comment_id,),
        ).fetchone()
    if not comment:
        abort(404)
    user = current_user()
    if comment["user_id"] != user["id"] and comment["post_owner"] != user["id"]:
        abort(404)
    with db() as conn:
        conn.execute("DELETE FROM comments WHERE id=?", (comment_id,))
    return redirect(url_for("community_post", post_id=comment["post_id"]) + "#comments")


@app.route("/demo")
def demo():
    data = json.loads(DEMO_JSON.read_text(encoding="utf-8"))
    return render_template("result.html", doc=None, result=data, demo=True, post=None)


@app.route("/demo/download.docx")
def demo_docx():
    data = json.loads(DEMO_JSON.read_text(encoding="utf-8"))
    path = EXPORTS / "demo.docx"
    if not path.exists() or path.stat().st_mtime < DEMO_JSON.stat().st_mtime:
        to_docx(data, path)
    return send_file(path, as_attachment=True, download_name="样例_复习知识点.docx")


@app.route("/demo/download.md")
def demo_md():
    data = json.loads(DEMO_JSON.read_text(encoding="utf-8"))
    text = to_markdown(data)
    return send_file(
        __import__("io").BytesIO(text.encode("utf-8")),
        as_attachment=True,
        download_name="样例_复习知识点.md",
        mimetype="text/markdown; charset=utf-8",
    )


@app.route("/sample.pptx")
def sample_pptx():
    if not SAMPLE_PPTX.exists():
        abort(404)
    return send_file(SAMPLE_PPTX, as_attachment=True, download_name="电工电子测量实验_样例课件.pptx")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        check_csrf()
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm") or ""
        if not re.fullmatch(r"[\w\u4e00-\u9fa5]{3,24}", username):
            flash("用户名需为 3~24 位字母、数字、下划线或中文。", "error")
        elif len(password) < 6:
            flash("密码至少 6 位。", "error")
        elif password != confirm:
            flash("两次输入的密码不一致。", "error")
        else:
            try:
                with db() as conn:
                    conn.execute(
                        "INSERT INTO users(username, password_hash, created_at) VALUES(?,?,?)",
                        (username, generate_password_hash(password), datetime.now().isoformat(timespec="seconds")),
                    )
                    uid = conn.execute("SELECT id FROM users WHERE username=?", (username,)).fetchone()["id"]
                session["user_id"] = uid
                flash("注册成功，开始上传第一份课件吧。", "success")
                return redirect(url_for("dashboard"))
            except sqlite3.IntegrityError:
                flash("这个用户名已经被注册了。", "error")
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        check_csrf()
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        with db() as conn:
            user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            flash("登录成功。", "success")
            nxt = request.args.get("next") or url_for("dashboard")
            if not nxt.startswith("/") or nxt.startswith("//"):
                nxt = url_for("dashboard")
            return redirect(nxt)
        flash("用户名或密码不正确。", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    check_csrf()
    session.clear()
    flash("已退出登录。", "info")
    return redirect(url_for("index"))


@app.route("/dashboard")
@login_required
def dashboard():
    user = current_user()
    with db() as conn:
        docs = conn.execute(
            "SELECT * FROM documents WHERE user_id=? ORDER BY id DESC", (user["id"],)
        ).fetchall()
        published = {row["doc_id"] for row in conn.execute(
            "SELECT doc_id FROM posts WHERE user_id=? AND is_public=1", (user["id"],)
        ).fetchall()}
    total_points = 0
    items = []
    for d in docs:
        r = doc_result(d)
        points = int(r.get("meta", {}).get("points", 0)) if r else 0
        total_points += points
        items.append({"doc": d, "result": r, "points": points, "published": d["id"] in published})
    return render_template("dashboard.html", items=items, total_points=total_points)


@app.route("/upload", methods=["POST"])
@login_required
def upload():
    check_csrf()
    file = request.files.get("file")
    if not file or not file.filename:
        flash("请选择要上传的 PPT 或 PDF 文件。", "error")
        return redirect(url_for("dashboard"))

    suffix = Path(file.filename).suffix.lower()
    if suffix not in ALLOWED:
        flash("只支持 .pptx 和 .pdf。老版 .ppt 请先用 PowerPoint 另存为 .pptx。", "error")
        return redirect(url_for("dashboard"))

    original = Path(file.filename).name[:180]
    stored = f"{uuid.uuid4().hex}{suffix}"
    target = UPLOADS / stored
    file.save(target)

    options = normalize_options({key: request.form.get(key) for key in OPTION_LABELS})
    media_key = Path(stored).stem
    media_dir = MEDIA / media_key
    media_dir.mkdir(parents=True, exist_ok=True)

    user = current_user()
    status, error, result = "done", None, None
    try:
        result = generate_from_file(
            str(target),
            title=Path(original).stem,
            options=options,
            media_dir=str(media_dir),
        )
        result["meta"]["source"] = original
        title = result["title"]
    except Exception as exc:  # keep the error readable for the user
        status, error = "error", f"解析失败：{exc}"
        title = Path(original).stem or "未命名课件"
        result = None
        shutil.rmtree(media_dir, ignore_errors=True)

    with db() as conn:
        cur = conn.execute(
            "INSERT INTO documents(user_id, original_name, stored_name, title, status, error, result_json, options_json, created_at)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (
                user["id"], original, stored, title, status, error,
                json.dumps(result, ensure_ascii=False) if result else None,
                json.dumps(options, ensure_ascii=False),
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        doc_id = cur.lastrowid

    if status == "error":
        flash(error, "error")
    else:
        flash("解析完成，已生成复习知识点。", "success")
    return redirect(url_for("document", doc_id=doc_id))


@app.route("/doc/<int:doc_id>")
@login_required
def document(doc_id: int):
    doc = get_doc(doc_id)
    if not doc:
        abort(404)
    post = get_post_by_doc(doc_id, current_user()["id"]) if doc_result(doc) else None
    return render_template("result.html", doc=doc, result=doc_result(doc), demo=False, post=post)


@app.route("/doc/<int:doc_id>/prompt", methods=["GET", "POST"])
@login_required
def prompt_builder(doc_id: int):
    doc = get_doc(doc_id)
    result = doc_result(doc)
    if not doc or not result:
        abort(404)

    saved_options = {}
    if doc["prompt_options_json"]:
        try:
            saved_options = json.loads(doc["prompt_options_json"])
        except json.JSONDecodeError:
            saved_options = {}

    if request.method == "POST":
        check_csrf()
        options = normalize_prompt_options(request.form)
        text = build_prompt(result, options)
        with db() as conn:
            conn.execute(
                "UPDATE documents SET prompt_text=?, prompt_options_json=?, prompt_created_at=? WHERE id=?",
                (text, json.dumps(options, ensure_ascii=False),
                 datetime.now().isoformat(timespec="seconds"), doc_id),
            )
        flash("提示词已生成，可以复制到喜欢的大模型里使用。", "success")
        return redirect(url_for("prompt_builder", doc_id=doc_id))

    options = normalize_prompt_options(saved_options)
    prompt = doc["prompt_text"] or ""
    return render_template(
        "prompt.html", doc=doc, result=result, groups=option_groups(),
        models=AI_MODELS, options=options, prompt=prompt,
    )


@app.route("/doc/<int:doc_id>/prompt.txt")
@login_required
def prompt_txt(doc_id: int):
    doc = get_doc(doc_id)
    if not doc or not doc["prompt_text"]:
        abort(404)
    data = doc["prompt_text"].encode("utf-8")
    return send_file(
        __import__("io").BytesIO(data), as_attachment=True,
        download_name="复习知识点提示词.txt", mimetype="text/plain; charset=utf-8",
    )


@app.route("/doc/<int:doc_id>/download.docx")
@login_required
def download_docx(doc_id: int):
    doc = get_doc(doc_id)
    if not doc:
        abort(404)
    result = doc_result(doc)
    if not result:
        abort(404)
    path = EXPORTS / f"doc_{doc_id}.docx"
    if not path.exists():
        to_docx(result, path, media_root=MEDIA)
    name = re.sub(r'[\\/:*?"<>|]', "_", result.get("title") or "复习知识点")
    return send_file(path, as_attachment=True, download_name=f"{name}_复习知识点.docx")


@app.route("/media/<key>/<path:filename>")
@login_required
def media_file(key: str, filename: str):
    user = current_user()
    if not re.fullmatch(r"[a-f0-9]{32}", key or ""):
        abort(404)
    with db() as conn:
        row = conn.execute(
            "SELECT 1 FROM documents WHERE stored_name LIKE ? AND user_id=?",
            (f"{key}.%", user["id"]),
        ).fetchone()
    if not row:
        abort(404)
    safe_name = Path(filename).name
    return send_from_directory(MEDIA / key, safe_name)


@app.route("/doc/<int:doc_id>/download.md")
@login_required
def download_md(doc_id: int):
    doc = get_doc(doc_id)
    if not doc:
        abort(404)
    result = doc_result(doc)
    if not result:
        abort(404)
    text = to_markdown(result)
    return send_file(
        __import__("io").BytesIO(text.encode("utf-8")),
        as_attachment=True,
        download_name=f"{result.get('title', '复习知识点')}.md",
        mimetype="text/markdown; charset=utf-8",
    )


@app.route("/doc/<int:doc_id>/delete", methods=["POST"])
@login_required
def delete_doc(doc_id: int):
    check_csrf()
    doc = get_doc(doc_id)
    if not doc:
        abort(404)
    for path in (UPLOADS / doc["stored_name"], EXPORTS / f"doc_{doc_id}.docx"):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    with db() as conn:
        shared = conn.execute("SELECT 1 FROM posts WHERE doc_id=?", (doc_id,)).fetchone()
    if not shared:
        shutil.rmtree(MEDIA / Path(doc["stored_name"]).stem, ignore_errors=True)
    with db() as conn:
        conn.execute("DELETE FROM documents WHERE id=? AND user_id=?", (doc_id, current_user()["id"]))
    flash("已删除这份资料。", "info")
    return redirect(url_for("dashboard"))


@app.errorhandler(400)
def bad_request(err):
    return render_template("error.html", code=400, message=getattr(err, "description", "请求无效")), 400


@app.errorhandler(404)
def not_found(err):
    return render_template("error.html", code=404, message="没有找到这个页面或资料。"), 404


@app.errorhandler(413)
def too_large(err):
    return render_template("error.html", code=413, message="文件太大了，请上传 80 MB 以内的课件。"), 413


@app.errorhandler(500)
def server_error(err):
    return render_template("error.html", code=500, message="服务器处理时出了问题，请稍后再试。"), 500


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8765")),
        debug=False,
    )
