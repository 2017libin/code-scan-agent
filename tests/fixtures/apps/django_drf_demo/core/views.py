def version(request):
    return {"version": "demo"}


def health(request):
    return {"ok": True}

