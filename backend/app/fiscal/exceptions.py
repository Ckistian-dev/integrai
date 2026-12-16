"""Fiscal domain exceptions for SEFAZ sanitization and XSD validation."""

from typing import Any, Optional


class FiscalValidationError(ValueError):
    """Raised when fiscal data violates SEFAZ domain or length rules."""

    def __init__(
        self,
        message: str,
        field: Optional[str] = None,
        tag: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.field = field
        self.tag = tag


class FiscalSchemaValidationError(FiscalValidationError):
    """Raised when generated XML fails SEFAZ XSD schema validation."""

    def __init__(
        self,
        message: str,
        errors: Optional[list[dict[str, Any]]] = None,
        field: Optional[str] = None,
        tag: Optional[str] = None,
    ) -> None:
        super().__init__(message, field=field, tag=tag)
        self.errors: list[dict[str, Any]] = list(errors) if errors is not None else []
