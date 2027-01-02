"""REST API for the widget render surface ("What Edward made").

Edward writes small HTML pages to ``~/edward-home/widgets/<name>.html`` in his
free time; his prompt tells him they show up as a live card for the owner. These
routes serve them:

- ``GET /api/made`` lists the widgets (name, title, mtime, size), newest first;
- ``GET /api/made/{name}`` serves one file's HTML, secret-scanned, under a
  restrictive ``Content-Security-Policy`` and ``X-Content-Type-Options:
  nosniff``, for a **sandboxed** iframe (``sandbox="allow-scripts"``, no
  ``allow-same-origin``) on Today and ``/made``;
- ``DELETE /api/made/{name}`` lets the owner remove one (Edward never deletes).

All three are protected — they are not in ``middleware/auth.PUBLIC_ROUTES``,
so the ``edward_token`` cookie is required. The name is validated and the
resolved path confirmed inside the widgets dir, so a traversal or an escaping
symlink is refused; the body is run through the egress secret scanner; a
per-file size cap is enforced. See :mod:`services.made_service`.
"""

from fastapi import APIRouter, HTTPException, Response

from services import made_service

router = APIRouter()

# Defense in depth behind the sandboxed iframe: the page may run its own
# inline script and style (an interactive card), but may not reach the network
# or load anything external — only inline and data:/blob: resources.
CONTENT_SECURITY_POLICY = (
    "default-src 'none'; "
    "script-src 'unsafe-inline' 'unsafe-eval'; "
    "style-src 'unsafe-inline'; "
    "img-src data: blob:; "
    "media-src data: blob:; "
    "font-src data:; "
    "connect-src 'none'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'self'"
)


@router.get("/made")
async def list_made():
    """List the widgets Edward has made, newest first."""
    return {"widgets": [w.as_dict() for w in made_service.list_widgets()]}


@router.get("/made/{name}")
async def get_made(name: str):
    """Serve one widget's HTML for a sandboxed iframe."""
    if not made_service.NAME_RE.match(name):
        raise HTTPException(status_code=400, detail="Not a widget name")
    try:
        html = made_service.read_html(name)
    except made_service.WidgetTooLarge:
        raise HTTPException(status_code=413, detail="Widget too large")
    if html is None:
        raise HTTPException(status_code=404, detail="No such widget")
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Security-Policy": CONTENT_SECURITY_POLICY,
            "X-Content-Type-Options": "nosniff",
            # Never cached at a shared hop — a widget can be rewritten.
            "Cache-Control": "no-store",
            "Referrer-Policy": "no-referrer",
        },
    )


@router.delete("/made/{name}")
async def delete_made(name: str):
    """Remove a widget (the owner's call; Edward never deletes)."""
    if not made_service.NAME_RE.match(name):
        raise HTTPException(status_code=400, detail="Not a widget name")
    if not made_service.delete_widget(name):
        raise HTTPException(status_code=404, detail="No such widget")
    return {"status": "deleted", "name": name[: -len(".html")]}
