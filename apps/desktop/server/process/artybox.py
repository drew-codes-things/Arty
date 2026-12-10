from process import route

PAGE_PATH = "/artybox/"
NATIVE_QUERY = "native=1"
API_PATH = "/v1"


class NothingToShare(ValueError):
    pass


def page_link() -> dict:
    if not route.API_KEY:
        raise NothingToShare("This computer is not connected to an Arty yet, so there is no ArtyBox to open.")
    route.recheck()
    chosen = route.base()
    address = chosen.removesuffix(API_PATH)
    headers = {"Authorization": f"Bearer {route.API_KEY}", **route.access_headers_for(chosen)}
    return {"url": f"{address}{PAGE_PATH}?{NATIVE_QUERY}", "headers": headers}
