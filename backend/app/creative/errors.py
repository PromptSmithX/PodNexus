from fastapi import HTTPException


class CreativeError(HTTPException):
    def __init__(self, code: str, status: int = 409) -> None:
        self.code = code
        super().__init__(status, code)
