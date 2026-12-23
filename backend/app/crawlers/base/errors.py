class CrawlError(Exception):
    code = "crawl_error"
    retryable = False


class AccessDenied(CrawlError):
    code = "access_denied"


class PolicyBlocked(CrawlError):
    code = "policy_blocked"


class FetchError(CrawlError):
    def __init__(
        self,
        code: str,
        *,
        status: int | None = None,
        retryable: bool = False,
        retry_after: str | None = None,
        url: str | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.status = status
        self.retryable = retryable
        self.retry_after = retry_after
        self.url = url
