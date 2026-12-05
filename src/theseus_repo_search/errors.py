class RepoSearchError(RuntimeError):
    def __init__(self, code: str, message: str, *,
                 transport_class: str | None = None, http_status: int | None = None):
        super().__init__(message)
        self.code = code
        self.transport_class = transport_class
        self.http_status = http_status
