LANCZOS = 1


class Image:
    size = width, height = (800, 600)

    def __enter__(self):
        return self

    def __exit__(self, *_error):
        return

    def convert(self, _mode):
        return self

    def getextrema(self):
        return ((0, 255),) * 3

    def save(self, target, **_options):
        target.write(b"picture")


def open(_path):
    return Image()
