"""Errori del dominio cvt."""


class CvtError(Exception):
    """Errore atteso: porta un codice MAIUSCOLO, un messaggio e uno stato."""

    def __init__(self, code: str, message: str, status: str = "error"):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.status = status
