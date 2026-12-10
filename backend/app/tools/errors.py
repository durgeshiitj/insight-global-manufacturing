"""Typed errors raised by business tools. The REST layer maps them to ErrorBody."""

# code -> HTTP status
STATUS = {
    "INVALID_INPUT": 422,
    "NOT_FOUND": 404,
    "CONFLICT": 409,
    "DATA_UNAVAILABLE": 503,
    "INTERNAL_ERROR": 500,
}


class ToolError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    @property
    def status(self) -> int:
        return STATUS.get(self.code, 500)

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message}


def invalid(message: str) -> ToolError:
    return ToolError("INVALID_INPUT", message)


def not_found(kind: str, key: str) -> ToolError:
    return ToolError("NOT_FOUND", f"{kind} '{key}' was not found.")
