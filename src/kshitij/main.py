"""The empty service for B00. Routers are mounted from B02 onwards."""

from fastapi import FastAPI


def create_app() -> FastAPI:
    return FastAPI(title="Kshitij API", version="0.0.0")


app = create_app()
