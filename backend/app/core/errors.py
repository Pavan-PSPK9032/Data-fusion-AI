from __future__ import annotations


class ETLException(Exception):
    """A user-facing ETL failure with a clear explanation."""


class ExtractionError(ETLException):
    pass


class UnsupportedFormatError(ExtractionError):
    pass


class CorruptFileError(ExtractionError):
    pass


class EncryptedFileError(ExtractionError):
    pass


class NoTabularDataError(ExtractionError):
    pass


class JobCancelled(Exception):
    pass
