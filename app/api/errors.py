from fastapi import HTTPException, status

class ChatError(Exception):
    """Base class for chat-related errors"""
    def __init__(self, message: str, status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR):
        self.message = message
        self.status_code = status_code
        super().__init__(self.message)

class ChatValidationError(ChatError):
    """Raised when request validation fails"""
    def __init__(self, message: str):
        super().__init__(message, status_code=status.HTTP_400_BAD_REQUEST)

class ChatDatabaseError(ChatError):
    """Raised when Supabase operations fail"""
    def __init__(self, message: str):
        super().__init__(message, status_code=status.HTTP_503_SERVICE_UNAVAILABLE)
