from fastapi import APIRouter, Depends, FastAPI

app = FastAPI()
router = APIRouter(prefix="/api")


def require_user() -> str:
    return "demo-user"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/users/{user_id}")
def read_user(user_id: str, current_user: str = Depends(require_user)) -> dict[str, str]:
    return {"user_id": user_id, "actor": current_user}


@router.post("/users/{user_id}/roles")
def update_user_role(user_id: str, current_user: str = Depends(require_user)) -> dict[str, str]:
    return {"user_id": user_id, "actor": current_user}


app.include_router(router)
