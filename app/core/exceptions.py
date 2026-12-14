import logging

import pymysql
from fastapi import Request
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class AppException(Exception):
    """Base application exception."""

    def __init__(self, message: str, status_code: int = 400, details=None):
        self.message = message
        self.status_code = status_code
        self.details = details
        super().__init__(message)


class NotFoundException(AppException):
    def __init__(self, message: str = "Resource not found", details=None):
        super().__init__(message=message, status_code=404, details=details)


class ValidationException(AppException):
    def __init__(self, message: str = "Validation failed", details=None):
        super().__init__(message=message, status_code=422, details=details)


class ConflictException(AppException):
    def __init__(self, message: str = "Resource conflict", details=None):
        super().__init__(message=message, status_code=409, details=details)


class UnauthorizedException(AppException):
    def __init__(self, message: str = "Invalid credentials", details=None):
        super().__init__(message=message, status_code=401, details=details)


class ForbiddenException(AppException):
    def __init__(self, message: str = "Access forbidden", details=None):
        super().__init__(message=message, status_code=403, details=details)


class ServiceUnavailableException(AppException):
    def __init__(self, message: str = "Service temporarily unavailable", details=None):
        super().__init__(message=message, status_code=503, details=details)


async def app_exception_handler(_request: Request, exc: AppException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "success": False,
            "error": exc.message,
            "details": exc.details,
        },
    )


async def mysql_exception_handler(request: Request, exc: pymysql.MySQLError) -> JSONResponse:
    logger.error("Database error on %s %s: %s", request.method, request.url.path, exc)
    if isinstance(exc, (pymysql.err.OperationalError, pymysql.err.InterfaceError)):
        return JSONResponse(
            status_code=503,
            content={
                "success": False,
                "error": "Service de base de données temporairement indisponible.",
                "details": None,
            },
        )
    return JSONResponse(
        status_code=500,
        content={
            "success": False,
            "error": "Erreur interne de base de données.",
            "details": None,
        },
    )
