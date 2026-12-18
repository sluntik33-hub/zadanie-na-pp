import hashlib
import hmac
import os
import re
import secrets
from contextlib import asynccontextmanager
from html import escape

from app.ui import install_errors
from app.ui import render as page
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import ForeignKey, String, create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column
from starlette.middleware.sessions import SessionMiddleware

url = os.getenv("DATABASE_URL", "sqlite:///./notes.db")
engine = create_engine(
    url, connect_args={"check_same_thread": False} if url.startswith("sqlite") else {}
)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(50), unique=True)
    password: Mapped[str] = mapped_column(String(300))


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    title: Mapped[str] = mapped_column(String(120))
    body: Mapped[str] = mapped_column(String(10000))


@asynccontextmanager
async def lifespan(app):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="Личные заметки", lifespan=lifespan)
key = os.getenv("SECRET_KEY")
if not key:
    key = secrets.token_hex(32)
app.add_middleware(
    SessionMiddleware,
    secret_key=key,
    https_only=os.getenv("COOKIE_SECURE") == "true",
    same_site="lax",
)


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return (
        salt
        + ":"
        + hashlib.scrypt(password.encode(), salt=salt.encode(), n=16384, r=8, p=1).hex()
    )


def csrf(request, token):
    if (
        not hmac.compare_digest(
            request.session.get("csrf", "").encode("utf-8"), token.encode("utf-8")
        )
        or not token
    ):
        raise HTTPException(403, "Неверный CSRF-токен")


install_errors(app)


def identity(request):
    uid = request.session.get("uid")
    if not uid:
        raise HTTPException(401, "Сначала войдите в аккаунт")
    return uid


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    if not request.session.get("uid"):
        return page(
            request,
            '<p>Сохраняйте идеи и важные дела в одном месте.</p><a href="/login">Войти</a> · <a href="/register">Создать аккаунт</a>',
        )
    with Session(engine) as db:
        notes = db.scalars(
            select(Note)
            .where(Note.user_id == identity(request))
            .order_by(Note.id.desc())
        ).all()
        cards = "".join(
            f'<article><form method="post" action="/notes/{n.id}"><input type="hidden" name="token" value="{{csrf}}"><input aria-label="Заголовок заметки" name="title" maxlength="120" required value="{escape(n.title, quote=True)}"><textarea aria-label="Текст заметки" name="body" maxlength="10000" required>{escape(n.body)}</textarea><button>Сохранить</button></form><form method="post" action="/notes/{n.id}/delete"><input type="hidden" name="token" value="{{csrf}}"><button>Удалить</button></form></article>'
            for n in notes
        )
    return page(
        request,
        '<form method="post" action="/logout"><input type="hidden" name="token" value="{csrf}"><button>Выйти</button></form><h2>Новая заметка</h2><form method="post" action="/notes"><input type="hidden" name="token" value="{csrf}"><input aria-label="Заголовок заметки" name="title" placeholder="Заголовок" maxlength="120" required><textarea aria-label="Текст заметки" name="body" placeholder="Текст заметки" maxlength="10000" required></textarea><button>Добавить</button></form>'
        + (cards or "<p>Пока нет заметок. Создайте первую!</p>"),
    )


@app.get("/{mode}", response_class=HTMLResponse)
def auth_form(request: Request, mode: str):
    if mode not in ("login", "register"):
        raise HTTPException(404)
    return page(
        request,
        f'<h2>{"Регистрация" if mode == "register" else "Вход"}</h2><form method="post"><input type="hidden" name="token" value="{{csrf}}"><input aria-label="Логин" autocomplete="username" name="name" placeholder="Логин: латинские буквы, цифры или _" minlength="3" maxlength="50" required><input aria-label="Пароль" type="password" name="password" placeholder="Пароль (8–128 символов)" minlength="8" maxlength="128" required><button>Продолжить</button></form><a href="/">На главную</a>',
    )


@app.post("/register")
@app.post("/login")
def auth(
    request: Request,
    name: str = Form(...),
    password: str = Form(...),
    token: str = Form(...),
):
    mode = request.url.path.strip("/")
    csrf(request, token)
    if mode not in ("login", "register"):
        raise HTTPException(404)
    name = name.strip().lower()
    if (
        not re.fullmatch(r"[a-z0-9_]{3,50}", name)
        or not 8 <= len(password) <= 128
        or not password.strip()
    ):
        raise HTTPException(
            400, "Логин: 3–50 латинских букв, цифр или _, пароль: 8–128 символов"
        )
    with Session(engine) as db:
        user = db.scalar(select(User).where(User.name == name))
        if mode == "register":
            if user:
                raise HTTPException(409, "Такой аккаунт уже существует")
            user = User(name=name, password=password_hash(password))
            db.add(user)
            try:
                db.commit()
            except IntegrityError:
                raise HTTPException(409, "Такой аккаунт уже существует")
            db.refresh(user)
        elif not user or not hmac.compare_digest(
            user.password, password_hash(password, user.password.split(":")[0])
        ):
            raise HTTPException(400, "Неверный логин или пароль")
        request.session.clear()
        request.session["uid"] = user.id
    return RedirectResponse("/", 303)


@app.post("/logout")
def logout(request: Request, token: str = Form(...)):
    csrf(request, token)
    request.session.clear()
    return RedirectResponse("/", 303)


@app.post("/notes")
def create(
    request: Request,
    title: str = Form(...),
    body: str = Form(...),
    token: str = Form(...),
):
    csrf(request, token)
    uid = identity(request)
    validate(title, body)
    with Session(engine) as db:
        db.add(Note(user_id=uid, title=title.strip(), body=body.strip()))
        db.commit()
    return RedirectResponse("/", 303)


def validate(title, body):
    if not title.strip() or not body.strip() or len(title) > 120 or len(body) > 10000:
        raise HTTPException(
            400, "Заполните заголовок и текст в пределах допустимой длины"
        )


@app.post("/notes/{note_id}")
def update(
    request: Request,
    note_id: int,
    title: str = Form(...),
    body: str = Form(...),
    token: str = Form(...),
):
    csrf(request, token)
    uid = identity(request)
    validate(title, body)
    with Session(engine) as db:
        note = db.scalar(select(Note).where(Note.id == note_id, Note.user_id == uid))
        if not note:
            raise HTTPException(404)
        note.title, note.body = title.strip(), body.strip()
        db.commit()
    return RedirectResponse("/", 303)


@app.post("/notes/{note_id}/delete")
def delete(request: Request, note_id: int, token: str = Form(...)):
    csrf(request, token)
    uid = identity(request)
    with Session(engine) as db:
        note = db.scalar(select(Note).where(Note.id == note_id, Note.user_id == uid))
        if not note:
            raise HTTPException(404)
        db.delete(note)
        db.commit()
    return RedirectResponse("/", 303)


@app.get("/health/live")
def health():
    return {"status": "ok"}


@app.get("/api/notes")
def api_notes(request: Request):
    with Session(engine) as db:
        return [
            {"id": n.id, "title": n.title, "body": n.body}
            for n in db.scalars(
                select(Note)
                .where(Note.user_id == identity(request))
                .order_by(Note.id.desc())
            )
        ]
