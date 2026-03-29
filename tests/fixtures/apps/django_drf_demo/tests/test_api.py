from fastapi import FastAPI

app = FastAPI()


@app.get("/should-not-be-discovered")
def fake_test_route():
    return {"ok": True}
