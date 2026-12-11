from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from pingmori.routers.dashboard import STATIC
from pingmori.routers.dashboard import router as dashboard_router
from pingmori.routers.incidents import router as incidents_router
from pingmori.routers.jobs import router as jobs_router
from pingmori.routers.monitors import router as monitors_router

app = FastAPI(title="Pingmori", version="0.1.0")
app.mount("/assets", StaticFiles(directory=STATIC), name="assets")
app.include_router(dashboard_router)
app.include_router(monitors_router)
app.include_router(jobs_router)
app.include_router(incidents_router)
