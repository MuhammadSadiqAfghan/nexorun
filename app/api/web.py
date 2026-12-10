from pathlib import Path
from fastapi import APIRouter
from fastapi.responses import FileResponse
router=APIRouter()
WEB_DIR=Path(__file__).resolve().parents[1]/"web"
@router.get("/",include_in_schema=False)
def index(): return FileResponse(WEB_DIR/"index.html")
@router.get("/app.css",include_in_schema=False)
def css(): return FileResponse(WEB_DIR/"app.css",media_type="text/css")
@router.get("/app.js",include_in_schema=False)
def js(): return FileResponse(WEB_DIR/"app.js",media_type="application/javascript")

@router.get("/assets/{asset_name}",include_in_schema=False)
def asset(asset_name:str):
    # Only bundled, known assets are served from this endpoint.
    allowed={"nexorun-icon.png":"image/png","nexorun-brand.png":"image/png"}
    media=allowed.get(asset_name)
    if media is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=404,detail="Asset not found")
    path=WEB_DIR/"assets"/asset_name
    return FileResponse(path,media_type=media)
