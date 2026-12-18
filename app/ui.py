"""Self-contained Russian interface and human-readable HTML errors."""

import secrets
from html import escape

from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse
from starlette.exceptions import HTTPException

STYLE = """
:root{color-scheme:light;--ink:#203b33;--muted:#66796f;--green:#24654d;--line:#dce5dc}*{box-sizing:border-box}body{margin:0;background:#f5f6ef;color:var(--ink);font:16px/1.6 system-ui,-apple-system,sans-serif}main{max-width:860px;margin:auto;padding:45px 24px 80px}header{display:flex;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line);padding-bottom:22px;margin-bottom:38px}.brand{font-weight:750;font-size:20px;text-decoration:none}.badge{font-size:12px;border:1px solid var(--line);border-radius:30px;padding:4px 12px;color:var(--muted)}h1{font-size:clamp(34px,6vw,52px);line-height:1.15;letter-spacing:-1.6px;margin:12px 0 20px}h2{font-size:23px;margin:24px 0 12px}p{color:var(--muted)}a{color:var(--green);text-underline-offset:4px}form{margin:0}input,textarea,button{font:inherit;border-radius:10px;width:100%;margin:7px 0;padding:12px 15px;border:1px solid var(--line)}input,textarea{background:#fff;color:var(--ink)}input:focus,textarea:focus{outline:2px solid #78ab8b;outline-offset:2px}textarea{min-height:110px;resize:vertical;line-height:1.6}button{background:var(--green);color:white;border-color:var(--green);font-weight:650;cursor:pointer;transition:background .15s}button:hover{background:#194e3a}button:focus-visible,a:focus-visible{outline:3px solid #72a986;outline-offset:3px}article{background:white;border:1px solid var(--line);padding:24px;border-radius:18px;margin:22px 0;box-shadow:0 6px 25px #203b3304}article input{font-weight:650}article form+form button{background:#fff;color:#a23f36;border-color:#ecd8d4}form[action='/logout']{text-align:right}form[action='/logout'] button{width:auto;background:transparent;color:var(--green);border:1px solid var(--line);padding:6px 18px}form[action='/notes']{padding:24px;background:#eaf0e5;border-radius:18px;margin-bottom:32px}.error{padding:22px;background:#fff2ec;border:1px solid #efd6c8;border-radius:16px;color:#793c28}#api-status{font-size:13px;margin-top:30px}footer{margin-top:42px;border-top:1px solid var(--line);padding-top:18px;font-size:12px;color:var(--muted)}@media(max-width:520px){main{padding:22px 16px 50px}header{margin-bottom:28px}.badge{display:none}article,form[action='/notes']{padding:17px}}
"""


def render(request: Request, content: str, status: int = 200) -> HTMLResponse:
    token = request.session.setdefault("csrf", secrets.token_urlsafe(32))
    # Replace the hidden field only; never change user-authored text.
    content = content.replace(
        'name="token" value="{csrf}"',
        'name="token" value="' + escape(token, quote=True) + '"',
    )
    return HTMLResponse(
        '<!doctype html><html lang="ru"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        "<title>Личные заметки</title><style>" + STYLE + "</style></head><body><main>"
        '<header><a class="brand" href="/">✎ Личные заметки</a>'
        '<span class="badge">Ваше пространство для идей</span></header>'
        "<h1>Всё важное.<br>В одном месте.</h1>"
        + content
        + '<p id="api-status" role="status"></p>'
        "<footer>Личные заметки · FastAPI + PostgreSQL</footer></main>"
        "<script>if(document.querySelector('form[action=\"/notes\"]'))"
        'fetch("/api/notes").then(r=>{if(!r.ok)throw Error();return r.json()})'
        '.then(notes=>{document.getElementById("api-status").textContent='
        '"Сохранено заметок: "+notes.length})'
        '.catch(()=>{document.getElementById("api-status").textContent='
        '"Не удалось загрузить данные API. Обновите страницу."})</script></body></html>',
        status_code=status,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "same-origin",
        },
    )


def install_errors(app):
    @app.exception_handler(HTTPException)
    async def http_error(request, exc):
        if request.url.path.startswith("/api/"):
            from fastapi.responses import JSONResponse

            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        default = {
            401: "Сначала войдите в аккаунт.",
            403: "Сессия формы устарела. Откройте страницу заново.",
            404: "Страница или заметка не найдена.",
        }
        detail = default.get(exc.status_code, str(exc.detail))
        return render(
            request,
            '<h2>Не удалось выполнить действие</h2><p class="error">'
            + escape(detail)
            + '</p><a href="/">На главную</a> · '
            '<a href="/login">Войти</a>',
            exc.status_code,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        if request.url.path.startswith("/api/"):
            from fastapi.responses import JSONResponse

            return JSONResponse(
                {"detail": "Некорректные данные запроса"}, status_code=422
            )
        return render(
            request,
            "<h2>Проверьте введённые данные</h2>"
            '<p class="error">Заполните все обязательные поля. '
            'Проверьте формат и длину значений.</p><a href="/">На главную</a>',
            422,
        )
